"""Restartable, verified adoption of a CLOSED legacy SQLite workspace."""
from contextlib import contextmanager, closing
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import stat

MARKER = 'UEBERNAHME.json'
OLD_MARKER = 'UEBERNOMMEN.txt'


def _plain(p):
    s = p.lstat()
    if p.is_symlink() or getattr(s, 'st_file_attributes', 0) & 1024:
        raise ValueError('Verknüpfungen bei Altübernahme nicht erlaubt: ' + p.name)
    return s


def _hash(p):
    h = hashlib.sha256()
    with p.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def _inventory(root, *, source=False):
    result = {}
    def walk(folder):
        for p in sorted(folder.iterdir()):
            s = _plain(p)
            rel = p.relative_to(root).as_posix()
            if source and (rel == 'backups' or p.name.endswith('.lock')):
                continue
            if not source and rel in (MARKER, OLD_MARKER):
                continue
            if p.name.endswith(('-wal', '-shm', '-journal')):
                raise ValueError('Altinstallation bzw. Kopie nicht sauber geschlossen: ' + rel)
            if stat.S_ISDIR(s.st_mode):
                result[rel] = {'directory': True}
                walk(p)
            elif stat.S_ISREG(s.st_mode):
                result[rel] = {'size': s.st_size, 'sha256': _hash(p)}
            else:
                raise ValueError('Keine reguläre Datei: ' + rel)
    _plain(root)
    walk(root)
    return result


def _state(stage, record):
    tmp = stage / (MARKER + '.tmp')
    if tmp.exists():
        _plain(tmp)
    with tmp.open('w', encoding='utf-8') as f:
        json.dump(record, f, ensure_ascii=False, sort_keys=True, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, stage / MARKER)


@contextmanager
def _lock(path):
    # Kernel lock, automatically released after process death. Never delete the
    # lock file while another process could be waiting on it.
    if path.exists():
        _plain(path)
    with path.open('a+b') as f:
        f.seek(0, 2)
        if f.tell() == 0:
            f.write(b'0')
            f.flush()
        f.seek(0)
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            f.seek(0)
            if os.name == 'nt':
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(f, fcntl.LOCK_UN)


def _validate(stage):
    db = stage / 'personosint.sqlite3'
    key = stage / 'secret.key'
    if not db.is_file() or not key.is_file() or not key.stat().st_size:
        raise ValueError('Datenbank oder Schlüsseldatei fehlt')
    with closing(sqlite3.connect(db.resolve().as_uri() + '?mode=ro&immutable=1', uri=True)) as conn:
        if conn.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
            raise ValueError('SQLite-Integritätsprüfung fehlgeschlagen')
        if conn.execute('PRAGMA foreign_key_check').fetchone() is not None:
            raise ValueError('Fremdschlüsselprüfung fehlgeschlagen')
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {'cases', 'schema_version'} <= tables:
            raise ValueError('PersonOSINT-Schema fehlt')
        for table, folder, columns in (('entities', 'photos', ('photo',)),
                                      ('evidence', 'evidence', ('file', 'warc_file', 'text_file'))):
            if table not in tables:
                continue
            available = {r[1] for r in conn.execute('PRAGMA table_info(' + table + ')')}
            for col in columns:
                if col not in available:
                    continue
                for (name,) in conn.execute(f'SELECT {col} FROM {table} WHERE {col} IS NOT NULL AND {col} != \'\''):
                    if Path(name).name != name or '\\' in name or not (stage / folder / name).is_file():
                        raise ValueError('Referenzierte Datei fehlt oder Pfad ist ungültig')


def adopt_legacy(source: Path | None, target: Path) -> str:
    target = Path(target).absolute()
    stage = target.with_name(target.name + '.legacy-staging')
    target.parent.mkdir(parents=True, exist_ok=True)
    with _lock(target.with_name(target.name + '.legacy.lock')):
        if target.exists():
            _plain(target)
            if (target / MARKER).is_file():
                obj = json.loads((target / MARKER).read_text(encoding='utf-8'))
                if obj.get('status') != 'verified' or obj.get('version') != 1 or not (target / 'personosint.sqlite3').is_file():
                    raise ValueError('Übernahme-Ziel nicht als geprüft aktiviert')
                return ''  # activated workspace may have legitimately changed since adoption
            if (target / OLD_MARKER).is_file() and (target / 'personosint.sqlite3').is_file():
                return ''  # historical completed marker; not a new verification claim
            if any(target.iterdir()):
                if stage.exists() or (source is not None and (source / 'personosint.sqlite3').is_file()):
                    raise ValueError('Vorhandenes Ziel ohne Übernahmebestätigung: manuell prüfen, nichts überschrieben')
                return ''
        if source is None or not source.exists():
            if stage.exists():
                raise ValueError('Altübernahme unterbrochen: Originalordner fehlt')
            return ''
        source = Path(source).absolute()
        if source == target or source in target.parents or target in source.parents or source == stage or source in stage.parents:
            raise ValueError('Quelle und Ziel müssen getrennt sein')
        if not (source / 'personosint.sqlite3').is_file():
            if stage.exists():
                raise ValueError('Altübernahme unterbrochen: Originaldatenbank fehlt')
            return ''
        if not (source / 'secret.key').is_file():
            raise ValueError('Schlüsseldatei der Altinstallation fehlt')
        files = _inventory(source, source=True)
        if {MARKER, OLD_MARKER, MARKER + '.tmp'} & files.keys():
            raise ValueError('Reservierter Übernahmedateiname in Quelle')
        record = {'version': 1, 'source': str(source), 'files': files, 'status': 'copying'}
        if stage.exists():
            _plain(stage)
            state = stage / MARKER
            if state.exists():
                old = json.loads(state.read_text(encoding='utf-8'))
                if old.get('source') != str(source) or old.get('files') != files:
                    raise ValueError('Original seit Kopierbeginn verändert; Zwischenordner erhalten')
            elif any(stage.iterdir()) and set(p.name for p in stage.iterdir()) != {MARKER + '.tmp'}:
                raise ValueError('Unbekannter Zwischenordner; nichts überschrieben')
        else:
            stage.mkdir()
        _state(stage, record)
        for rel, info in files.items():
            src, dst = source / rel, stage / rel
            if info.get('directory'):
                if dst.exists():
                    _plain(dst)
                    if not dst.is_dir():
                        raise ValueError('Zwischenordner beschädigt')
                else:
                    dst.mkdir(parents=True)
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            if dst.exists():
                _plain(dst)
                if dst.is_file() and dst.stat().st_size == info['size'] and _hash(dst) == info['sha256']:
                    continue
            # A partial copy is retained as a partial file and replaced on retry.
            shutil.copy2(src, dst)
            if dst.stat().st_size != info['size'] or _hash(dst) != info['sha256']:
                raise ValueError('Kopie stimmt nicht mit Original überein: ' + rel)
        if _inventory(source, source=True) != files or _inventory(stage) != files:
            raise ValueError('Vollständigkeits- oder Hashprüfung fehlgeschlagen')
        _validate(stage)
        record['status'] = 'verified'
        _state(stage, record)
        (stage / OLD_MARKER).write_text('Übernommen aus ' + str(source) + '\n', encoding='utf-8')
        if target.exists():
            target.rmdir()  # only empty; never replace a populated destination
        stage.rename(target)  # same filesystem, atomic publication of verified directory
        return str(source)
