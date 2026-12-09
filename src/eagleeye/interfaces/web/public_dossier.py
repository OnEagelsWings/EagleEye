"""One public-document workflow on the canonical EagleEye case and note tables."""
from datetime import date, datetime, timezone
from html import escape
import hashlib
import json
from pathlib import Path
import secrets
from urllib.parse import urlencode, urlsplit
from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from starlette.concurrency import run_in_threadpool
from eagleeye.application import ted
from .app364 import CSRF_COOKIE
from .findings478 import bounded_form, verify_post, notes_db, checked_note, get_anchor
from .report479 import review_history
from .operations476 import case_access, page
from .public_dossier_core import canonical, digest, classify, compare_amounts, sections, pdf_bytes, docx_bytes, STATUS

PATH = '/workbench/sachrecherche'
TABLES = (
    '''CREATE TABLE IF NOT EXISTS public_dossier_sources(
        case_id TEXT NOT NULL, document_id TEXT NOT NULL, payload TEXT NOT NULL,
        record_hash TEXT NOT NULL, PRIMARY KEY(case_id,document_id))''',
    '''CREATE TABLE IF NOT EXISTS public_dossier_attempts(
        case_id TEXT NOT NULL, attempt_id TEXT PRIMARY KEY, payload TEXT NOT NULL, record_hash TEXT NOT NULL)''',
    '''CREATE TABLE IF NOT EXISTS public_dossier_revisions(
        case_id TEXT NOT NULL, revision TEXT PRIMARY KEY, payload TEXT NOT NULL, record_hash TEXT NOT NULL,
        pdf BLOB NOT NULL, pdf_hash TEXT NOT NULL, docx BLOB NOT NULL, docx_hash TEXT NOT NULL)''',
)


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def E(value):
    return escape(str(value), quote=True)


def link(path, **params):
    return path+'?'+urlencode(params)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def read_record(row):
    obj = json.loads(row['payload'])
    if digest(obj) != row['record_hash']:
        raise HTTPException(409, 'Gespeicherter Arbeitsstand verändert')
    return obj


def attach_public_dossier(app, build):
    ctx = app.state.context
    docs = ctx.document_intelligence_458
    with ctx.db.transaction(immediate=True):
        for sql in TABLES:
            ctx.db.execute(sql)

    def registered(db, cid):
        result = {}
        for r in db.all('SELECT * FROM public_dossier_sources WHERE case_id=?', (cid,)):
            obj = read_record(r)
            if obj['case_id'] != cid or obj['document_id'] != r['document_id']:
                raise HTTPException(409, 'Herkunftsregistrierung verändert')
            result[r['document_id']] = obj
        return result

    def checked_document(user, cid, did):
        docs._identity(user, cid, 'case.read', did)
        try:
            doc = docs._document(did)
        except KeyError:
            raise HTTPException(404, 'Dokument fehlt') from None
        if doc['case_id'] != cid:
            raise HTTPException(403, 'Fremdes Dokument')
        if doc['state'] == 'extraction_rejected' or doc['record_hash'] != docs._rh(doc) or not docs._payload_current(doc):
            raise HTTPException(409, 'Original oder Dokumentstatus nicht unverändert')
        return doc

    def checked_entry(db, user, cid, row, sources):
        row = checked_note(row)
        review_history(db, row)
        doc, _, anchor = get_anchor(ctx, user, cid, row['document_id'], row['anchor_id'])
        source = sources.get(row['document_id'])
        if not source or source['url'] != doc['source_url']:
            raise HTTPException(409, 'Herkunft nicht registriert oder verändert')
        try:
            return classify(row, doc, anchor, source)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    def collect(db, user, cid):
        sources = registered(db, cid)
        rows = db.all('SELECT * FROM operational_findings_478 WHERE case_id=? ORDER BY created_at,finding_id LIMIT 101', (cid,))
        if len(rows) > 100:
            raise HTTPException(413, 'Mehr als 100 Befunde; Fall aufteilen, nichts abgeschnitten')
        eligible = [r for r in rows if r['document_id'] in sources]
        if getattr(app.state, 'report_selection', None):
            eligible, _ = app.state.report_selection(user, cid, eligible, 'intern')
        entries = [checked_entry(db, user, cid, r, sources) for r in eligible]
        attempts = []
        for r in db.all('SELECT * FROM public_dossier_attempts WHERE case_id=? ORDER BY rowid LIMIT 101', (cid,)):
            a = read_record(r)
            if a['case_id'] != cid or a['attempt_id'] != r['attempt_id'] or a['status'] not in STATUS:
                raise HTTPException(409, 'Abrufprotokoll verändert')
            attempts.append(a)
        if len(attempts) > 100:
            raise HTTPException(413, 'Mehr als 100 Abrufe; Fall aufteilen')
        return entries, attempts, len(rows)-len(eligible)

    def material(user, case, db, expected=''):
        cid = str(case['case_id'])
        entries, attempts, excluded = collect(db, user, cid)
        originals = {e['document_sha256'] for e in entries if e['origin_kind'] == 'original'}
        count = len({e['document_sha256'] for e in entries})
        synthetic = any(e['origin_kind'] == 'synthetic' for e in entries)
        complete = len(originals) >= 2 and not synthetic and all(e['origin_kind'] == 'original' for e in entries)
        coverage = f'{count} unterschiedliche markierte Dokumente; davon {len(originals)} als Original registriert; {excluded} Befunde nicht enthalten (nicht registriert oder nicht auswählbar). '
        coverage += 'Zwei-Originale-Kriterium erfüllt (Bedienerangaben).' if complete else 'TEILERGEBNIS: Zwei-Originale-Kriterium nicht erfüllt.'
        if synthetic:
            coverage += ' Enthält synthetische Testdaten.'
        return {'case_id': cid, 'title': str(case.get('title') or ''), 'purpose': str(case.get('purpose') or ''),
                'entries': entries, 'attempts': attempts, 'coverage': coverage,
                'checks': compare_amounts(entries, expected), 'expected': expected}

    def render(request, cid, body):
        return HTMLResponse(page('Öffentliche Sach- und Vergaberecherche', cid, body, build), headers={'Cache-Control': 'no-store'})

    def form(request, cid, action, fields):
        return '<form method="post" action="'+E(PATH+action)+'"><input type="hidden" name="case_id" value="'+E(cid)+'"><input type="hidden" name="csrf" value="'+E(request.cookies.get(CSRF_COOKIE, ''))+'">'+fields+'</form>'

    def dossier_html(obj):
        body = ''
        refs = {e['finding_id']: e for e in obj['entries']}
        def jump(e):
            href = link('/documents458', case_id=obj['case_id'], document_id=e['document_id'], anchor_id=e['anchor_id'])+'#anchor-'+e['anchor_id']
            return '<a href="'+E(href)+'">'+E(e['title'])+' · Seite '+E(e['page'])+' / Block '+E(e['block'])+'</a>'
        for heading, lines in sections(obj):
            body += '<section class="card"><h2>'+E(heading)+'</h2>'+''.join('<p style="overflow-wrap:anywhere">'+E(v)+'</p>' for v in lines)
            if heading.startswith('Fundstelle '):
                e = refs[heading.split(' | ', 1)[1]]
                raw = link(PATH+'/original', case_id=obj['case_id'], document_id=e['document_id'])
                body += '<p>'+jump(e)+' · <a href="'+E(raw)+'">Gesicherte Datei herunterladen</a></p>'
            if heading == 'Beträge und offene Prüfpunkte':
                for check in obj['checks']:
                    body += '<p>'+E(check['text'])+' '+ ' · '.join(jump(refs[fid]) for fid in check['refs'])+'</p>'
            body += '</section>'
        body += '<section class="card"><h2>Quellenbeziehungen und Aufnahmechronologie</h2><p>Nur gespeicherte Dokument-Fundstellen-Beziehungen; keine bestätigten Ereignisse.</p>'
        for e in sorted(obj['entries'], key=lambda e: (e['imported_at'], e['finding_id'])):
            body += '<p>'+E(e['imported_at'])+' · '+E(e['label'])+' · '+jump(e)+'</p>'
        return body+'</section>'

    @app.get(PATH)
    def home(request: Request, case_id: str = ''):
        user, case = case_access(app, request, case_id)
        with notes_db(app) as db:
            data = material(user, case, db)
            sources = registered(db, case_id)
            revisions = db.all('SELECT revision FROM public_dossier_revisions WHERE case_id=? ORDER BY rowid DESC LIMIT 100', (case_id,))
        body = '<p class="warn">Nur öffentliche institutionelle, nicht personenbezogene Sach- und Unternehmensdokumente; interner Arbeitsstand, kein automatischer Cloudtransfer. Freie Aussagen bleiben offen, auch wenn ein Zitat vorhanden ist.</p>'
        body += '<h2>1 · Auftrag / Leitfrage</h2><p>'+E(data['title'])+' · '+E(data['purpose'])+'</p><p><a href="/new-case">Regulären Fall anlegen</a> · <a href="'+E(link('/buero/auftrag', case_id=case_id))+'">Auftragsakte</a></p>'
        body += '<h2>2 · Originale und Herkunft</h2><p><a href="'+E(link('/documents458', case_id=case_id))+'">PDF/TXT/MD mit bestehendem Dokumentendienst importieren</a></p>'
        for doc in docs.documents(identity=user, case_id=case_id):
            did = doc['document_id']
            body += '<section class="card"><h3>'+E(doc['title'])+'</h3><p>'+E(doc['source_url'])+' | Import '+E(doc['created_at'])+'</p>'
            if did in sources:
                body += '<p>Registriert: '+E(sources[did]['origin_kind'])+' · '+E(sources[did]['retrieved_at'])+'</p><a href="'+E(link('/workbench/findings', case_id=case_id, document_id=did))+'">Fundstelle markieren</a>'
            else:
                body += form(request, case_id, '/source', '<input type="hidden" name="document_id" value="'+E(did)+'"><label>Abrufdatum (Bedienerangabe)<input type="date" name="retrieved_at" required></label><label>Art<select name="origin_kind"><option value="original">Unveränderte Originaldatei</option><option value="excerpt">Auszug / keine Originaldatei</option><option value="synthetic">Synthetische Testquelle</option></select></label><label><input style="width:auto" type="checkbox" name="approved" value="yes" required> Öffentliche institutionelle Herkunft und nicht personenbezogene Inhalte geprüft</label><button>Herkunft registrieren</button>')
            body += '</section>'
        body += '<h2>Optional · TED-Adapter (Metadaten, keine Originaldatei)</h2>'+form(request, case_id, '/ted', '<label>Institutioneller Suchbegriff<input name="term" maxlength="120" required></label><label><input style="width:auto" type="checkbox" name="approved" value="yes" required> Einmalige Übermittlung an api.ted.europa.eu genehmigt</label><button>TED abfragen</button>')
        body += '<h2>3 · Aussagen prüfen</h2><p>Für einen belegten Wortlaut-Befund: vollständigen Originaltextauszug als Beobachtung speichern und menschlich prüfen. Freie Interpretation bleibt Hypothese oder offen. Betragsautomatik nur für exakt strukturierte Zeilen (siehe Dokumentation).</p><p><a href="'+E(link('/workbench/report', case_id=case_id))+'">Menschliche Prüfung mit bestehender Prüfhistorie</a></p>'
        body += dossier_html(dict(data, revision='noch nicht gespeichert'))
        body += '<h2>4 · Revision speichern</h2>'+form(request, case_id, '/save', '<input type="hidden" name="snapshot" value="'+digest(data)+'"><label>Erwartete Tabellenzeile (optional: Vorgang|Los|Jahr)<input name="expected" maxlength="110"></label><label><input type="checkbox" style="width:auto" name="approved" value="yes" required> Arbeitsstand und offene Prüfpunkte bewusst speichern</label><button>PDF und DOCX als Revision speichern</button>')
        body += '<h2>5 · Gespeicherte Dossiers</h2>'+''.join('<p><a href="'+E(link(PATH+'/revision', case_id=case_id, revision=r['revision']))+'">Revision '+E(r['revision'])+' öffnen</a></p>' for r in revisions)
        return render(request, case_id, body)

    async def post_data(request):
        f = await bounded_form(request, max_bytes=10000)
        cid = str(f.get('case_id', ''))
        user, case = case_access(app, request, cid, 'research.run')
        verify_post(app, request, user, f.get('csrf', ''))
        if f.get('approved') != 'yes':
            raise HTTPException(403, 'Bewusste Freigabe erforderlich')
        return f, cid, user, case

    @app.post(PATH+'/source')
    async def register_source(request: Request):
        f, cid, user, _ = await post_data(request)
        did = str(f.get('document_id', ''))
        origin = str(f.get('origin_kind', ''))
        try:
            retrieved = date.fromisoformat(str(f.get('retrieved_at', '')))
        except ValueError:
            raise HTTPException(422, 'Abrufdatum fehlt oder ungültig') from None
        with ctx.db.transaction(immediate=True):
            docs._identity(user, cid, 'research.run', did)
            doc = checked_document(user, cid, did)
            u = urlsplit(doc['source_url'])
            if u.scheme != 'https' or not u.hostname or u.username or u.password or retrieved > date.today() or retrieved.isoformat() > doc['created_at'][:10] or origin not in {'original', 'excerpt', 'synthetic'}:
                raise HTTPException(422, 'HTTPS-Herkunft, Art oder Abrufdatum ungültig')
            if (origin == 'synthetic') != (u.hostname in {'example.invalid', 'example.org'}):
                raise HTTPException(422, 'Synthetische Quellen nur mit example.invalid oder example.org kennzeichnen')
            obj = {'case_id': cid, 'document_id': did, 'document_sha256': doc['document_sha256'], 'url': doc['source_url'], 'retrieved_at': retrieved.isoformat(), 'origin_kind': origin, 'actor': user['username'], 'at': now()}
            if ctx.db.one('SELECT document_id FROM public_dossier_sources WHERE case_id=? AND document_id=?', (cid, did)):
                raise HTTPException(409, 'Herkunft bereits registriert; neue Dokumentversion importieren')
            ctx.db.execute('INSERT INTO public_dossier_sources VALUES(?,?,?,?)', (cid, did, canonical(obj).decode(), digest(obj)))
            ctx.audit.log('public_dossier_source', 'document', did, cid, {'origin_kind': origin, 'record_hash': digest(obj), 'external_transfer': False})
        return RedirectResponse(link(PATH, case_id=cid), 303)

    @app.post(PATH+'/ted')
    async def query_ted(request: Request):
        f, cid, user, _ = await post_data(request)
        term = str(f.get('term', '')).strip()
        if not 2 <= len(term) <= 120:
            raise HTTPException(422, 'Suchbegriff prüfen')
        gate = getattr(app.state, 'research_gate', None)
        if gate and gate(cid):
            raise HTTPException(409, 'Recherche im Auftrag nicht freigegeben')
        aid = secrets.token_hex(16)
        attempt = {'case_id': cid, 'attempt_id': aid, 'source': 'TED: '+term, 'at': now(), 'status': 'pending', 'search_id': ''}
        with ctx.db.transaction(immediate=True):
            ctx.db.execute('INSERT INTO public_dossier_attempts VALUES(?,?,?,?)', (cid, aid, canonical(attempt).decode(), digest(attempt)))
        def checked_post(body):
            data = ted._post(body)
            if not isinstance(data, dict) or type(data.get('totalNoticeCount')) is not int or data['totalNoticeCount'] < 0 or not isinstance(data.get('notices'), list) or not all(isinstance(n, dict) for n in data['notices']) or len(data['notices']) > data['totalNoticeCount'] or (data['totalNoticeCount'] == 0) != (len(data['notices']) == 0):
                raise ted.TedError('Antwortschema oder Trefferzahl unplausibel')
            return data
        try:
            res = await run_in_threadpool(lambda: ted.search(ctx, user=user, case_id=cid, term=term, post=checked_post))
            attempt.update(status='hit' if res['total'] else 'no_hit', search_id=res['search_id'])
        except (ted.TedError, OSError, ValueError, KeyError, TypeError):
            attempt['status'] = 'failed'
        with ctx.db.transaction(immediate=True):
            ctx.db.execute('UPDATE public_dossier_attempts SET payload=?,record_hash=? WHERE case_id=? AND attempt_id=?', (canonical(attempt).decode(), digest(attempt), cid, aid))
            ctx.audit.log('public_dossier_ted_attempt', 'ted_search', aid, cid, {'status': attempt['status'], 'record_hash': digest(attempt)})
        return RedirectResponse(link(PATH, case_id=cid), 303)

    @app.post(PATH+'/save')
    async def save(request: Request):
        f, cid, user, case = await post_data(request)
        expected = str(f.get('expected', '')).strip()
        if expected and (len(expected) > 110 or len(expected.split('|')) != 3 or not expected.split('|')[-1].isdigit()):
            raise HTTPException(422, 'Erwartete Zeile: Vorgang|Los|Jahr')
        with notes_db(app) as db:
            docs._identity(user, cid, 'research.run', cid)
            data = material(user, case, db)
            if digest(data) != f.get('snapshot'):
                raise HTTPException(409, 'Arbeitsstand verändert, neu laden')
            if not data['entries']:
                raise HTTPException(422, 'Mindestens eine registrierte Fundstelle erforderlich')
            obj = dict(data, revision=secrets.token_hex(16), saved_at=now(), saved_by=user['username'], expected=expected, checks=compare_amounts(data['entries'], expected))
            if len(canonical(obj)) > 2*1024*1024:
                raise HTTPException(413, 'Dossier zu groß')
            pdf, docx = pdf_bytes(obj), docx_bytes(obj)
            db.execute('INSERT INTO public_dossier_revisions VALUES(?,?,?,?,?,?,?,?)', (cid, obj['revision'], canonical(obj).decode(), digest(obj), pdf, sha(pdf), docx, sha(docx)))
            ctx.audit.log('public_dossier_saved', 'public_dossier', obj['revision'], cid, {'record_hash': digest(obj), 'pdf_hash': sha(pdf), 'docx_hash': sha(docx), 'truth_determined': False})
        return RedirectResponse(link(PATH+'/revision', case_id=cid, revision=obj['revision']), 303)

    def load(user, cid, revision):
        with notes_db(app) as db:
            r = db.one('SELECT * FROM public_dossier_revisions WHERE case_id=? AND revision=?', (cid, revision))
            if not r:
                raise HTTPException(404, 'Revision in diesem Fall fehlt')
            obj = read_record(r)
            if obj['case_id'] != cid or obj['revision'] != revision or sha(bytes(r['pdf'])) != r['pdf_hash'] or sha(bytes(r['docx'])) != r['docx_hash']:
                raise HTTPException(409, 'Revision oder Export verändert')
            sources = registered(db, cid)
            for e in obj['entries']:
                row = db.one('SELECT * FROM operational_findings_478 WHERE case_id=? AND finding_id=?', (cid, e['finding_id']))
                if not row or (getattr(app.state, 'report_selection', None) and not app.state.report_selection(user, cid, [row], 'intern')[0]) or checked_entry(db, user, cid, row, sources) != e:
                    raise HTTPException(409, 'Quellen- oder Prüfstand geändert; neue Revision nötig')
            return obj, bytes(r['pdf']), bytes(r['docx'])

    @app.get(PATH+'/revision')
    def reopen(request: Request, case_id: str = '', revision: str = ''):
        user, _ = case_access(app, request, case_id)
        obj, _, _ = load(user, case_id, revision)
        body = '<p>'+''.join('<a href="'+E(link(PATH+'/export', case_id=case_id, revision=revision, format=fmt))+'">'+fmt.upper()+' herunterladen</a> · ' for fmt in ('pdf', 'docx'))+'<a href="'+E(link(PATH, case_id=case_id))+'">Zurück zum Arbeitsstand</a></p>'
        return render(request, case_id, body+dossier_html(obj))

    @app.get(PATH+'/export')
    def export(request: Request, case_id: str = '', revision: str = '', format: str = 'pdf'):
        user, _ = case_access(app, request, case_id)
        _, pdf, docx = load(user, case_id, revision)
        if format not in {'pdf', 'docx'}:
            raise HTTPException(422, 'Unbekanntes Format')
        return Response(pdf if format == 'pdf' else docx, media_type='application/pdf' if format == 'pdf' else 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', headers={'Content-Disposition': 'attachment; filename="EagleEye_Quellendossier.'+format+'"', 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'})

    @app.get(PATH+'/original')
    def original(request: Request, case_id: str = '', document_id: str = ''):
        user, _ = case_access(app, request, case_id)
        source = registered(ctx.db, case_id).get(document_id)
        doc = checked_document(user, case_id, document_id)
        if not source or source['document_sha256'] != doc['document_sha256'] or source['url'] != doc['source_url']:
            raise HTTPException(409, 'Herkunft nicht unverändert')
        name = doc['stored_relpath']
        if Path(name).name != name or '\\' in name:
            raise HTTPException(409, 'Ungültiger Originalpfad')
        with (docs.root/name).open('rb') as f:
            raw = f.read(12*1024*1024+1)
        if len(raw) > 12*1024*1024 or sha(raw) != doc['document_sha256']:
            raise HTTPException(409, 'Originaldatei verändert')
        suffix = Path(doc['filename']).suffix.lower()
        suffix = suffix if suffix in {'.pdf', '.txt', '.md'} else '.bin'
        return Response(raw, media_type='application/octet-stream', headers={'Content-Disposition': 'attachment; filename="Original'+suffix+'"', 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'})
