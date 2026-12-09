"""Deterministic public-document working dossier. No network or AI."""
import hashlib
import json
import re
from decimal import Decimal
from io import BytesIO
from xml.sax.saxutils import escape

STATUS = {'not_queried': 'Quelle nicht abgefragt', 'no_hit': 'Kein Treffer',
          'failed': 'Abruf fehlgeschlagen', 'hit': 'Treffer', 'pending': 'Abruf unterbrochen oder läuft'}
ROW = re.compile(r'Vorgang=([A-Za-z0-9._/-]{1,60});Los=([A-Za-z0-9._/-]{1,40});Zeitraum=(\d{4});Betrag=(\d{1,15}(?:\.\d{1,2})?);Währung=([A-Z]{3});Steuer=(netto|brutto|offen);Wertart=(geschätzt|vergeben|offen)')
REVIEWED = {'reviewed_self', 'reviewed_second_account'}


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def normalize(value):
    return ' '.join(str(value).split())


def amount_row(text):
    match = ROW.fullmatch(normalize(text))
    if not match:
        return None
    keys = ('scope', 'lot', 'period', 'amount', 'currency', 'tax', 'kind')
    return dict(zip(keys, match.groups()))


def vocabulary(text):
    found = []
    for label, pattern in (('netto / excluding VAT', r'\bnetto\b|excluding VAT'), ('brutto / including VAT', r'\bbrutto\b|including VAT'), ('geschätzt / estimated', r'geschätzt|estimated'), ('Vertrags-/Zuschlagswert', r'contract value|award value|zuschlagswert|vergeben')):
        if re.search(pattern, text, re.I):
            found.append(label)
    return found


def classify(note, doc, anchor, source):
    """Inputs must have been checked by the existing document and review services."""
    quote = anchor['text_excerpt']
    if (note['source_excerpt'] != quote or note['anchor_hash'] != anchor['record_hash']
            or note['document_sha256'] != doc['document_sha256'] or note['source_url'] != doc['source_url']):
        raise ValueError('Fundstellen-Snapshot stimmt nicht')
    if (doc['document_id'] != anchor['document_id'] or doc['case_id'] != anchor['case_id']
            or note['case_id'] != doc['case_id'] or note['document_id'] != doc['document_id']
            or note['anchor_id'] != anchor['anchor_id']):
        raise ValueError('Fremde Fundstelle')
    if source['document_id'] != doc['document_id'] or source['document_sha256'] != doc['document_sha256']:
        raise ValueError('Herkunftsregistrierung verändert')
    literal = normalize(note['interpretation']) == normalize(quote)
    human = note['review_state'] in REVIEWED
    kind = note['kind']
    if kind == 'hypothesis':
        label = 'Hypothese – nicht bestätigt'
    elif kind in {'counterevidence', 'uncertainty'}:
        label = 'Offener Widerspruch / offene Frage'
    elif kind == 'observation' and literal and human and source['origin_kind'] in {'original', 'synthetic'}:
        label = 'Befund – geprüfter Wortlaut, keine unabhängige Bestätigung'
    elif kind == 'observation':
        label = 'Offen – Aussage nicht als Befund freigegeben'
    else:
        label = 'Quellenauszug – Original nicht gesichert' if source['origin_kind'] == 'excerpt' else 'Originalzitat – keine Aussagefreigabe'
    # Only a full, human-reviewed, exact structured row supports computation.
    amount = amount_row(quote) if label.startswith('Befund') else None
    return {'finding_id': note['finding_id'], 'finding_hash': note['record_hash'], 'label': label,
            'proposal': note['interpretation'] if not literal else '', 'quote': quote,
            'review_state': note['review_state'], 'review_reason': note['review_reason'],
            'reviewer': note['reviewed_by'], 'document_id': doc['document_id'], 'title': doc['title'],
            'url': doc['source_url'], 'document_sha256': doc['document_sha256'],
            'anchor_id': anchor['anchor_id'], 'anchor_hash': anchor['record_hash'],
            'page': anchor['page_number'], 'block': anchor['ordinal'], 'imported_at': doc['created_at'],
            'retrieved_at': source['retrieved_at'], 'origin_kind': source['origin_kind'], 'amount': amount, 'amount_vocabulary': vocabulary(quote)}


def compare_amounts(entries, expected=''):
    rows = [(e, e['amount']) for e in entries if e['amount']]
    result = []
    if expected and not any('|'.join((r['scope'], r['lot'], r['period'])) == expected for _, r in rows):
        result.append({'text': 'Erwartete Tabellenzeile fehlt in den geprüften Markierungen: '+expected+'; kein Nullwert und keine Aussage über das ganze Dokument.', 'refs': []})
    if len(rows) != 2:
        for entry in entries:
            if entry['amount_vocabulary']:
                result.append({'text': 'Wert-/Steuerbegriffe im Auszug: '+', '.join(entry['amount_vocabulary'])+'. Keine automatische Betragszuordnung.', 'refs': [entry['finding_id']]})
        result.append({'text': 'Kein automatischer Betragsvergleich: genau zwei geprüfte strukturierte Zeilen erforderlich.', 'refs': []})
        return result
    (a, x), (b, y) = rows
    ids = [a['finding_id'], b['finding_id']]
    if a['document_sha256'] == b['document_sha256']:
        result.append({'text': 'Keine zwei unterschiedlichen Originale.', 'refs': ids})
        return result
    different = [k for k in ('scope', 'lot', 'period', 'currency', 'tax', 'kind') if x[k] != y[k]]
    if 'offen' in (x['tax'], y['tax'], x['kind'], y['kind']):
        different.append('Steuerbasis/Wertart offen')
    if different:
        result.append({'text': 'Vergleichbarkeit nicht belegt: '+', '.join(different)+'. Keine Differenz als Mehrkosten, Zahlung oder Rechtsverstoß ausgewiesen.', 'refs': ids})
    else:
        delta = Decimal(y['amount'])-Decimal(x['amount'])
        result.append({'text': f'Nominale Differenz B minus A: {delta:.2f} {x["currency"]}. Gleiche deklarierte Bezugsmerkmale; keine Aussage über Zahlungen.', 'refs': ids})
    return result


def sections(obj):
    """Identical semantic content for PDF, DOCX and HTML."""
    yield 'Auftrag / Leitfrage', [obj['title'], obj['purpose'], 'Revision: '+obj['revision'], 'Interner Arbeitsstand; keine Produktions- oder externe Dossierfreigabe. Herkunfts- und Abrufangaben stammen vom Bediener.', obj['coverage']]
    yield 'Abrufstatus', [STATUS[a['status']]+': '+a['source']+' | '+a['at']+(' | TED-Suche '+a['search_id'] if a.get('search_id') else '') for a in obj['attempts']] or [STATUS['not_queried']+': TED (kein protokollierter Abruf in diesem Arbeitsablauf)']
    for i, e in enumerate(obj['entries'], 1):
        content = [e['label'], ('Quellenauszug (kein Original): ' if e['origin_kind'] == 'excerpt' else 'Originaltextauszug: ')+e['quote']]
        if e['proposal']:
            content.append('Nicht bestätigter Aussageentwurf: '+e['proposal'])
        content += ['Prüfstatus: '+e['review_state']+' | '+e['reviewer']+' | '+e['review_reason'],
                    'Dokument: '+e['title']+' | '+e['document_id'], 'Herkunft: '+e['url'],
                    'Seite '+str(e['page'])+' / Block '+str(e['block'])+' | Anker: '+e['anchor_id'],
                    'Dokument-SHA256: '+e['document_sha256'], 'Anker-SHA256: '+e['anchor_hash'],
                    'Abrufdatum (Bedienerangabe): '+e['retrieved_at']+' | Import: '+e['imported_at']+' | '+e['origin_kind']]
        yield f'Fundstelle {i} | {e["finding_id"]}', content
    yield 'Beträge und offene Prüfpunkte', [c['text']+(' | Fundstellen: '+', '.join(c['refs']) if c['refs'] else '') for c in obj['checks']]


def pdf_bytes(obj):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
    out = BytesIO()
    doc = SimpleDocTemplate(out, pagesize=A4, leftMargin=42, rightMargin=42, topMargin=42, bottomMargin=42)
    head = ParagraphStyle('head', fontName='Helvetica-Bold', fontSize=13, leading=17, spaceBefore=11, spaceAfter=6, textColor=colors.HexColor('#126761'), keepWithNext=True)
    body = ParagraphStyle('body', fontName='Helvetica', fontSize=9, leading=12.5, spaceAfter=5, splitLongWords=True, textColor=colors.HexColor('#183047'))
    story = [Paragraph('EagleEye | Quellendossier', head), Spacer(1, 7)]
    for heading, lines in sections(obj):
        story.append(Paragraph(escape(heading), head))
        for line in lines:
            story.append(Paragraph(escape(str(line)).replace('\n', '<br/>'), body))
    def footer(canvas, _doc):
        canvas.setFont('Helvetica', 8)
        canvas.drawString(42, 23, 'EagleEye | Interner Arbeitsstand')
        canvas.drawRightString(A4[0]-42, 23, str(canvas.getPageNumber()))
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return out.getvalue()


def docx_bytes(obj):
    from docx import Document
    from docx.shared import Mm, Pt, RGBColor
    out = BytesIO()
    document = Document()
    sec = document.sections[0]
    sec.page_width, sec.page_height = Mm(210), Mm(297)
    sec.left_margin = sec.right_margin = Mm(18)
    sec.top_margin = sec.bottom_margin = Mm(18)
    normal = document.styles['Normal']
    normal.font.name = 'Arial'
    normal.font.size = Pt(10)
    normal.paragraph_format.space_after = Pt(4)
    for name in ('Title', 'Heading 1'):
        style = document.styles[name]
        style.font.name = 'Arial'
        style.font.color.rgb = RGBColor.from_string('126761')
    document.add_heading('EagleEye | Quellendossier', 0)
    for heading, lines in sections(obj):
        document.add_heading(heading, level=1)
        for line in lines:
            document.add_paragraph(str(line))
    sec.footer.paragraphs[0].text = 'EagleEye | Interner Arbeitsstand – bearbeitbare Kopie'
    document.save(out)
    return out.getvalue()
