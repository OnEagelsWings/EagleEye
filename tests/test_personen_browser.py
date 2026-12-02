"""Personenrecherche in echtem Chromium: aus dem Auftrag starten, Oberfläche unter /personen, alle Reiter, zurück zur Akte."""
import os
import socket
import threading
import time
from urllib.parse import parse_qs, urlencode, urlparse

import uvicorn

from eagleeye.interfaces.web.server import create_workspace_app

PW = "Build471!Password_88"
TABS = ("Übersicht", "Personen & Profile", "Suche & Treffer", "Tiefenrecherche", "Verbindungen", "Fakten & Bewertung",
        "Zeitleiste & Karte", "Aufgaben", "Dossier & Export", "OPSEC", "Protokoll")


def test_person_research_inside_the_case_file(tmp_path):
    from playwright.sync_api import sync_playwright

    app = create_workspace_app(base_dir=tmp_path)
    app.state.personen.scheduler = False
    ctx = app.state.context
    ctx.team_identity_359.create_initial_admin(username="chef", display_name="Chef", password=PW)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 15
        while not server.started and time.monotonic() < deadline:
            time.sleep(.05)
        base = f"http://127.0.0.1:{port}"
        with sync_playwright() as runtime:
            browser = runtime.chromium.launch(executable_path=os.environ.get("EAGLEEYE_CHROMIUM_PATH") or None)
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 900})
                problems = []
                page.on("console", lambda m: problems.append(m.text) if m.type == "error" else None)
                page.on("pageerror", lambda e: problems.append(str(e)))
                page.on("response", lambda r: problems.append(f"HTTP {r.status} {r.url}") if r.status >= 400 else None)
                token = (tmp_path / "data/security_364/local_session_token").read_text(encoding="utf-8").strip()
                page.goto(base + "/security/start?" + urlencode({"token": token}))
                page.locator('input[name="username"]').fill("chef")
                page.locator('input[name="password"]').fill(PW)
                page.get_by_role("button", name="Anmelden", exact=True).click()
                page.wait_for_load_state()

                page.get_by_role("link", name="+ Neuer Auftrag").click()
                page.get_by_label("Art des Mandanten").select_option("unternehmen")
                page.get_by_label("Name", exact=True).fill("Muster AG")
                page.get_by_label("Titel des Auftrags").fill("Hintergrundprüfung Erika Muster")
                page.get_by_label("Auftrag und Zweck (was soll geklärt werden, wofür?)").fill("Angaben im Lebenslauf der Bewerberin prüfen.")
                page.locator('select[name="legal_basis_key"]').select_option("einwilligung")
                page.get_by_role("button", name="Auftrag anlegen").click()
                page.wait_for_url("**done=created**")
                case_id = parse_qs(urlparse(page.url).query)["case_id"][0]
                for question in ("beziehung", "schutz", "schutzanordnung", "anschrift"):
                    page.locator(f'input[name="q_{question}"][value="nein"]').check()
                page.locator('input[name="q_identitaet"][value="ja"]').check()
                page.get_by_label("Ausweis eingesehen (keine Kopie ohne Rechtsgrundlage)").check()
                page.get_by_label("Auftrag annehmen").check()
                page.get_by_role("button", name="Prüfung speichern").click()
                page.wait_for_url("**done=screened**")

                menu = page.get_by_role("navigation", name="Hauptnavigation")
                menu.get_by_role("link", name="Personenrecherche").click()
                assert "Einwilligung" in page.locator("main").inner_text(), "legal basis comes from the mandate"
                page.get_by_role("button", name="Personenrecherche beginnen").click()
                page.wait_for_url("**/personen/#/case/**")
                page.locator(".case-header h1").wait_for()
                assert "Hintergrundprüfung Erika Muster" in page.locator(".case-header").inner_text()
                assert page.get_by_role("link", name="← Arbeitsplatz").is_visible()
                assert page.locator("#btn-new-case").is_hidden(), "new cases start from a mandate"
                assert page.locator("#auth-root").is_hidden(), "no second login"

                for label in TABS:
                    page.locator("nav.tabs a", has_text=label).click()
                    page.wait_for_timeout(400)  # Karte: Zoom-Animation abwarten, bevor der Reiter wechselt
                    page.wait_for_function("() => document.querySelector('#tab').innerText.trim().length > 0", timeout=15000)
                    offline = [p for p in problems if p.startswith("Failed to load resource")]  # Kartenkacheln ohne Internet
                    assert not [p for p in problems if p not in offline], (label, problems)
                page.screenshot(path=str(tmp_path / "personen.png"))

                page.get_by_role("link", name="↩ Zur Auftragsakte").click()
                page.wait_for_url("**/buero/auftrag?**")
                assert parse_qs(urlparse(page.url).query)["case_id"][0] == case_id
                assert not [p for p in problems if "tile.openstreetmap.org" not in p and not p.startswith("Failed to load resource")], problems
            finally:
                browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)
