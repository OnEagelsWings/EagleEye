"""Personenrecherche (PersonOSINT) als Teil der Fallakte: eine Oberfläche, eine Anmeldung.

* ``/personen/…`` – die PersonOSINT-Oberfläche samt Schnittstelle, eingebettet. Angemeldet wird nur in der Fallakte.
  Der Zugang entsteht serverseitig: ein PersonOSINT-Konto je Fallakte-Konto (Rolle aus der Fallakte) und eine
  Sitzung, deren Schlüssel den Server nie verlässt. Eigene Anmeldung, Passwörter, Zwei-Faktor, Benutzerverwaltung,
  eigene Sicherungen und frei angelegte Fälle sind hier gesperrt – das alles führt die Fallakte.
* ``/workbench/personen?case_id=…`` – öffnet die Personenrecherche des Auftrags und legt sie beim ersten Mal an.
  Zweck und Rechtsgrundlage kommen aus dem Auftrag. Zugriff nur mit Zugriff auf den Auftrag (bei jedem Abruf geprüft).
* Netzabrufe (Suche, Folgesuchen, Tiefenrecherche, Überwachung, Beweissicherung) nur, solange der Auftrag
  freigegeben ist: dieselbe Sperre wie in der übrigen Fallakte (``research_gate``), auch für Hintergrundläufe.
* ``/workbench/personen/uebernehmen`` – bestätigte Treffer als *ungeprüfte* Suchhinweise in die Akte (Build 483/493).
* Löschung: Der verknüpfte Personenfall wird mit dem Auftrag gelöscht (``case_deletion_hooks``); die Daten liegen
  im Arbeitsordner der Fallakte und sind damit in deren verschlüsselter Sicherung enthalten.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import threading
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from urllib.parse import urlencode

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.concurrency import run_in_threadpool

from .app364 import CSRF_COOKIE
from .buero import _form, _maybe_user
from .findings478 import verify_post
from .operations476 import case_access, page

PREFIX = "/personen"
#: Rolle in der Fallakte -> Rolle in PersonOSINT
ROLE_MAP = {"system_administrator": "admin", "investigator": "analyst", "reviewer": "pruefer", "read_only": "leser"}
TABLES = (
    """CREATE TABLE IF NOT EXISTS personen_links(case_id TEXT PRIMARY KEY, po_case_id INTEGER NOT NULL UNIQUE,
        created_by TEXT NOT NULL, created_at TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS personen_users(user_id TEXT PRIMARY KEY, po_user_id INTEGER NOT NULL UNIQUE)""",
)
#: Schreibende Abrufe, die das Netz anfragen – vorab gegen die Auftragsfreigabe geprüft (``case_http`` prüft zusätzlich)
NETWORK_ACTIONS = re.compile(r"^/(search|entities/\d+/deep/start|entities/\d+/pivots/run(-all)?|watches(/\d+/run)?|"
                             r"evidence|evidence/confirmed)$")
BLOCKED = {
    "auth": "Anmeldung, Passwort und Zwei-Faktor führt die Fallakte (Menü: Mein Konto).",
    "users": "Benutzer und Rollen verwaltet die Büroleitung in der Fallakte (Büro → Team).",
    "backup": "Die Datensicherung der Fallakte (Büro → Datensicherung) schließt die Personenrecherche ein.",
    "new": "Eine Personenrecherche beginnt in der Auftragsakte: Menü Recherche → Personenrecherche.",
    "delete": "Die Personenrecherche wird mit dem Auftrag gelöscht (Löschfrist in der Auftragsakte).",
    "members": "Wer am Auftrag arbeitet, legt die Auftragsakte fest (Büro → Team / Auftragsakte).",
    "access": "Kein Zugriff auf den zugehörigen Auftrag.",
}


class _AnyHost(tuple):
    """Die Hostprüfung übernimmt die Fallakte (Transportgrenze); PersonOSINT prüft eingebettet nicht erneut."""

    def __contains__(self, item: object) -> bool:  # noqa: D105
        return True


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _po_username(username: str) -> str:
    name = re.sub(r"[^a-z0-9._-]", "-", str(username or "").casefold()).strip("-.")[:40]
    return name if len(name) >= 3 else ("fa-" + name + "-" + hashlib.sha256(str(username).encode()).hexdigest()[:6])[:40]


def _legacy_source() -> Path | None:
    """Datenordner einer bisherigen Einzelinstallation von PersonOSINT (nur Windows, dort lag sie)."""
    if os.name != "nt":
        return None
    from personosint.config import default_data_dir

    return default_data_dir()


def _adopt_legacy(target: Path) -> str:
    """Einmalig: Fälle der bisherigen Einzelinstallation übernehmen (Kopie, das Original bleibt unberührt)."""
    source = _legacy_source()
    if source is None or (target / "personosint.sqlite3").exists():
        return ""
    if not ((source / "personosint.sqlite3").is_file() and (source / "secret.key").is_file()):
        return ""
    shutil.copytree(source, target, dirs_exist_ok=True, ignore=shutil.ignore_patterns("backups", "*.lock", "*-journal"))
    (target / "UEBERNOMMEN.txt").write_text(f"Übernommen aus {source} am {_now()}\n", encoding="utf-8")
    return str(source)


class Personen:
    """Die eingebettete PersonOSINT-Instanz einer Fallakte (beim ersten Gebrauch erzeugt)."""

    def __init__(self, outer, data_dir: Path, *, scheduler: bool = True, disabled: str = ""):
        self.outer = outer
        self.disabled = disabled
        self.ctx = outer.state.context
        self.data_dir = Path(data_dir)
        self.scheduler = scheduler
        self._app = None
        self._lock = threading.Lock()
        self._tokens: dict[str, str] = {}
        self.adopted_from = ""

    # ---------------------------------------------------------------- Instanz
    @property
    def unavailable_reason(self) -> str:
        return self.disabled or ("" if self.available else "PersonOSINT ist in dieser Installation nicht enthalten.")

    @property
    def available(self) -> bool:
        if self.disabled:
            return False
        from eagleeye.infrastructure.providers.personosint_bridge import _personosint

        try:
            if _personosint() is None:
                return False
            import personosint.api  # noqa: F401  # prüft auch die Bibliotheken der Oberfläche (z. B. python-docx)
            return True
        except Exception:  # noqa: BLE001 - unvollständige Installation: Hinweis statt Absturz
            return False

    def app(self):
        with self._lock:
            if self._app is None:
                if not self.available:
                    raise HTTPException(503, self.unavailable_reason)
                from personosint.api import create_app
                from personosint.config import Settings

                self.data_dir.mkdir(parents=True, exist_ok=True)
                self.adopted_from = _adopt_legacy(self.data_dir)
                settings = Settings(data_dir=self.data_dir, database_url="", key_file="", require_2fa=False,
                                    backup_dir="", backup_hour="", backup_passphrase="")
                app = create_app(settings=settings, start_scheduler=self.scheduler, announce_setup=False)
                app.state.settings.allowed_hosts = _AnyHost()
                app.state.platform.network_gate = self.gate
                db = app.state.platform.db
                if db.dialect == "sqlite":
                    with db._lock:  # gelöschte Fälle werden überschrieben, nicht nur freigegeben (wie in der Fallakte)
                        db._conn.execute("PRAGMA secure_delete = ON")
                self._app = app
        return self._app

    @property
    def platform(self):
        return self.app().state.platform

    @property
    def auth(self):
        return self.app().state.auth

    # ---------------------------------------------------------------- Verknüpfung
    def link_for_case(self, case_id: str) -> dict | None:
        return self.ctx.db.one("SELECT * FROM personen_links WHERE case_id=?", (str(case_id),))

    def link_for_po(self, po_case_id: int) -> dict | None:
        return self.ctx.db.one("SELECT * FROM personen_links WHERE po_case_id=?", (int(po_case_id),))

    def gate(self, po_case_id) -> str:
        """Ablehnungstext für Netzabrufe eines Personenfalls (leer = erlaubt)."""
        link = self.link_for_po(po_case_id)
        if not link:
            return ""
        gate = getattr(self.outer.state, "research_gate", None)
        return gate(link["case_id"]) if gate else ""

    # ---------------------------------------------------------------- Konten und Sitzungen
    def po_user(self, user: dict) -> dict:
        db, auth = self.platform.db, self.auth
        role = ROLE_MAP.get(str(user.get("global_role") or ""), "leser")
        display = str(user.get("display_name") or user.get("username") or "")[:120]
        row = self.ctx.db.one("SELECT po_user_id FROM personen_users WHERE user_id=?", (str(user["user_id"]),))
        uid = row["po_user_id"] if row and db.one("SELECT id FROM users WHERE id = ?", (row["po_user_id"],)) else None
        if uid is None:
            name = _po_username(user["username"])
            taken = {r["po_user_id"] for r in self.ctx.db.all("SELECT po_user_id FROM personen_users")}
            existing = db.one("SELECT id FROM users WHERE username = ?", (name,))
            if existing and existing["id"] not in taken:
                uid = existing["id"]  # gleiches Konto aus der übernommenen Einzelinstallation
            else:
                if existing:
                    name = (name[:33] + "-" + secrets.token_hex(3))[:40]
                password = secrets.token_urlsafe(32) + "Aa1!"  # nie benutzt: eingebettet gibt es keine eigene Anmeldung
                uid = auth.create_user(name, display, role, password, must_change=False)["id"]
            with self.ctx.db.transaction(immediate=True):
                self.ctx.db.execute("DELETE FROM personen_users WHERE user_id=?", (str(user["user_id"]),))
                self.ctx.db.execute("INSERT INTO personen_users(user_id, po_user_id) VALUES (?, ?)", (str(user["user_id"]), uid))
        db.update("users", uid, {"role": role, "display_name": display, "active": 1, "must_change_password": 0,
                                 "failed_logins": 0, "locked_until": ""})
        return auth.get_user(uid)

    def token(self, user: dict, request: Request) -> str:
        key = str(user.get("session_id") or "") + "|" + str(user["user_id"])
        token = self._tokens.get(key)
        if token and self.auth.session(token):
            return token
        po = self.po_user(user)
        token = self.auth._new_session(po, request.client.host if request.client else "",
                                       request.headers.get("user-agent", ""), mfa_passed=True)
        self._tokens[key] = token
        while len(self._tokens) > 500:
            self._tokens.pop(next(iter(self._tokens)))
        return token

    # ---------------------------------------------------------------- Rechte aus der Fallakte (bei jedem Abruf)
    def _po_uid(self, user: dict) -> int | None:
        row = self.ctx.db.one("SELECT po_user_id FROM personen_users WHERE user_id=?", (str(user["user_id"]),))
        return int(row["po_user_id"]) if row else None

    def member_role(self, user: dict, case_id: str, caps=None) -> str | None:
        """Rolle im Personenfall aus den *aktuellen* Rechten am Auftrag (None = kein Zugriff)."""
        caps = set(self.ctx.team_governance_359.effective_capabilities(user, case_id) if caps is None else caps)
        if "case.read" not in caps:
            return None
        if "research.run" in caps:
            return "bearbeiter"
        if user.get("global_role") == "reviewer" or "source.review" in caps:
            return "pruefer"
        return "leser"

    def sync(self, user: dict, link: dict) -> str | None:
        """PersonOSINT-Mitgliedschaft an die aktuellen Rechte am Auftrag angleichen.

        Eigentümer- und Prüfpersonenrechte von PersonOSINT gälten sonst dauerhaft, unabhängig vom Auftrag. Deshalb
        haben verknüpfte Fälle keinen Eigentümer; die Prüfperson bleibt nur, solange sie mehr als lesen darf."""
        db = self.platform.db
        pid = int(link["po_case_id"])
        case = db.one("SELECT owner_id, reviewer_id FROM cases WHERE id = ?", (pid,))
        if not case:
            return None
        if case["owner_id"]:
            owner = case["owner_id"]
            db.execute("UPDATE cases SET owner_id = NULL WHERE id = ?", (pid,))
            if not db.one("SELECT 1 AS x FROM case_members WHERE case_id = ? AND user_id = ?", (pid, owner)):
                db.insert("case_members", {"case_id": pid, "user_id": owner, "role": "bearbeiter", "added_at": _now()},
                          returning=False)
        role = self.member_role(user, link["case_id"])
        uid = self._po_uid(user)
        if uid is None:
            return role
        if case["reviewer_id"] == uid and role in (None, "leser"):
            db.execute("UPDATE cases SET reviewer_id = NULL WHERE id = ?", (pid,))
        current = db.one("SELECT role FROM case_members WHERE case_id = ? AND user_id = ?", (pid, uid))
        if role is None:
            if current:
                db.execute("DELETE FROM case_members WHERE case_id = ? AND user_id = ?", (pid, uid))
            return None
        if not current or current["role"] != role:
            db.execute("DELETE FROM case_members WHERE case_id = ? AND user_id = ?", (pid, uid))
            db.insert("case_members", {"case_id": pid, "user_id": uid, "role": role, "added_at": _now()}, returning=False)
        return role

    def sync_all(self, user: dict) -> None:
        """Vor Übersichten (Fallliste, Benachrichtigungen): jeden verknüpften Fall der Person angleichen."""
        uid = self._po_uid(user)
        if uid is None:
            return
        db = self.platform.db
        ids = {r["case_id"] for r in db.all("SELECT case_id FROM case_members WHERE user_id = ?", (uid,))}
        ids |= {r["id"] for r in db.all("SELECT id FROM cases WHERE owner_id = ? OR reviewer_id = ?", (uid, uid))}
        for pid in sorted(ids):
            link = self.link_for_po(pid)
            if link:
                self.sync(user, link)

    def open_case(self, user: dict, case_id: str) -> int:
        """Personenfall des Auftrags (beim ersten Mal anlegen) und Zugang der Person sicherstellen."""
        from personosint.service import current_user

        po_user = self.po_user(user)
        link = self.link_for_case(case_id)
        if link and self.platform.db.one("SELECT id FROM cases WHERE id = ?", (link["po_case_id"],)):
            if self.sync(user, link) is None:
                raise HTTPException(403, BLOCKED["access"])
            return int(link["po_case_id"])
        if self.member_role(user, case_id) != "bearbeiter":
            raise HTTPException(403, "Die Personenrecherche zu diesem Auftrag hat noch niemand begonnen. "
                                     "Beginnen kann sie, wer am Auftrag recherchieren darf.")
        from eagleeye.application.buero import service as buero

        mandate = self.ctx.db.one("SELECT aktenzeichen, legal_basis_key, client_id FROM buero_mandates WHERE case_id=?", (case_id,)) or {}
        case = self.ctx.db.one("SELECT title, purpose, legal_basis FROM cases WHERE case_id=?", (case_id,)) or {}
        client = self.ctx.db.one("SELECT name FROM buero_clients WHERE client_id=?", (mandate.get("client_id", ""),)) \
            if mandate.get("client_id") else None
        title = " – ".join(x for x in (mandate.get("aktenzeichen", ""), str(case.get("title") or "")) if x) or str(case_id)
        purpose = str(case.get("purpose") or "").strip()
        if len(purpose) < 10:
            purpose = f"Recherche im Auftrag {title} (Zweck laut Auftragsakte)."
        label = buero.LEGAL_BASES.get(mandate.get("legal_basis_key", ""), "")
        noted = str(case.get("legal_basis") or "").strip()
        legal = (noted if label and label in noted else " · ".join(x for x in (label, noted) if x)) or "laut Auftragsakte"
        token = current_user.set(po_user)
        try:
            created = self.platform.create_case({"title": title[:200], "case_type": "personensuche", "purpose": purpose,
                                                 "legal_basis": legal, "client": (client or {}).get("name", "")})
        finally:
            current_user.reset(token)
        with self.ctx.db.transaction(immediate=True):
            self.ctx.db.execute("DELETE FROM personen_links WHERE case_id=?", (str(case_id),))
            self.ctx.db.execute("INSERT INTO personen_links(case_id, po_case_id, created_by, created_at) VALUES (?, ?, ?, ?)",
                                (str(case_id), created["id"], str(user["username"]), _now()))
            self.ctx.audit.log("personen_case_linked", "personen_link", str(case_id), str(case_id),
                               {"po_reference": created["reference"], "by": user["username"]})
        self.sync(user, self.link_for_case(case_id))  # Anlegende/r wird Mitglied statt dauerhafter Eigentümer
        return int(created["id"])

    def delete_for_case(self, case_id: str) -> None:
        """Löschhaken: Der verknüpfte Personenfall geht mit dem Auftrag (Fotos, Belege, Treffer; Protokoll geschwärzt)."""
        link = self.link_for_case(case_id)
        if not link:
            return
        db = self.platform.db
        if db.one("SELECT id FROM cases WHERE id = ?", (link["po_case_id"],)):
            self.platform.delete_case(int(link["po_case_id"]))
        if db.dialect == "sqlite":
            with db._lock:
                db._conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    # ---------------------------------------------------------------- Prüfung je Abruf
    def check(self, user: dict, method: str, sub: str) -> tuple[int, str] | None:
        writing = method not in {"GET", "HEAD", "OPTIONS"}
        if sub.startswith("/api/auth/") and sub != "/api/auth/state":
            return 403, BLOCKED["auth"]
        if writing and sub.startswith("/api/admin/users"):
            return 403, BLOCKED["users"]
        if writing and sub.startswith("/api/admin/backups"):
            return 403, BLOCKED["backup"]
        if writing and sub in {"/api/cases", "/api/demo"}:
            return 403, BLOCKED["new"]
        if not writing and sub in {"/api/cases", "/api/notifications"}:
            self.sync_all(user)  # Übersichten zeigen nur, worauf die Person heute noch Zugriff hat
            return None
        match = re.match(r"^/api/(?:admin/)?cases/(\d+)(/[^?]*)?$", sub)
        if not match:
            return None
        po_case, rest = int(match.group(1)), match.group(2) or ""
        if writing and method == "DELETE" and rest == "":
            return 403, BLOCKED["delete"]
        if writing and rest == "/members":
            return 403, BLOCKED["members"]
        link = self.link_for_po(po_case)
        if not link:
            return None  # übernommener Fall ohne Auftrag: PersonOSINT-Regeln
        # Rechte lesen, nicht protokollieren: Die Oberfläche fragt viele Daten parallel ab. Protokolliert wird der Zugang
        # beim Öffnen über die Fallakte (/workbench/personen); hier gelten die heutigen Rechte am Auftrag.
        if self.sync(user, link) is None:
            return 403, BLOCKED["access"]
        if writing and NETWORK_ACTIONS.match(rest):
            refusal = self.gate(po_case)
            if refusal:
                return 423, refusal
        return None

    def index(self) -> str:
        from personosint.api import STATIC

        html = (Path(STATIC) / "index.html").read_text(encoding="utf-8")
        html = html.replace('href="/static/', f'href="{PREFIX}/static/').replace('src="/static/', f'src="{PREFIX}/static/')
        html = html.replace("<title>EagleEye PersonOSINT</title>", "<title>Personenrecherche – EagleEye</title>")
        html = html.replace("<span><b>EagleEye</b> PersonOSINT</span>", "<span><b>EagleEye</b> Personenrecherche</span>")
        return html.replace("<head>", f'<head>\n  <meta name="ee-base" content="{PREFIX}">\n  <meta name="ee-embedded" content="1">', 1)


class Gateway:
    """ASGI-Vorschaltung unter ``/personen``: Anmeldung aus der Fallakte, Sperren, Sitzung, dann PersonOSINT."""

    def __init__(self, personen: Personen):
        self.personen = personen

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return
        request = Request(scope, receive)
        root = scope.get("root_path", "")
        path = scope.get("path", "")
        sub = path[len(root):] if root and path.startswith(root) else path
        outer = self.personen.outer
        user = await run_in_threadpool(_maybe_user, outer, request)
        if not user:
            if sub == "/api/auth/state":
                response: Response = JSONResponse({"authenticated": False, "state": "login", "embedded": True})
            elif sub.startswith("/api/"):
                response = JSONResponse({"detail": "Bitte in der Fallakte anmelden."}, status_code=401)
            else:
                response = RedirectResponse("/security/login", status_code=303)
            return await response(scope, receive, send)
        if sub == "":
            return await RedirectResponse(PREFIX + "/", status_code=307)(scope, receive, send)
        try:
            app = await run_in_threadpool(self.personen.app)
            token = await run_in_threadpool(self.personen.token, user, request)  # legt das Konto an, bevor angeglichen wird
            refusal = await run_in_threadpool(self.personen.check, user, request.method, sub)
        except HTTPException as exc:
            return await JSONResponse({"detail": exc.detail}, status_code=exc.status_code)(scope, receive, send)
        if refusal:
            return await JSONResponse({"detail": refusal[1]}, status_code=refusal[0])(scope, receive, send)
        if sub in {"/", "/index.html"}:
            html = await run_in_threadpool(self.personen.index)
            return await HTMLResponse(html, headers={"Cache-Control": "no-store"})(scope, receive, send)
        headers = [(k, v) for k, v in scope["headers"] if k.lower() != b"cookie"]
        headers.append((b"cookie", ("ee_session=" + token).encode("latin-1")))
        inner = dict(scope, headers=headers)

        async def strip_cookies(message):
            if message["type"] == "http.response.start":
                message = dict(message, headers=[(k, v) for k, v in message.get("headers", []) if k.lower() != b"set-cookie"])
            await send(message)

        await app(inner, receive, strip_cookies)


#: Sicherheitsrichtlinie der PersonOSINT-Oberfläche (Karte von OpenStreetMap, Bilder als data:/blob:)
PO_CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
          "img-src 'self' data: blob: https://tile.openstreetmap.org; connect-src 'self'; "
          "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")


def _link_page_body(case_id: str, message: str) -> str:
    return (f'<p>{escape(message)}</p><p><a class="button" href="{escape(_akte_link(case_id), quote=True)}">'
            'Zur Auftragsakte</a></p>')


def _akte_link(case_id: str) -> str:
    return "/buero/auftrag?" + urlencode({"case_id": case_id})


def _candidates(personen: Personen, ctx, case_id: str, po_case_id: int) -> tuple[list[dict], list[dict]]:
    """(bestätigte Treffer, davon neu übernehmbar: öffentliche HTTPS-Adresse, noch nicht unter den Suchhinweisen)."""
    from .research483 import listed

    confirmed = personen.platform.list_findings(po_case_id, status="bestätigt")
    known = {str(e.get("url") or "") for e in listed(ctx, case_id)}
    fresh, seen = [], set()
    for item in confirmed:
        url = str(item.get("url") or "").strip()
        if url.startswith("https://") and url not in known and url not in seen:
            fresh.append(item)
            seen.add(url)
    return confirmed, fresh


def attach_personen(app, build: str, *, scheduler: bool | None = None, disabled: str = "") -> Personen:
    ctx = app.state.context
    for sql in TABLES:
        ctx.db.execute(sql)
    if scheduler is None:
        scheduler = os.environ.get("EAGLEEYE_PERSONEN_SCHEDULER", "1") != "0"
    personen = Personen(app, Path(ctx.base_dir) / "data" / "personen", scheduler=scheduler, disabled=disabled)
    app.state.personen = personen
    ctx.__dict__.setdefault("case_deletion_hooks", []).append(personen.delete_for_case)

    @app.middleware("http")
    async def personen_headers(request: Request, call_next):
        response = await call_next(request)
        path = request.url.path
        if path == PREFIX or path.startswith(PREFIX + "/"):
            response.headers["Content-Security-Policy"] = PO_CSP
            response.headers["Referrer-Policy"] = "no-referrer"
        return response

    def render(title: str, case_id: str, body: str, status: int = 200) -> HTMLResponse:
        return HTMLResponse(page(title, case_id, body, build), status_code=status,
                            headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})

    @app.get("/workbench/personen", response_class=HTMLResponse)
    def personen_open(request: Request, case_id: str = ""):
        user, _case = case_access(app, request, case_id)
        if not personen.available:
            return render("Personenrecherche", case_id, _link_page_body(case_id, personen.unavailable_reason), 503)
        link = personen.link_for_case(case_id)
        if link:
            try:
                po_id = personen.open_case(user, case_id)
            except HTTPException as exc:
                return render("Personenrecherche", case_id, _link_page_body(case_id, str(exc.detail)), exc.status_code)
            return RedirectResponse(f"{PREFIX}/#/case/{po_id}/overview", status_code=303)
        gate = getattr(app.state, "research_gate", None)
        refusal = gate(case_id) if gate else ""
        may_start = personen.member_role(user, case_id) == "bearbeiter"
        row = ctx.db.one("SELECT title, purpose, legal_basis FROM cases WHERE case_id=?", (case_id,)) or {}
        body = ('<p>Die Personenrecherche sucht in über 40 Quellen nach Personen und Firmen: Konten auf mehreren hundert '
                'Plattformen, Presse, Handelsregister, Insolvenzen, Sanktionslisten, Karten und Netzwerkgraph. '
                'Sie gehört zu diesem Auftrag: Zweck und Rechtsgrundlage werden übernommen, Zugriff hat das Team des Auftrags.</p>'
                '<table><tr><th>Zweck</th><td>' + escape(str(row.get("purpose") or "–")) + '</td></tr>'
                '<tr><th>Rechtsgrundlage</th><td>' + escape(str(row.get("legal_basis") or "laut Auftragsakte")) + '</td></tr></table>')
        if refusal:
            body += f'<p class="warn">{escape(refusal)}</p>'
        elif not may_start:
            body += '<p class="warn">Beginnen kann die Personenrecherche, wer am Auftrag recherchieren darf.</p>'
        else:
            token = escape(request.cookies.get(CSRF_COOKIE, ""), quote=True)
            body += ('<form method="post" action="/workbench/personen">'
                     f'<input type="hidden" name="case_id" value="{escape(case_id, quote=True)}">'
                     f'<input type="hidden" name="csrf" value="{token}">'
                     '<button type="submit">Personenrecherche beginnen</button></form>')
        return render("Personenrecherche", case_id, body)

    @app.post("/workbench/personen")
    async def personen_start(request: Request):
        form = await _form(request)
        case_id = str(form.get("case_id") or "")
        user, _case = case_access(app, request, case_id, capability="research.run")
        verify_post(app, request, user, form.get("csrf", ""))
        gate = getattr(app.state, "research_gate", None)
        refusal = gate(case_id) if gate else ""
        if refusal and not personen.link_for_case(case_id):
            raise HTTPException(423, refusal)
        po_id = await run_in_threadpool(personen.open_case, user, case_id)
        return RedirectResponse(f"{PREFIX}/#/case/{po_id}/overview", status_code=303)

    @app.get("/workbench/personen/akte")
    def personen_akte(request: Request, po_case: int = 0):
        link = personen.link_for_po(po_case) if po_case else None
        if not link:
            return RedirectResponse("/", status_code=303)
        case_access(app, request, link["case_id"])
        return RedirectResponse(_akte_link(link["case_id"]), status_code=303)

    def _resolve(case_id: str, po_case: int) -> dict:
        link = personen.link_for_po(po_case) if po_case else personen.link_for_case(case_id)
        if not link:
            raise HTTPException(404, "Zu diesem Auftrag gibt es noch keine Personenrecherche.")
        return link

    @app.get("/workbench/personen/uebernehmen", response_class=HTMLResponse)
    def personen_transfer_page(request: Request, case_id: str = "", po_case: int = 0):
        link = _resolve(case_id, po_case)
        case_id = link["case_id"]
        user, _case = case_access(app, request, case_id)
        confirmed, fresh = _candidates(personen, ctx, case_id, link["po_case_id"])
        allowed = "research.run" in ctx.team_governance_359.effective_capabilities(user, case_id)
        body = ('<p>Übernommen werden <strong>bestätigte</strong> Treffer der Personenrecherche mit öffentlicher HTTPS-Adresse – '
                'als <strong>ungeprüfte Suchhinweise</strong>. In der Akte prüft ihr sie wie jeden anderen Hinweis; '
                'Identitäten, Belege und Prüfentscheidungen werden nicht übernommen.</p>'
                f'<p>Bestätigte Treffer: {len(confirmed)} · neu übernehmbar: {len(fresh)}'
                + (" (je Durchgang höchstens 50)" if len(fresh) > 50 else "") + '</p>')
        if fresh:
            body += '<table><tr><th>Treffer</th><th>Quelle</th></tr>' + "".join(
                f'<tr><td>{escape(str(f.get("title") or f.get("url"))[:160])}<br><small>{escape(str(f["url"])[:200])}</small></td>'
                f'<td>{escape(str(f.get("source") or ""))}</td></tr>' for f in fresh[:50]) + '</table>'
        if fresh and allowed:
            token = escape(request.cookies.get(CSRF_COOKIE, ""), quote=True)
            body += ('<form method="post" action="/workbench/personen/uebernehmen">'
                     f'<input type="hidden" name="case_id" value="{escape(case_id, quote=True)}">'
                     f'<input type="hidden" name="csrf" value="{token}">'
                     '<label><input type="checkbox" name="confirm" value="yes" required> '
                     'Nur als ungeprüfte Suchhinweise in diesen Auftrag übernehmen.</label>'
                     '<button type="submit">Übernehmen</button></form>')
        elif fresh:
            body += '<p>Für die Übernahme fehlt die Berechtigung zur Recherche.</p>'
        elif not confirmed:
            body += '<p>Noch keine bestätigten Treffer. In der Personenrecherche Treffer prüfen und bestätigen.</p>'
        else:
            body += '<p>Alle bestätigten Treffer sind bereits in der Akte.</p>'
        body += (f'<p><a href="{PREFIX}/#/case/{int(link["po_case_id"])}/findings">Zurück zur Personenrecherche</a> · '
                 f'<a href="/workbench/leads483?{escape(urlencode({"case_id": case_id}))}">Suchhinweise der Akte</a></p>')
        return render("Personenrecherche – in die Akte übernehmen", case_id, body)

    @app.post("/workbench/personen/uebernehmen")
    async def personen_transfer(request: Request):
        from eagleeye.application.personosint493 import PersonOSINTImportError, parse_personosint_export

        from .research483 import MAX_LEADS, listed, propose, validate_public_lead_url

        form = await _form(request)
        case_id = str(form.get("case_id") or "")
        user, _case = case_access(app, request, case_id, capability="research.run")
        verify_post(app, request, user, form.get("csrf", ""))
        if form.get("confirm") != "yes":
            raise HTTPException(422, "Ausdrückliche Übernahmebestätigung erforderlich.")
        link = _resolve(case_id, 0)
        _confirmed, fresh = await run_in_threadpool(_candidates, personen, ctx, case_id, link["po_case_id"])
        usable = []
        for item in fresh:
            try:
                validate_public_lead_url(item["url"])
            except HTTPException:
                continue
            usable.append(item)
        if not usable:
            return RedirectResponse("/workbench/personen/uebernehmen?" + urlencode({"case_id": case_id}), status_code=303)
        room = MAX_LEADS - len(listed(ctx, case_id))
        if room <= 0:
            raise HTTPException(409, "Der Auftrag hat bereits 250 Suchhinweise. Bitte erst Hinweise abarbeiten.")
        batch = usable[:min(50, room)]
        reference = personen.platform.db.one("SELECT reference FROM cases WHERE id = ?", (link["po_case_id"],)) or {}
        document = {"case": {"reference": reference.get("reference") or str(link["po_case_id"])},
                    "findings": [{"status": f.get("status"), "url": f["url"], "title": f.get("title"), "source": f.get("source")}
                                 for f in batch]}
        try:
            preview = parse_personosint_export(json.dumps(document, ensure_ascii=False).encode("utf-8"))
        except PersonOSINTImportError as exc:
            raise HTTPException(422, str(exc)) from exc
        with ctx.audit.actor_scope(user["username"]), ctx.db.transaction(immediate=True):
            for lead in preview.leads:
                propose(ctx, user, case_id, lead.url, lead.title, lead.note)
            ctx.audit.log("personen_findings_to_leads", "research_leads_483", case_id, case_id,
                          {"po_reference": document["case"]["reference"], "imported": len(preview.leads),
                           "remaining": len(usable) - len(batch), "evidence_created": False, "identity_confirmed": False})
        return RedirectResponse("/workbench/leads483?" + urlencode({"case_id": case_id}), status_code=303)

    app.mount(PREFIX, Gateway(personen), name="personen")
    return personen
