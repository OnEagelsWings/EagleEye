"""Synthetic, offline regression tests for bookkeeping and copy recovery."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, closing
import importlib.util
import json
from pathlib import Path
import sqlite3
import threading
import pytest

ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


refs = load('case_references', 'PersonOSINT/personosint/case_references.py')
adoption = load('legacy_adoption', 'src/eagleeye/interfaces/web/legacy_adoption.py')


class SQLiteAdapter:
    """Real independent SQLite connections implementing the Database tx contract."""
    dialect = 'sqlite'

    def __init__(self, path):
        self.conn = sqlite3.connect(path, timeout=15)
        self.conn.row_factory = sqlite3.Row

    @contextmanager
    def tx(self):
        with self.conn:
            yield self

    def run_in_tx(self, sql, params=()):
        return self.conn.execute(sql, params)

    def all(self, sql):
        return [dict(r) for r in self.conn.execute(sql)]

    def close(self):
        self.conn.close()


def db_path(tmp_path):
    path = tmp_path / 'records.db'
    with closing(sqlite3.connect(path)) as db:
        db.execute('CREATE TABLE cases(id INTEGER PRIMARY KEY AUTOINCREMENT, reference TEXT NOT NULL)')
        db.executemany('INSERT INTO cases(reference) VALUES (?)', [('EE-2026-0001',), ('EE-2026-0001',)])
        db.executescript(refs.REFERENCE_SCHEMA)
        db.commit()
    return path


def create(path):
    with closing(SQLiteAdapter(path)) as db:
        ref = refs.reserve_reference(db, 2026)
        with db.tx():
            db.run_in_tx('INSERT INTO cases(reference) VALUES (?)', (ref,))
        return ref


def test_create_after_delete(tmp_path):
    path = db_path(tmp_path)
    first = create(path)
    with closing(sqlite3.connect(path)) as db:
        with db:
            db.execute('DELETE FROM cases WHERE reference=?', (first,))
    assert first == 'EE-2026-N0001'
    assert create(path) == 'EE-2026-N0002'


def test_parallel_assignment(tmp_path):
    path = db_path(tmp_path)
    barrier = threading.Barrier(12)
    def run(_):
        barrier.wait(timeout=10)
        return create(path)
    with ThreadPoolExecutor(max_workers=12) as pool:
        values = list(pool.map(run, range(12)))
    assert len(set(values)) == 12
    assert set(values) == {f'EE-2026-N{i:04d}' for i in range(1, 13)}


def test_existing_duplicates_and_exports_unchanged(tmp_path):
    path = db_path(tmp_path)
    export = tmp_path / 'old-export.txt'
    export.write_bytes(b'EE-2026-0001')
    with closing(SQLiteAdapter(path)) as db:
        before = db.all('SELECT * FROM cases ORDER BY id')
        report = refs.duplicate_report(db)
        assert report['duplicates'] == [{'reference': 'EE-2026-0001', 'case_ids': [1, 2]}]
        assert report['status'] == 'review_required' and not report['existing_numbers_changed']
        assert db.all('SELECT * FROM cases ORDER BY id') == before
    create(path)
    assert export.read_bytes() == b'EE-2026-0001'
    with closing(SQLiteAdapter(path)) as db:
        assert refs.duplicate_report(db)['duplicates'] == report['duplicates']
    (tmp_path / 'synthetic-duplicate-report.json').write_text(json.dumps(report), encoding='utf-8')


def test_counter_restore_cannot_go_back(tmp_path):
    path = db_path(tmp_path)
    assert create(path) == 'EE-2026-N0001'
    with closing(SQLiteAdapter(path)) as db:
        with db.tx():
            refs.merge_counter(db, 2026, 8)
            refs.merge_counter(db, 2026, 2)
    assert create(path) == 'EE-2026-N0009'


def legacy(tmp_path):
    source = tmp_path / 'original'
    source.mkdir()
    with closing(sqlite3.connect(source / 'personosint.sqlite3')) as db:
        db.executescript('CREATE TABLE schema_version(version INTEGER); INSERT INTO schema_version VALUES(11); '
                         'CREATE TABLE cases(id INTEGER PRIMARY KEY, reference TEXT); '
                         "INSERT INTO cases VALUES(1,'SYNTHETIC'); "
                         'CREATE TABLE entities(id INTEGER PRIMARY KEY, photo TEXT); '
                         "INSERT INTO entities VALUES(1,'test.bin');")
        db.commit()
    (source / 'secret.key').write_bytes(b'synthetic-not-a-real-key')
    (source / 'photos').mkdir()
    (source / 'photos' / 'test.bin').write_bytes(b'synthetic data')
    return source, tmp_path / 'target'


def test_copy_interruption_and_resume(tmp_path, monkeypatch):
    source, target = legacy(tmp_path)
    before = adoption._inventory(source, source=True)
    real = adoption.shutil.copy2
    def interrupt(src, dst):
        if src.name == 'test.bin':
            dst.write_bytes(b'partial')
            raise OSError('synthetic interruption')
        return real(src, dst)
    monkeypatch.setattr(adoption.shutil, 'copy2', interrupt)
    with pytest.raises(OSError, match='synthetic interruption'):
        adoption.adopt_legacy(source, target)
    stage = tmp_path / 'target.legacy-staging'
    assert (stage / 'personosint.sqlite3').exists()
    assert json.loads((stage / adoption.MARKER).read_text())['status'] == 'copying'
    assert not target.exists()
    assert adoption._inventory(source, source=True) == before
    monkeypatch.setattr(adoption.shutil, 'copy2', real)
    assert adoption.adopt_legacy(source, target) == str(source)
    assert not stage.exists()
    assert json.loads((target / adoption.MARKER).read_text())['status'] == 'verified'
    assert adoption._inventory(target) == before
    assert adoption._inventory(source, source=True) == before
    assert adoption.adopt_legacy(source, target) == ''


def test_old_partial_target_is_not_success(tmp_path):
    source, target = legacy(tmp_path)
    target.mkdir()
    adoption.shutil.copy2(source / 'personosint.sqlite3', target / 'personosint.sqlite3')
    with pytest.raises(ValueError, match='manuell prüfen'):
        adoption.adopt_legacy(source, target)
    assert not (target / adoption.MARKER).exists()


def test_missing_referenced_file_prevents_activation(tmp_path):
    source, target = legacy(tmp_path)
    (source / 'photos' / 'test.bin').unlink()
    with pytest.raises(ValueError, match='Referenzierte Datei fehlt'):
        adoption.adopt_legacy(source, target)
    assert not target.exists()


def test_unclean_source_rejected(tmp_path):
    source, target = legacy(tmp_path)
    (source / 'personosint.sqlite3-wal').write_bytes(b'synthetic WAL')
    with pytest.raises(ValueError, match='nicht sauber geschlossen'):
        adoption.adopt_legacy(source, target)
    assert not target.exists()
