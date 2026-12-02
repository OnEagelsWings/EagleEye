"""Ruft angemeldet jede GET-Adresse der ausgelieferten App ohne Pfadparameter auf (mit Fall), zeichnet Status und
eine Strukturprobe der Antwort auf (JSON: Schlüssel und Wahrheitswerte; HTML: Titel und Überschriften).

Aufruf (im Repository-Ordner, dessen Stand geprüft wird): python route_sweep.py <repo> <ausgabe.json>
"""
import json
import re
import sys
import tempfile
from pathlib import Path

repo = Path(sys.argv[1]).resolve()
sys.path[:0] = [str(repo / "src"), str(repo), str(repo / "PersonOSINT"), str(repo / "tests")]
from fastapi.testclient import TestClient  # noqa: E402

from eagleeye.interfaces.web.app500 import create_workspace_app500  # noqa: E402

PW = "Build471!Password_88"
tmp = Path(tempfile.mkdtemp())
app = create_workspace_app500(base_dir=tmp)
ctx = app.state.context
ctx.team_identity_359.create_initial_admin(username="chef", display_name="Chef", password=PW)
client = TestClient(app, base_url="http://127.0.0.1")
token = (tmp / "data/security_364/local_session_token").read_text(encoding="utf-8").strip()
client.get("/security/start", params={"token": token})
page = client.get("/security/login").text
csrf = re.search(r'name="csrf[_a-z]*" value="([^"]+)"', page)
client.post("/security/login", data={"username": "chef", "password": PW, **({"csrf": csrf.group(1), "csrf_token": csrf.group(1)} if csrf else {})})
# ein Auftrag mit Fall, damit fallbezogene Seiten etwas zeigen
csrf_cookie = next((v for k, v in client.cookies.items() if "csrf" in k.lower()), "")
r = client.post("/buero/auftrag/neu", data={"csrf": csrf_cookie, "client_id": "neu", "client_kind": "unternehmen", "client_name": "Muster AG",
                                           "title": "Prüfung Beispiel GmbH", "kind": "due_diligence", "purpose": "Risiken der Beispiel GmbH prüfen.",
                                           "legal_basis_key": "berechtigtes_interesse", "legal_basis_note": "Vertrag", "fee_model": "stunden",
                                           "hourly_rate": "90", "recipient": "Muster AG", "recipient_level": "mandant"}, follow_redirects=False)
loc = r.headers.get("location", "")
case_id = re.search(r"case_id=([^&]+)", loc).group(1) if "case_id=" in loc else ""


def shape(resp):
    ct = resp.headers.get("content-type", "")
    if "json" in ct:
        try:
            data = resp.json()
        except ValueError:
            return "json?"
        def walk(x, depth=0):
            if isinstance(x, dict) and depth < 2:
                return {k: walk(v, depth + 1) for k, v in sorted(x.items())}
            if isinstance(x, bool):
                return x
            return type(x).__name__
        return walk(data)
    if "html" in ct:
        t = re.search(r"<title>(.*?)</title>", resp.text, re.S)
        hs = re.findall(r"<h[12][^>]*>(.*?)</h[12]>", resp.text, re.S)[:12]
        return {"title": (t.group(1).strip() if t else ""), "h": [re.sub(r"<[^>]+>|\s+", " ", h).strip()[:60] for h in hs]}
    return ct.split(";")[0]


out = {"case": bool(case_id), "routes": {}}
skip = {"/security/logout", "/buero/sicherung/datei"}
for route in app.router.routes:
    path = getattr(route, "path", "")
    methods = getattr(route, "methods", None) or set()
    if "GET" not in methods or "{" in path or path in skip or path.startswith("/docs") or path == "/openapi.json":
        continue
    for params in ({}, {"case_id": case_id}):
        try:
            resp = client.get(path, params=params, follow_redirects=False)
            out["routes"][path + ("?case" if params else "")] = [resp.status_code, shape(resp)]
        except Exception as exc:  # noqa: BLE001
            out["routes"][path + ("?case" if params else "")] = ["EXC", type(exc).__name__ + ": " + str(exc)[:100]]
json.dump(out, open(sys.argv[2], "w"), indent=0, sort_keys=True, default=str)
print("Adressen:", len(out["routes"]), "Fall angelegt:", out["case"])
