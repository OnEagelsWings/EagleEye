"""Personenrecherche (PersonOSINT) in der Fallakte: eine Oberfläche, eine Anmeldung, Auftragsbindung, Übernahme, Löschung."""
import hashlib
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from eagleeye.application.buero import deletion, service as buero
from eagleeye.interfaces.web.app364 import COOKIE, CSRF_COOKIE
from eagleeye.interfaces.web.app500 import create_workspace_app500
from test_build471_local_ai import workspace  # noqa: F401  (fixture)
from test_build492_intel import csrf_session
from test_buero_web import _new, _screen

ws = pytest.mark.parametrize("workspace", [create_workspace_app500], indirect=True)
PW = "Build471!Password_88"
MARKER = "Personenmarker Quastenberg"
FP = hashlib.sha256(b"testclient||testclient").hexdigest()


def _accepted(client, ctx, user):
    created = _new(client)
    case_id = created.headers["location"].split("case_id=")[1].split("&")[0]
    assert _screen(client, case_id, buero.mandate(ctx, user, case_id)["version"]).status_code == 303
    return case_id


def _po(client, method, path, **kw):
    """Abruf an die eingebettete PersonOSINT-Schnittstelle wie die Oberfläche (Kennung + CSRF aus /api/auth/state)."""
    state = client.get("/personen/api/auth/state").json()
    headers = {"X-Requested-With": "EagleEye", "X-CSRF-Token": state.get("csrf", "")}
    return client.request(method, "/personen" + path, headers=headers, **kw)


def _start(app, client, case_id):
    app.state.personen.scheduler = False
    page = client.get("/workbench/personen", params={"case_id": case_id})
    assert page.status_code == 200 and "Personenrecherche beginnen" in page.text
    started = client.post("/workbench/personen", data={"csrf": client.cookies.get(CSRF_COOKIE), "case_id": case_id},
                          follow_redirects=False)
    assert started.status_code == 303 and started.headers["location"].startswith("/personen/#/case/")
    return int(started.headers["location"].split("/case/")[1].split("/")[0])


@ws
def test_one_surface_one_login(workspace):
    app, client, user, *_ = workspace
    ctx = app.state.context
    csrf_session(workspace)
    anonymous = TestClient(app)
    assert anonymous.get("/personen/", follow_redirects=False).headers["location"] == "/security/login"
    assert anonymous.get("/personen/api/auth/state").json()["authenticated"] is False
    assert anonymous.get("/personen/api/cases").status_code == 401

    case_id = _accepted(client, ctx, user)
    assert "/workbench/personen?case_id=" in client.get("/buero/auftrag", params={"case_id": case_id}).text, "menu entry"
    assert "Personenrecherche" in client.get("/").text, "Arbeitsplatz tile"
    po_case = _start(app, client, case_id)

    shell = client.get("/personen/")
    assert shell.status_code == 200 and '<meta name="ee-base" content="/personen">' in shell.text
    assert 'src="/personen/static/app.js"' in shell.text and 'href="/static/' not in shell.text
    assert "tile.openstreetmap.org" in shell.headers["content-security-policy"], "map tiles allowed on /personen only"
    assert "tile.openstreetmap.org" not in client.get("/buero").headers["content-security-policy"]
    assert client.get("/personen/static/app.js").status_code == 200
    state = client.get("/personen/api/auth/state").json()
    assert state["authenticated"] and state["state"] == "ok" and state["user"]["role"] == "admin"
    assert "ee_session" not in client.cookies, "the PersonOSINT session key never leaves the server"

    cases = _po(client, "GET", "/api/cases").json()
    mine = next(c for c in cases if c["id"] == po_case)
    assert mine["title"].startswith(buero.mandate(ctx, user, case_id)["aktenzeichen"])
    full = _po(client, "GET", f"/api/cases/{po_case}").json()
    assert full["purpose"].startswith("Prüfen, ob Geschäftsführung") and "Art. 6 Abs. 1 lit. f" in full["legal_basis"]

    # Was die Fallakte führt, ist hier gesperrt
    assert _po(client, "POST", "/api/cases", json={"title": "frei"}).status_code == 403
    assert _po(client, "POST", "/api/auth/logout").status_code == 403
    assert _po(client, "DELETE", f"/api/cases/{po_case}").status_code == 403
    assert _po(client, "PUT", f"/api/cases/{po_case}/members", json=[]).status_code == 403
    assert _po(client, "POST", "/api/admin/users", json={}).status_code == 403
    again = client.get("/workbench/personen", params={"case_id": case_id}, follow_redirects=False)
    assert again.status_code == 303 and again.headers["location"] == f"/personen/#/case/{po_case}/overview"
    back = client.get("/workbench/personen/akte", params={"po_case": po_case}, follow_redirects=False)
    assert back.headers["location"] == f"/buero/auftrag?case_id={case_id}"


@ws
def test_network_only_while_mandate_released(workspace):
    app, client, user, *_ = workspace
    ctx = app.state.context
    csrf_session(workspace)
    case_id = _accepted(client, ctx, user)
    po_case = _start(app, client, case_id)
    platform = app.state.personen.platform
    entity = _po(client, "POST", f"/api/cases/{po_case}/entities", json={"type": "person", "label": "Erika Muster"}).json()
    ctx.db.execute("UPDATE buero_mandates SET status='angehalten' WHERE case_id=?", (case_id,))
    blocked = _po(client, "POST", f"/api/cases/{po_case}/search", json={"entity_id": entity["id"], "sources": ["wikipedia"]})
    assert blocked.status_code == 423 and "Warnsignals angehalten" in blocked.json()["detail"]
    from personosint.service import OpsecBlocked
    with pytest.raises(OpsecBlocked, match="angehalten"):  # auch Überwachung und Tiefenrecherche im Hintergrund
        platform.case_http(platform.get_case(po_case))
    assert _po(client, "POST", f"/api/cases/{po_case}/findings", json={"title": "Notiz ohne Netz"}).status_code == 201
    closed = client.get("/workbench/personen", params={"case_id": case_id})
    assert closed.status_code == 303 or "Personenrecherche" in closed.text


@ws
def test_confirmed_findings_become_leads(workspace):
    app, client, user, *_ = workspace
    ctx = app.state.context
    csrf_session(workspace)
    case_id = _accepted(client, ctx, user)
    po_case = _start(app, client, case_id)
    for title, url, confirmed in (("Handelsregister-Eintrag", "https://www.handelsregister.de/eintrag-1", True),
                                  ("Unklarer Treffer", "https://example.org/unklar", False),
                                  ("Ohne TLS", "http://example.org/alt", True)):
        assert _po(client, "POST", f"/api/cases/{po_case}/findings",
                   json={"title": title, "url": url, "confirmed": confirmed}).status_code == 201
    page = client.get("/workbench/personen/uebernehmen", params={"po_case": po_case})
    assert page.status_code == 200 and "neu übernehmbar: 1" in page.text and "Handelsregister-Eintrag" in page.text
    token = client.cookies.get(CSRF_COOKIE)
    assert client.post("/workbench/personen/uebernehmen", data={"csrf": token, "case_id": case_id}).status_code == 422
    done = client.post("/workbench/personen/uebernehmen", data={"csrf": token, "case_id": case_id, "confirm": "yes"},
                       follow_redirects=False)
    assert done.status_code == 303 and done.headers["location"].startswith("/workbench/leads483")
    leads = client.get("/workbench/leads483", params={"case_id": case_id}).text
    assert "Handelsregister-Eintrag" in leads and "example.org/unklar" not in leads
    assert "neu übernehmbar: 0" in client.get("/workbench/personen/uebernehmen", params={"case_id": case_id}).text


@ws
def test_access_follows_the_mandate_team(workspace):
    app, client, user, *_ = workspace
    ctx = app.state.context
    csrf_session(workspace)
    case_id = _accepted(client, ctx, user)
    po_case = _start(app, client, case_id)
    ctx.team_governance_359.create_user(identity=user, username="mitarbeiter", display_name="Mit Arbeiter",
                                        global_role="investigator", password=PW)
    other = TestClient(app)
    session = ctx.team_identity_359.authenticate(username="mitarbeiter", password=PW, client_fingerprint=FP)
    other.cookies.set(COOKIE, session.token)
    other.cookies.set(CSRF_COOKIE, session.csrf_token)
    assert other.get("/workbench/personen", params={"case_id": case_id}).status_code == 403
    assert _po(other, "GET", f"/api/cases/{po_case}").status_code == 403
    assert all(c["id"] != po_case for c in _po(other, "GET", "/api/cases").json())


@ws
def test_deleting_the_mandate_deletes_the_person_research(workspace):
    app, client, user, *_ = workspace
    ctx = app.state.context
    base = Path(ctx.base_dir)
    csrf_session(workspace)
    case_id = _accepted(client, ctx, user)
    po_case = _start(app, client, case_id)
    entity = _po(client, "POST", f"/api/cases/{po_case}/entities", json={"type": "person", "label": MARKER})
    assert entity.status_code in (200, 201)
    assert _po(client, "POST", f"/api/cases/{po_case}/findings", json={"title": MARKER, "url": "https://example.org/m"}).status_code == 201
    platform = app.state.personen.platform
    assert any(MARKER.encode() in p.read_bytes() for p in (base / "data/personen").rglob("*") if p.is_file())

    buero.set_status(ctx, user, case_id, {"status": "in_arbeit"})
    buero.set_status(ctx, user, case_id, {"status": "abgeschlossen"}, today=date(2020, 1, 15))
    row = buero.mandate(ctx, user, case_id)
    deletion.delete_case(ctx, user, case_id, {"confirm": row["aktenzeichen"], "checked": "on"})
    assert platform.db.one("SELECT id FROM cases WHERE id = ?", (po_case,)) is None
    assert ctx.db.one("SELECT 1 FROM personen_links WHERE case_id=?", (case_id,)) is None
    leftovers = [str(p) for p in (base / "data/personen").rglob("*") if p.is_file() and MARKER.encode() in p.read_bytes()]
    assert leftovers == [], "no byte of the person research may remain"


@ws
def test_cases_of_a_former_single_installation_are_adopted_as_copy(workspace, tmp_path_factory, monkeypatch):
    from personosint.api import create_app
    from personosint.config import Settings
    from personosint.service import current_user

    from eagleeye.interfaces.web import personen as module

    app, client, user, *_ = workspace
    csrf_session(workspace)
    legacy = tmp_path_factory.mktemp("EagleEye-PersonOSINT")
    old = create_app(settings=Settings(data_dir=legacy, database_url="", key_file="", require_2fa=False), start_scheduler=False,
                     announce_setup=False)
    owner = old.state.auth.create_user("qa471", "QA alt", "analyst", "Altes-Passwort-2024!x", must_change=False)
    token = current_user.set(old.state.auth.get_user(owner["id"]))
    old.state.platform.create_case({"title": "Alter Fall", "case_type": "personensuche",
                                    "purpose": "Bestehende Recherche aus der Einzelinstallation", "legal_basis": "Auftrag"})
    current_user.reset(token)
    old.state.platform.db.close()
    before = sorted(p.name for p in legacy.iterdir())
    monkeypatch.setattr(module, "_legacy_source", lambda: legacy)
    app.state.personen.scheduler = False
    titles = [c["title"] for c in _po(client, "GET", "/api/cases").json()]
    assert "Alter Fall" in titles, "same username sees its former cases"
    assert sorted(p.name for p in legacy.iterdir()) == before, "the original stays untouched"
    assert (Path(app.state.context.base_dir) / "data/personen/UEBERNOMMEN.txt").is_file()


def test_vault_fallakte_points_to_the_vault_surface(tmp_path):
    from personosint.fallakte import VAULT_PERSONEN

    app = create_workspace_app500(base_dir=tmp_path, personen=VAULT_PERSONEN)
    ctx = app.state.context
    ctx.team_identity_359.create_initial_admin(username="qa471", display_name="QA", password=PW)
    session = ctx.team_identity_359.authenticate(username="qa471", password=PW, client_fingerprint=FP)
    user = ctx.team_identity_359.validate_session(session.token, client_fingerprint=FP, touch=False)
    case = ctx.team_governance_359.create_case(identity=user, title="Vault-Fall", client="QA", purpose="Vault-Hinweis prüfen",
                                               legal_basis="public_data")
    with TestClient(app) as client:
        client.cookies.set(COOKIE, session.token)
        page = client.get("/workbench/personen", params={"case_id": case["case_id"]})
        assert page.status_code == 503 and "Vault-Oberfläche" in page.text
        assert client.get("/personen/api/cases").status_code == 503
    assert not (tmp_path / "data/personen").exists(), "no second person database inside the vault"
    ctx.close()


@ws
def test_rights_follow_mandate_changes_on_every_request(workspace):
    """Codex P1 (PR #110): Fallliste und Schreibrechte folgen dem Auftragsteam auch nach dem ersten Öffnen."""
    app, client, user, *_ = workspace
    ctx = app.state.context
    admin_csrf = csrf_session(workspace)
    case_id = _accepted(client, ctx, user)
    assert client.post("/buero/team/benutzer", data={"csrf": admin_csrf, "username": "anna.ermittlerin", "display_name": "Anna",
                                                     "global_role": "investigator", "password": PW}).status_code in (303, 200)

    def team(action, role, reason=""):
        token = client.cookies.get(CSRF_COOKIE)
        path = "/buero/auftrag/team" + ("/entziehen" if action == "remove" else "")
        data = {"csrf": token, "case_id": case_id, "username": "anna.ermittlerin", "case_role": role}
        if reason:
            data["reason"] = reason
        assert client.post(path, data=data, follow_redirects=False).status_code == 303

    team("add", "investigator")
    anna = TestClient(app)
    session = ctx.team_identity_359.authenticate(username="anna.ermittlerin", password=PW, client_fingerprint=FP)
    anna.cookies.set(COOKIE, session.token)
    anna.cookies.set(CSRF_COOKIE, session.csrf_token)
    app.state.personen.scheduler = False
    started = anna.post("/workbench/personen", data={"csrf": session.csrf_token, "case_id": case_id}, follow_redirects=False)
    assert started.status_code == 303
    po_case = int(started.headers["location"].split("/case/")[1].split("/")[0])
    assert app.state.personen.platform.get_case(po_case)["owner_id"] is None, "no permanent owner rights"
    assert _po(anna, "POST", f"/api/cases/{po_case}/entities", json={"type": "person", "label": "Erika"}).status_code == 201

    team("add", "read_only")
    team("remove", "investigator", "Nur noch lesend beteiligt, Übergabe an Kollegin")
    assert _po(anna, "GET", f"/api/cases/{po_case}").status_code == 200, "still allowed to read"
    downgraded = _po(anna, "POST", f"/api/cases/{po_case}/entities", json={"type": "person", "label": "Max"})
    assert downgraded.status_code == 403, "read-only mandate role cannot write any more"

    team("remove", "read_only", "Auftrag abgegeben, kein Zugriff mehr nötig")
    assert all(c["id"] != po_case for c in _po(anna, "GET", "/api/cases").json()), "list no longer shows the case"
    assert _po(anna, "GET", f"/api/cases/{po_case}").status_code == 403
