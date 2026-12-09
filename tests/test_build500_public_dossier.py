"""Build500 integration regression; requires the full EagleEye environment."""
import re
from io import BytesIO
from datetime import datetime
import pytest
import fitz
from docx import Document
from reportlab.pdfgen import canvas
from eagleeye.interfaces.web.app500 import create_workspace_app500
from eagleeye.interfaces.web.findings478 import notes_for_case
from test_build471_local_ai import workspace
from test_build478_findings import csrf_session

pytestmark = pytest.mark.parametrize("workspace", [create_workspace_app500], indirect=True)
PATH = "/workbench/sachrecherche"


def test_public_dossier_existing_case_without_model(workspace):
    app, client, user, cid, _, other, _ = workspace
    ctx = app.state.context
    token = csrf_session(workspace)
    docs = ctx.document_intelligence_458
    base = {"case_id": cid, "csrf": token}
    anchors = []
    for name, amount, tax, kind, page in [
        ("A", "100000.00", "netto", "geschätzt", 2),
        ("B", "124950.00", "brutto", "vergeben", 3),
    ]:
        row = f"Vorgang=TEST-06;Los=1;Zeitraum=2025;Betrag={amount};Währung=EUR;Steuer={tax};Wertart={kind}"
        buf = BytesIO()
        c = canvas.Canvas(buf)
        for _ in range(page-1):
            c.drawString(40, 750, "SYNTHETISCHES VORBLATT")
            c.showPage()
        c.setFont("Helvetica", 9)
        c.drawString(40, 750, row)
        c.save()
        raw = buf.getvalue()
        d = docs.import_bytes(identity=user, case_id=cid, filename=name+".pdf", raw=raw,
                              title="Synthetic "+name, source_url="https://example.invalid/"+name)
        did = d["document_id"]
        document = docs._document(did)
        a = next(a for a in docs.anchors(identity=user, document_id=did)["anchors"]
                 if a["page_number"] == page)
        anchors.append((did, a))
        registered = client.post(PATH+"/source", data={**base, "approved":"yes",
            "document_id":did, "origin_kind":"synthetic", "retrieved_at":document["created_at"][:10]},
            follow_redirects=False)
        assert registered.status_code == 303, registered.text
        def add(text, title):
            res = client.post("/workbench/findings", data={**base, "anchor_ref":did+"|"+a["anchor_id"],
                "title":title, "interpretation":text, "kind":"observation", "protection":"intern"},
                follow_redirects=False)
            assert res.status_code == 303, res.text
            note = next(n for n in notes_for_case(app,cid) if n["title"]==title)
            review = client.post("/workbench/report/review", data={**base, "finding_id":note["finding_id"],
                "expected_hash":note["record_hash"], "decision":"reviewed",
                "reason":"Synthetic source reviewed by QA."}, follow_redirects=False)
            assert review.status_code == 303, review.text
        add(a["text_excerpt"], "Literal "+name)
        if name == "A":
            add("Betrag 999999 EUR ausgezahlt.", "Unsupported proposal")
    home = client.get(PATH, params={"case_id":cid})
    assert home.status_code == 200
    snapshot = re.search(r'name="snapshot" value="([^"]+)"', home.text).group(1)
    saved = client.post(PATH+"/save", data={**base, "approved":"yes", "snapshot":snapshot,
        "expected":"TEST-06|1|2024"}, follow_redirects=False)
    assert saved.status_code == 303, saved.text
    revision = saved.headers["location"]
    opened = client.get(revision)
    assert opened.status_code == 200
    assert "Vergleichbarkeit nicht belegt" in opened.text
    assert "Offen" in opened.text and "2024" in opened.text
    for did,a in anchors:
        assert did in opened.text and a["anchor_id"] in opened.text
    from urllib.parse import urlparse, parse_qs
    rev = parse_qs(urlparse(revision).query)["revision"][0]
    pdf = client.get(PATH+"/export",params={"case_id":cid,"revision":rev,"format":"pdf"})
    assert pdf.status_code == 200
    with fitz.open(stream=pdf.content,filetype="pdf") as out:
        text = " ".join(p.get_text() for p in out)
        assert "Vergleichbarkeit nicht belegt" in text
        assert "Seite 2" in text and "Seite 3" in text
    docx = client.get(PATH+"/export",params={"case_id":cid,"revision":rev,"format":"docx"})
    assert docx.status_code == 200
    text = "\n".join(p.text for p in Document(BytesIO(docx.content)).paragraphs)
    assert "Nicht bestätigter Aussageentwurf" in text
    assert "999999" in text and "2024" in text
    assert client.get(PATH+"/export",params={"case_id":other,"revision":rev,"format":"pdf"}).status_code in (403,404)
