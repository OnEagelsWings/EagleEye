"""Fachlogik: Fälle, Personen, Suche, Prüfung, Verbindungen, Vermisstenmodul."""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextvars import ContextVar
from datetime import date, datetime
from pathlib import Path
from typing import Any

from . import graph as g
from .auth import SUPERVISORS
from .crypto import Vault
from .db import ConflictError, Database, now_iso
from .matching import confidence_label, fold, normalize, score_candidate
from . import opsec as ops
from .opsec import DIRECT, EXPOSURE, LEVELS, SOURCE_EXPOSURE, EgressProfile, OpsecBlocked
from . import analysis
from .connectors import ONLINE_SOURCES
from .connectors2 import MORE_SOURCES
from .connectors3 import DEEP_SOURCES
from .pivot import MANUAL_ONLY
from .facts import GRAPH_TYPES, PREDICATES, norm_key, predicate_label
from .refdata import DATASETS, RefData
from .sources import SOURCES, Http, RecordingHttp, Source, SourceError, geocode, research_links


class NotFound(Exception):
    pass


class Invalid(Exception):
    pass


class Forbidden(Exception):
    pass


#: angemeldete Person der aktuellen Anfrage (von der API gesetzt; None = System/CLI)
current_user: ContextVar[dict[str, Any] | None] = ContextVar("current_user", default=None)

CASE_STATUSES = ["offen", "in Bearbeitung", "zur Prüfung", "freigegeben", "abgeschlossen", "archiviert"]

#: Auftragsprüfung – Warnsignale für Missbrauch (Stalking, häusliche Gewalt, Umgehung von Schutzmaßnahmen).
#: ``risk`` = Antwort, die ein Warnsignal ist.
MANDATE_QUESTIONS = [
    {"key": "beziehung", "risk": True, "text": "Besteht oder bestand zwischen Auftraggeber/in und Zielperson eine Partnerschaft, Ehe oder enge persönliche Beziehung?"},
    {"key": "schutz", "risk": True, "text": "Gibt es Hinweise, dass die Zielperson Schutz sucht (Frauenhaus, Kontakt-/Näherungsverbot, Gewaltschutzverfahren, Auskunftssperre, Zeugenschutz)?"},
    {"key": "aufenthalt", "risk": True, "text": "Soll vor allem der Aufenthaltsort oder die Wohnanschrift einer Privatperson ermittelt werden, ohne dass ein Rechtsanspruch (Titel, Verfahren, Behördenauftrag) belegt ist?"},
    {"key": "freiwillig", "risk": True, "text": "Nur Vermisstenfälle: Gibt es Hinweise, dass eine volljährige Person freiwillig und bewusst den Kontakt abgebrochen hat?"},
    {"key": "identitaet", "risk": False, "text": "Sind Identität und berechtigtes Interesse der auftraggebenden Person geprüft (Ausweis, Vollmacht, Unterlagen)?"},
]
MEMBER_ROLES = {"bearbeiter": "Bearbeitung", "pruefer": "Prüfung", "leser": "nur lesen"}
GENESIS = "0" * 64


def _audit_hash(prev: str, ts: str, case_id: Any, user_id: Any, username: str, action: str, detail_hash: str) -> str:
    payload = json.dumps([prev, ts, case_id, user_id, username, action, detail_hash], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def seal_audit_chain(db: Database) -> None:
    """Migration 2: vorhandene Protokolleinträge (Version 1.0) nachträglich in die Hash-Kette aufnehmen."""
    prev = GENESIS
    for row in db.all("SELECT * FROM audit ORDER BY id"):
        dh = hashlib.sha256(row["detail"].encode()).hexdigest()
        h = _audit_hash(prev, row["ts"], row["case_id"], row["user_id"], row["username"], row["action"], dh)
        db.update("audit", row["id"], {"detail_hash": dh, "prev_hash": prev, "hash": h})
        prev = h


CASE_TYPES = {
    "investigativ": "Investigativrecherche",
    "personensuche": "Personensuche",
    "vermisst": "Vermisstenfall",
    "verbindungen": "Verbindungsanalyse",
}
ENTITY_TYPES = {
    "person": "Person", "organisation": "Organisation", "ort": "Ort", "konto": "Online-Konto",
    "telefon": "Telefon", "email": "E-Mail", "fahrzeug": "Fahrzeug", "ereignis": "Ereignis",
    "dokument": "Dokument", "domain": "Domain", "sonstiges": "Sonstiges",
}
RELIABILITY = {"A": "vollkommen zuverlässig", "B": "in der Regel zuverlässig", "C": "ziemlich zuverlässig",
               "D": "in der Regel nicht zuverlässig", "E": "unzuverlässig", "F": "nicht beurteilbar"}
RELIABILITY_CONFIDENCE = {"A": 90, "B": 80, "C": 65, "D": 45, "E": 30, "F": 50}
IDENTIFIER_KINDS = {
    "name": "Name", "alias": "Alias/Spitzname", "email": "E-Mail", "phone": "Telefon",
    "username": "Benutzername", "url": "Webseite/Profil-URL", "location": "Ort/Adresse",
    "employer": "Arbeitgeber/Firma/Schule", "domain": "Domain", "other": "Sonstiges",
}
RELATIONS = [
    "verwandt mit", "Partner/in von", "befreundet mit", "Kollege/Kollegin von", "Kontakt mit",
    "arbeitet bei", "Mitglied von", "wohnt in", "hält sich auf in", "zuletzt gesehen in",
    "besitzt Konto", "nutzt Telefon", "nutzt E-Mail", "besitzt Fahrzeug", "beteiligt an",
    "erwähnt in", "identisch mit (vermutet)", "sonstige Verbindung",
]
EVENT_KINDS = ["Letzte Sichtung", "Sichtung (Hinweis)", "Letzter Kontakt", "Online-Aktivität", "Bewegung/Reise",
               "Kontobewegung (Polizei)", "Wohnortwechsel", "Ereignis", "Auffindung"]
RISK_FACTORS = {
    "kind": ("Minderjährig (unter 14 Jahre)", 3),
    "jugendlich": ("Jugendlich (14–17 Jahre)", 2),
    "senior": ("Hohes Alter (über 75 Jahre)", 2),
    "medizinisch": ("Auf Medikamente/medizinische Versorgung angewiesen", 3),
    "orientierung": ("Demenz / Orientierungsstörung", 3),
    "suizid": ("Hinweise auf Suizidgefahr / psychische Krise", 4),
    "gewalt": ("Verdacht auf Straftat oder Gewalt", 4),
    "untypisch": ("Verschwinden völlig untypisch", 2),
    "ohne_mittel": ("Ohne Geld, Handy oder Medikamente unterwegs", 1),
    "wetter": ("Extreme Witterung / gefährliches Gelände", 2),
    "behinderung": ("Behinderung / besondere Hilfsbedürftigkeit", 2),
    "sucht": ("Suchterkrankung", 1),
}
PERSON_FIELDS = [
    ("geburtsdatum", "Geburtsdatum"), ("geschlecht", "Geschlecht"), ("nationalitaet", "Staatsangehörigkeit"),
    ("wohnort", "Wohnort"), ("beruf", "Beruf / Tätigkeit"), ("groesse", "Größe"), ("statur", "Statur"),
    ("haare", "Haare"), ("augen", "Augen"), ("merkmale", "Besondere Merkmale"), ("sprachen", "Sprachen"),
    ("notizen", "Notizen"),
]
MISSING_FIELDS = [
    ("vermisst_status", "Status"), ("vermisst_seit", "Vermisst seit"), ("zuletzt_gesehen_zeit", "Zuletzt gesehen (Zeit)"),
    ("zuletzt_gesehen_ort", "Zuletzt gesehen (Ort)"), ("kleidung", "Kleidung"), ("mitgefuehrt", "Mitgeführte Gegenstände"),
    ("fahrzeug", "Fahrzeug / Verkehrsmittel"), ("umstaende", "Umstände des Verschwindens"),
    ("gesundheit", "Gesundheit / Medikamente"), ("anlaufpunkte", "Mögliche Anlaufpunkte"),
    ("polizei_dienststelle", "Zuständige Polizei"), ("aktenzeichen", "Aktenzeichen"), ("kontakt_hinweise", "Kontakt für Hinweise"),
]


def safe_url(url: Any) -> str:
    """Nur http(s)-Adressen übernehmen – verhindert javascript:/data:-Links aus fremden Quellen (z. B. föderierte Instanzen)."""
    url = str(url or "").strip()
    return url[:2000] if re.match(r"(?i)^https?://[^\s<>\"']+$", url) else ""


def strip_image_metadata(content: bytes) -> tuple[bytes, list[str]]:
    """Entfernt EXIF/GPS/XMP/Kommentare durch Neucodierung – schützt Quellen (Aufnahmeort, Gerät, Zeit)."""
    from io import BytesIO

    from PIL import Image, ImageOps

    try:
        img = Image.open(BytesIO(content))
        img.load()
    except Exception as exc:  # noqa: BLE001
        raise Invalid("Datei ist kein gültiges Bild.") from exc
    removed = []
    exif = img.getexif()
    if exif:
        removed.append("EXIF")
        if exif.get_ifd(0x8825):
            removed.append("GPS-Position")
        if exif.get(0x010F) or exif.get(0x0110):
            removed.append("Kameramodell")
        if exif.get(0x0132) or exif.get_ifd(0x8769).get(0x9003):
            removed.append("Aufnahmezeit")
    for key in ("xmp", "XML:com.adobe.xmp", "comment", "icc_profile", "photoshop"):
        if key in img.info:
            removed.append({"comment": "Kommentar", "icc_profile": "Farbprofil", "photoshop": "Photoshop-Daten"}.get(key, "XMP"))
    fmt = (img.format or "PNG").upper()
    img = ImageOps.exif_transpose(img)  # Ausrichtung übernehmen, bevor EXIF wegfällt
    if img.mode not in {"RGB", "RGBA", "L", "LA"}:
        img = img.convert("RGBA")
    clean = Image.new(img.mode, img.size)  # neues Bild ohne jegliche Metadaten
    clean.paste(img)
    buf = BytesIO()
    if fmt in {"JPEG", "MPO"}:
        clean.convert("RGB").save(buf, "JPEG", quality=92)
    elif fmt == "WEBP":
        clean.save(buf, "WEBP", quality=92)
    else:
        clean.save(buf, "PNG")
    return buf.getvalue(), sorted(set(removed))


def _age(birth: str) -> int | None:
    try:
        b = date.fromisoformat(birth[:10])
    except (TypeError, ValueError):
        return None
    t = date.today()
    return t.year - b.year - ((t.month, t.day) < (b.month, b.day))


class Platform:
    def __init__(self, db: Database, data_dir: Path, http: Http | None = None, auto_geocode: bool = True, vault: Vault | None = None,
                 refdata_db: Database | None = None):
        self.db = db
        self.data_dir = Path(data_dir)
        self.http = http or Http()
        #: Eingebettet in die EagleEye-Fallakte: Fall-ID -> Ablehnungstext (leer = Netzabruf erlaubt).
        #: Greift in ``case_http`` und damit für Suche, Folgesuchen, Tiefenrecherche, Überwachung und Beweissicherung.
        self.network_gate: Any = None
        self.auto_geocode = auto_geocode
        self.vault = vault or Vault(self.data_dir / "secret.key")
        (self.data_dir / "photos").mkdir(parents=True, exist_ok=True)
        self._audit_lock = threading.Lock()
        self._presence: dict[int, dict[int, tuple[str, float, str]]] = {}
        # Vault: öffentliche Massendaten (OpenSanctions, ICIJ, OffeneRegister) in eigener Datei – sie gehören nicht in die
        # verschlüsselte Datenbank im Arbeitsspeicher (Gigabytes, bei jedem Zwischenspeichern neu verschlüsselt)
        self.refdata = RefData(refdata_db or db, self.data_dir)
        #: erzeugt den HTTP-Client für ein Egress-Profil (in Tests austauschbar)
        self.http_factory = lambda profile, ua: Http(profile=profile, user_agent=ua)
        #: prüft vor jeder Abfrage, ob der Anonymisierungs-Ausgang erreichbar ist (fail closed)
        self.proxy_check = ops.check_proxy_reachable

    # ------------------------------------------------------------------ OPSEC: Egress-Profile & Einstellungen
    def _setting(self, key: str, default: str = "") -> str:
        row = self.db.one("SELECT value FROM settings WHERE key = ?", (key,))
        return row["value"] if row else default

    def _set_setting(self, key: str, value: str) -> None:
        with self.db.tx():
            self.db.run_in_tx("DELETE FROM settings WHERE key = ?", (key,))
            self.db.run_in_tx("INSERT INTO settings (key, value) VALUES (?, ?)", (key, value))

    def egress_profiles(self) -> list[EgressProfile]:
        raw = self._setting("egress_profiles")
        items = json.loads(self.vault.decrypt_text(raw)) if raw else []
        return [DIRECT] + [EgressProfile(**i) for i in items]

    def egress_profile(self, pid: str) -> EgressProfile:
        for prof in self.egress_profiles():
            if prof.id == pid:
                return prof
        raise NotFound("Netzausgang nicht gefunden.")

    def save_egress_profile(self, data: dict[str, Any]) -> EgressProfile:
        data = dict(data)
        if data.get("id"):
            old = self.egress_profile(data["id"])
            if old.kind == "direkt":
                raise Invalid("Der Direktzugang kann nicht geändert werden.")
            if "***" in (data.get("proxy_url") or ""):  # maskiertes Passwort unverändert übernehmen
                data["proxy_url"] = old.proxy_url
        try:
            prof = ops.validate_profile(data)
        except ValueError as exc:
            raise Invalid(str(exc)) from exc
        items = [p_ for p_ in self.egress_profiles() if p_.kind != "direkt" and p_.id != prof.id]
        items.append(prof)
        self._set_setting("egress_profiles", self.vault.encrypt_text(json.dumps([vars(i) for i in items])))
        self.log(None, "Netzausgang gespeichert", f"{prof.name} ({ops.EgressProfile.as_dict(prof)['proxy_url']})")
        return prof

    def delete_egress_profile(self, pid: str) -> None:
        if pid == "direkt":
            raise Invalid("Der Direktzugang kann nicht gelöscht werden.")
        prof = self.egress_profile(pid)
        used = self.db.scalar("SELECT COUNT(*) AS n FROM cases WHERE egress_profile = ?", (pid,))
        if used:
            raise Invalid(f"Wird noch von {used} Fall/Fällen verwendet.")
        items = [p_ for p_ in self.egress_profiles() if p_.kind != "direkt" and p_.id != pid]
        self._set_setting("egress_profiles", self.vault.encrypt_text(json.dumps([vars(i) for i in items])))
        if self._setting("default_egress") == pid:
            self._set_setting("default_egress", "direkt")
        self.log(None, "Netzausgang gelöscht", prof.name)

    def opsec_settings(self) -> dict[str, Any]:
        return {"default_egress": self._setting("default_egress", "direkt"), "default_level": int(self._setting("default_opsec_level", "1"))}

    def save_opsec_settings(self, data: dict[str, Any]) -> dict[str, Any]:
        if "default_egress" in data:
            self.egress_profile(data["default_egress"])
            self._set_setting("default_egress", data["default_egress"])
        if "default_level" in data:
            if int(data["default_level"]) not in LEVELS:
                raise Invalid("Unbekannte OPSEC-Stufe.")
            self._set_setting("default_opsec_level", str(int(data["default_level"])))
        self.log(None, "OPSEC-Voreinstellungen geändert", json.dumps(data, ensure_ascii=False))
        return self.opsec_settings()

    # ------------------------------------------------------------------ Quellen-Baukasten
    def all_sources(self) -> list[Source]:
        local = []
        for name, meta in DATASETS.items():
            local.append(Source(f"lokal_{name}", meta["label"] + " · lokal", meta["description"], meta["kinds"], (), "Risiko", 1.1,
                                "Lokale Referenzdaten", (lambda src, kind, value, http, n=name: self.refdata.findings(n, kind, value)),
                                license=meta["license"], reliability=meta["reliability"], local=True, rate_per_min=0,
                                test_query=("name", "Vladimir Putin")))
        from .pivot import apply_manifest

        from .deepsearch import websearch_source

        web = websearch_source(self.websearch_config())
        return apply_manifest(list(SOURCES) + list(ONLINE_SOURCES) + list(MORE_SOURCES) + list(DEEP_SOURCES) + local + ([web] if web else []))

    # ------------------------------------------------------------------ Tarnung: neue Tor-Identität je Suche
    def tor_control_config(self, reveal: bool = False) -> dict[str, Any]:
        raw = self._setting("tor_control", "")
        cfg = json.loads(self.vault.decrypt_text(raw)) if raw else {"host": "", "port": 9051, "password": ""}
        if not reveal:
            cfg = {**cfg, "password": "***" if cfg.get("password") else ""}
        return cfg

    def save_tor_control(self, data: dict[str, Any]) -> dict[str, Any]:
        old = self.tor_control_config(reveal=True)
        host = str(data.get("host") or "").strip()
        if host and host not in {"127.0.0.1", "localhost", "::1"} and not re.fullmatch(r"[a-z0-9.\-]{1,63}", host):
            raise Invalid("Steuerport-Adresse ungültig (z. B. 127.0.0.1 oder der Name des Tor-Containers).")
        port = int(data.get("port") or 9051)
        if not 1 <= port <= 65535:
            raise Invalid("Ungültiger Port.")
        password = str(data.get("password") or "")
        if password == "***":
            password = old.get("password", "")
        cfg = {"host": host, "port": port, "password": password}
        self._set_setting("tor_control", self.vault.encrypt_text(json.dumps(cfg)) if host else "")
        self.log(None, "Tor-Steuerport eingerichtet" if host else "Tor-Steuerport entfernt", f"{host}:{port}" if host else "–")
        return self.tor_control_config()

    def renew_identity(self) -> bool:
        """Fordert bei Tor einen neuen Ausgang an (SIGNAL NEWNYM). True, wenn Tor zugestimmt hat."""
        cfg = self.tor_control_config(reveal=True)
        if not cfg.get("host"):
            return False
        import socket as _socket

        try:
            with _socket.create_connection((cfg["host"], int(cfg["port"])), timeout=5) as conn:
                pw = cfg.get("password", "").replace("\\", "\\\\").replace('"', '\\"')
                conn.sendall(f'AUTHENTICATE "{pw}"\r\nSIGNAL NEWNYM\r\nQUIT\r\n'.encode())
                answer = conn.recv(1024).decode("ascii", "replace")
        except OSError:
            return False
        ok = answer.count("250") >= 2
        if ok:
            time.sleep(1.0)  # Tor braucht einen Moment für neue Leitungen
        return ok

    # ------------------------------------------------------------------ Tiefenrecherche: eigene Websuche (SearXNG)
    def websearch_config(self) -> dict[str, Any]:
        raw = self._setting("websearch", "")
        return json.loads(raw) if raw else {"url": "", "anonymized": False}

    def save_websearch_config(self, data: dict[str, Any]) -> dict[str, Any]:
        from .deepsearch import validate_websearch_url

        cfg = {"url": validate_websearch_url(str(data.get("url") or "")), "anonymized": bool(data.get("anonymized"))}
        self._set_setting("websearch", json.dumps(cfg))
        self.log(None, "Websuche eingerichtet" if cfg["url"] else "Websuche entfernt", cfg["url"] or "–")
        return cfg

    def source_map(self) -> dict[str, Source]:
        return {s.key: s for s in self.all_sources()}

    def api_keys(self) -> dict[str, str]:
        raw = self._setting("api_keys")
        return json.loads(self.vault.decrypt_text(raw)) if raw else {}

    def set_api_key(self, source_key: str, key: str | None) -> None:
        src = self.source_map().get(source_key)
        if not src or not src.requires_key:
            raise Invalid("Diese Quelle benötigt keinen Schlüssel.")
        keys = self.api_keys()
        if key:
            keys[source_key] = key.strip()
        else:
            keys.pop(source_key, None)
        self._set_setting("api_keys", self.vault.encrypt_text(json.dumps(keys)))
        self.log(None, "API-Schlüssel " + ("hinterlegt" if key else "entfernt"), src.label)

    def source_unavailable(self, src: Source, keys: dict[str, str] | None = None) -> str:
        """Leerer Text = nutzbar; sonst Grund, warum die Quelle derzeit nicht abgefragt werden kann."""
        keys = self.api_keys() if keys is None else keys
        if src.local:
            return "" if self.refdata.available(src.key.removeprefix("lokal_")) else "Datenbestand noch nicht importiert (Verwaltung → Quellen & Daten)"
        if src.requires_key and not src.key_optional and not keys.get(src.key):
            return "API-Schlüssel fehlt (Verwaltung → Quellen & Daten)"
        return ""

    def test_source(self, source_key: str) -> dict[str, Any]:
        """Selbsttest einer Quelle über den Standard-Ausgang der Organisation (ohne Fallbezug)."""
        src = self.source_map().get(source_key)
        if not src:
            raise NotFound("Quelle nicht gefunden.")
        why = self.source_unavailable(src)
        if why:
            return {"ok": False, "message": why}
        kind, value = src.test_query
        started = time.time()
        try:
            http = self.case_http({"id": None, "opsec_level": 1, "egress_profile": ""})
            res = src.run(kind, value, http)
        except (SourceError, OpsecBlocked) as exc:
            return {"ok": False, "message": str(exc), "seconds": round(time.time() - started, 1)}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "message": f"Fehler: {exc}", "seconds": round(time.time() - started, 1)}
        self.log(None, "Quelle getestet", f"{src.label}: {len(res)} Treffer für Testabfrage")
        return {"ok": True, "count": len(res), "claims": sum(len(r.get("claims") or []) for r in res), "seconds": round(time.time() - started, 1),
                "sample": [r.get("title", "") for r in res[:3]]}

    # ------------------------------------------------------------------ Quellen-Prüfung (welche Quellen antworten wirklich?)
    def source_health(self) -> dict[str, dict[str, Any]]:
        """Ergebnis der letzten Prüfung je Quelle auf DIESER Installation ({} = noch nie geprüft)."""
        try:
            data = json.loads(self._setting("source_health", "{}") or "{}")
        except ValueError:
            data = {}
        return data if isinstance(data, dict) else {}

    def check_sources(self, keys: list[str] | None = None) -> dict[str, Any]:
        """Prüft Quellen nacheinander mit ihrer Testabfrage über den Standard-Netzausgang und merkt sich das Ergebnis.

        Lokale Referenzdaten und Quellen ohne hinterlegten Pflicht-Schlüssel werden als „nicht prüfbar“ geführt,
        nicht als Fehler. Es wird nichts in Fälle geschrieben."""
        health = self.source_health()
        results = []
        for src in self.all_sources():
            if keys and src.key not in keys:
                continue
            res = self.test_source(src.key)
            state = "ok" if res.get("ok") and res.get("count") else "leer" if res.get("ok") else "nicht_pruefbar" if self.source_unavailable(src) else "fehler"
            entry = {"state": state, "count": int(res.get("count") or 0), "claims": int(res.get("claims") or 0), "seconds": res.get("seconds"),
                     "message": str(res.get("message") or "")[:300], "checked_at": now_iso(), "query": f"{src.test_query[0]}: {src.test_query[1]}"}
            health[src.key] = entry
            results.append({"key": src.key, "label": src.label, "group": src.group, **entry})
        self._set_setting("source_health", json.dumps(health, ensure_ascii=False))
        summary = {s: sum(1 for r in results if r["state"] == s) for s in ("ok", "leer", "fehler", "nicht_pruefbar")}
        self.log(None, "Quellen geprüft", f"{len(results)} Quellen: {summary['ok']} liefern Treffer, {summary['leer']} ohne Treffer, "
                                          f"{summary['fehler']} Fehler, {summary['nicht_pruefbar']} nicht prüfbar")
        return {"checked_at": now_iso(), "summary": summary, "results": results}

    def source_report(self) -> str:
        """Prüfbericht als Markdown-Tabelle (für Abnahme und Pilotprotokoll)."""
        health = self.source_health()
        label = {"ok": "✓ liefert Treffer", "leer": "○ erreichbar, kein Treffer zur Testabfrage", "fehler": "✗ Fehler", "nicht_pruefbar": "– nicht prüfbar"}
        lines = ["# Quellen-Prüfbericht EagleEye PersonOSINT", "", f"Erstellt: {now_iso()} · Version {__import__('personosint').__version__}", "",
                 "| Quelle | Bereich | Ergebnis | Treffer | Aussagen | Dauer (s) | Geprüft am | Hinweis |", "|---|---|---|---|---|---|---|---|"]
        for s in self.all_sources():
            h = health.get(s.key)
            if not h:
                lines.append(f"| {s.label} | {s.group} | noch nicht geprüft | | | | | |")
                continue
            lines.append(f"| {s.label} | {s.group} | {label.get(h['state'], h['state'])} | {h['count']} | {h['claims']} | {h.get('seconds') or ''} | "
                         f"{h['checked_at'][:16].replace('T', ' ')} | {h['message'].replace('|', '/')} |")
        return "\n".join(lines) + "\n"

    # ------------------------------------------------------------------ OPSEC: Netzausgang je Fall (fail closed)
    def case_profile(self, case: dict[str, Any]) -> EgressProfile:
        pid = case.get("egress_profile") or self._setting("default_egress", "direkt")
        try:
            return self.egress_profile(pid)
        except NotFound as exc:
            raise OpsecBlocked("Der für diesen Fall gewählte Netzausgang existiert nicht mehr. Bitte im OPSEC-Reiter neu wählen.") from exc

    def case_http(self, case: dict[str, Any], user_agent: str = "") -> RecordingHttp:
        if self.network_gate is not None and case.get("id") is not None:
            refusal = self.network_gate(case["id"])
            if refusal:
                raise OpsecBlocked(refusal)
        lv = ops.level(case.get("opsec_level"))
        prof = self.case_profile(case)
        if lv.require_egress and prof.kind == "direkt":
            raise OpsecBlocked(f"OPSEC-Stufe {lv.key} „{lv.name}“ erlaubt keine Direktabfragen. Bitte im OPSEC-Reiter einen "
                               "Anonymisierungs-Ausgang (Proxy/Tor) wählen – die Administration richtet ihn unter Verwaltung → OPSEC ein.")
        if prof.kind == "proxy":
            self.proxy_check(prof)
        ua = prof.user_agent or user_agent or (ops.NEUTRAL_UA if lv.neutral_user_agent else "")
        inner = self.http if (prof.kind == "direkt" and not ua) else self.http_factory(prof, ua)
        user = current_user.get()
        uname = user["username"] if user else "system"
        cid = case["id"]

        def record(entry: dict[str, Any]) -> None:
            if cid is None:  # Selbsttest ohne Fallbezug
                return
            self.db.insert("egress_log", {"case_id": cid, "ts": now_iso(), "username": uname, "source": entry["source"], "host": entry["host"],
                                          "path": entry["path"], "query": entry["query"], "status": entry["status"], "egress": entry["egress"],
                                          "exposure": SOURCE_EXPOSURE.get(entry["source"], "plattform")})
        return RecordingHttp(inner, record, egress=prof.name, keys=self.api_keys())

    def _geocode(self, case: dict[str, Any], text: str) -> tuple[float, float] | None:
        """Ortsauflösung nur, wenn die OPSEC-Stufe es erlaubt – nie mit Direkt-Fallback."""
        if not self.auto_geocode or not ops.level(case.get("opsec_level")).auto_geocode:
            return None
        try:
            return geocode(text, self.case_http(case))
        except OpsecBlocked:
            return None

    # ------------------------------------------------------------------ OPSEC: Briefing, Status, Exporte
    def briefing_done(self, case: dict[str, Any], user: dict[str, Any] | None) -> bool:
        lv = ops.level(case.get("opsec_level"))
        if not lv.briefing or user is None:
            return True
        return bool(self.db.one("SELECT 1 AS x FROM opsec_acks WHERE case_id = ? AND user_id = ? AND level = ?", (case["id"], user["id"], lv.key)))

    def require_briefing(self, case: dict[str, Any]) -> None:
        if not self.briefing_done(case, current_user.get()):
            lv = ops.level(case.get("opsec_level"))
            raise OpsecBlocked(f"Für OPSEC-Stufe {lv.key} bitte zuerst das OPSEC-Briefing im Reiter „OPSEC“ lesen und bestätigen.")

    def ack_briefing(self, case_id: int) -> dict[str, Any]:
        case = self.get_case(case_id)
        user = current_user.get()
        lv = ops.level(case["opsec_level"])
        if not lv.briefing:
            raise Invalid("Für diese OPSEC-Stufe ist kein Briefing nötig.")
        if user and not self.briefing_done(case, user):
            self.db.insert("opsec_acks", {"case_id": case_id, "user_id": user["id"], "level": lv.key, "acked_at": now_iso()}, returning=False)
            self.log(case_id, "OPSEC-Briefing bestätigt", f"Stufe {lv.key} „{lv.name}“: {len(ops.BRIEFING[lv.key])} Regeln bestätigt")
        return self.opsec_status(case_id)

    def can_export(self, case: dict[str, Any], user: dict[str, Any] | None) -> bool:
        if user is None:
            return True
        lv = ops.level(case.get("opsec_level"))
        role = self.member_role(case, user)
        if role and role in lv.export_roles and user["role"] != "leser":
            return True
        if role == "leser" and "leser" in lv.export_roles:
            return True
        return user["role"] == "leitung" and "leitung" in lv.export_roles and not case.get("restricted")

    def register_export(self, case_id: int, kind: str, content: bytes | None = None, options: dict[str, Any] | None = None) -> str:
        """Prüft die Exportberechtigung und vergibt eine Export-Kennung (für Rückverfolgung bei Abfluss)."""
        case = self.get_case(case_id)
        user = current_user.get()
        if not self.can_export(case, user):
            lv = ops.level(case["opsec_level"])
            raise Forbidden(f"OPSEC-Stufe {lv.key}: Exporte dürfen nur {', '.join(lv.export_roles)} erstellen.")
        export_id = f"EX-{datetime.now():%y%m%d}-{secrets.token_hex(3).upper()}"
        self.db.insert("exports", {"case_id": case_id, "export_id": export_id, "kind": kind, "username": user["username"] if user else "system",
                                   "ts": now_iso(), "sha256": hashlib.sha256(content).hexdigest() if content else "",
                                   "options": json.dumps(options or {}, ensure_ascii=False)})
        return export_id

    def finish_export(self, export_id: str, content: bytes) -> None:
        self.db.execute("UPDATE exports SET sha256 = ? WHERE export_id = ?", (hashlib.sha256(content).hexdigest(), export_id))

    def opsec_status(self, case_id: int) -> dict[str, Any]:
        case = self.get_case(case_id)
        lv = ops.level(case["opsec_level"])
        user = current_user.get()
        try:
            prof = self.case_profile(case).as_dict()
        except OpsecBlocked as exc:
            prof = {"id": case["egress_profile"], "name": "fehlt", "kind": "?", "error": str(exc)}
        warnings = []
        if lv.require_egress and prof.get("kind") == "direkt":
            warnings.append("Kein Anonymisierungs-Ausgang gewählt – automatische Abfragen sind blockiert.")
        if lv.force_restricted and not case["restricted"]:
            warnings.append("Fall ist nicht vertraulich, obwohl die Stufe es verlangt.")
        acks = self.db.all("SELECT a.user_id, a.acked_at, u.display_name FROM opsec_acks a JOIN users u ON u.id = a.user_id "
                           "WHERE a.case_id = ? AND a.level = ? ORDER BY a.acked_at", (case_id, lv.key))
        team_ids = {i for i in [case["owner_id"], case["reviewer_id"]] if i} | {m["user_id"] for m in self.db.all("SELECT user_id FROM case_members WHERE case_id = ?", (case_id,))}
        missing = [] if not lv.briefing else [u["display_name"] for u in self.db.all("SELECT id, display_name FROM users") if u["id"] in team_ids and u["id"] not in {a["user_id"] for a in acks}]
        hosts = self.db.all("SELECT host, exposure, egress, COUNT(*) AS n, MIN(ts) AS first_ts, MAX(ts) AS last_ts FROM egress_log "
                            "WHERE case_id = ? GROUP BY host, exposure, egress ORDER BY n DESC", (case_id,))
        recent = self.db.all("SELECT * FROM egress_log WHERE case_id = ? ORDER BY id DESC LIMIT 100", (case_id,))
        exports = self.db.all("SELECT export_id, kind, username, ts, sha256 FROM exports WHERE case_id = ? ORDER BY id DESC", (case_id,))
        direct = int(self.db.scalar("SELECT COUNT(*) AS n FROM egress_log WHERE case_id = ? AND egress = ?", (case_id, DIRECT.name)) or 0)
        return {"level": ops.level_dict(lv), "codename": case["codename"], "profile": prof, "warnings": warnings,
                "briefing": ops.BRIEFING.get(lv.key, []), "briefing_done": self.briefing_done(case, user),
                "acks": acks, "acks_missing": missing, "hosts": hosts, "recent": recent, "exports": exports,
                "totals": {"requests": sum(h["n"] for h in hosts), "hosts": len({h["host"] for h in hosts}), "direct_requests": direct},
                "can_export": self.can_export(case, user)}

    # ------------------------------------------------------------------ Protokoll (Hash-Kette)
    def log(self, case_id: int | None, action: str, detail: str = "") -> None:
        user = current_user.get()
        uid, uname = (user["id"], user["username"]) if user else (None, "system")
        detail = detail[:2000]
        dh = hashlib.sha256(detail.encode()).hexdigest()
        with self._audit_lock, self.db.tx():
            self.db.advisory_lock(4711)
            row = self.db.run_in_tx("SELECT hash FROM audit ORDER BY id DESC LIMIT 1").fetchone()
            prev = (row["hash"] if row else "") or GENESIS
            ts = now_iso()
            h = _audit_hash(prev, ts, case_id, uid, uname, action, dh)
            self.db.run_in_tx("INSERT INTO audit (case_id, ts, user_id, username, action, detail, detail_hash, prev_hash, hash) "
                              "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (case_id, ts, uid, uname, action, detail, dh, prev, h))

    def verify_audit(self) -> dict[str, Any]:
        """Prüft die gesamte Kette: Verknüpfung, Hashes und (sofern nicht geschwärzt) die Detailtexte."""
        prev = GENESIS
        count = redacted = 0
        for row in self.db.all("SELECT * FROM audit ORDER BY id"):
            count += 1
            problem = ""
            if row["prev_hash"] != prev:
                problem = "Verkettung unterbrochen (Eintrag gelöscht oder eingefügt)"
            elif _audit_hash(prev, row["ts"], row["case_id"], row["user_id"], row["username"], row["action"], row["detail_hash"]) != row["hash"]:
                problem = "Eintrag wurde nachträglich verändert"
            elif row["redacted"]:
                redacted += 1
            elif hashlib.sha256(row["detail"].encode()).hexdigest() != row["detail_hash"]:
                problem = "Detailtext wurde nachträglich verändert"
            if problem:
                return {"ok": False, "entries": count, "broken_at": row["id"], "ts": row["ts"], "problem": problem, "redacted": redacted}
            prev = row["hash"]
        return {"ok": True, "entries": count, "redacted": redacted, "head": prev}

    # ------------------------------------------------------------------ Rechte
    @staticmethod
    def _uid() -> int | None:
        user = current_user.get()
        return user["id"] if user else None

    def member_role(self, case: dict[str, Any], user: dict[str, Any]) -> str | None:
        if case.get("owner_id") == user["id"]:
            return "bearbeiter"
        if case.get("reviewer_id") == user["id"]:
            return "pruefer"
        row = self.db.one("SELECT role FROM case_members WHERE case_id = ? AND user_id = ?", (case["id"], user["id"]))
        return row["role"] if row else None

    def permissions(self, case: dict[str, Any], user: dict[str, Any] | None) -> set[str]:
        """read · write (recherchieren) · review (Treffer/Freigabe prüfen) · manage (Team, Stammdaten) · delete"""
        if user is None:  # System/CLI
            return {"read", "write", "review", "manage", "delete"}
        role = self.member_role(case, user)
        perms: set[str] = set()
        supervisor = user["role"] in SUPERVISORS and not case.get("restricted")
        if supervisor:
            perms |= {"read", "review", "manage"}
            if user["role"] == "leitung":
                perms |= {"write", "delete"}
        if role:
            perms.add("read")
            if user["role"] != "leser" and role in {"bearbeiter", "pruefer"}:
                perms |= {"write", "review"}
            if role == "bearbeiter" and user["role"] != "leser" and case.get("owner_id") == user["id"]:
                perms |= {"manage", "delete"}
            if user["role"] == "leser" or role == "leser":
                perms -= {"write", "review", "manage", "delete"}
                perms.add("read")
        return perms

    def require(self, case_id: int, perm: str) -> dict[str, Any]:
        case = self.get_case(case_id)
        if perm not in self.permissions(case, current_user.get()):
            if "read" not in self.permissions(case, current_user.get()):
                raise NotFound("Fall nicht gefunden.")  # Existenz vertraulicher Fälle nicht preisgeben
            raise Forbidden({"write": "Sie haben für diesen Fall nur Leserechte.",
                             "review": "Prüfen/Freigeben ist für diesen Fall nicht erlaubt.",
                             "manage": "Nur Fallverantwortliche oder die Teamleitung dürfen das ändern.",
                             "delete": "Nur Fallverantwortliche oder die Teamleitung dürfen den Fall löschen."}.get(perm, "Keine Berechtigung."))
        return case

    # ------------------------------------------------------------------ Anwesenheit („bearbeitet gerade“)
    def heartbeat(self, case_id: int, tab: str = "") -> list[dict[str, Any]]:
        user = current_user.get()
        now = time.time()
        bucket = self._presence.setdefault(case_id, {})
        if user:
            bucket[user["id"]] = (user["display_name"], now, tab)
        for uid in [u for u, (_, ts, _) in bucket.items() if now - ts > 90]:
            bucket.pop(uid, None)
        return [{"user_id": uid, "name": name, "tab": t, "seconds_ago": int(now - ts)}
                for uid, (name, ts, t) in bucket.items() if not user or uid != user["id"]]

    # ------------------------------------------------------------------ Fälle
    def create_case(self, payload: dict[str, Any]) -> dict[str, Any]:
        title = (payload.get("title") or "").strip()
        purpose = (payload.get("purpose") or "").strip()
        legal = (payload.get("legal_basis") or "").strip()
        ctype = payload.get("case_type") or "personensuche"
        if not title:
            raise Invalid("Bitte einen Falltitel angeben.")
        if ctype not in CASE_TYPES:
            raise Invalid("Unbekannte Fallart.")
        if len(purpose) < 10:
            raise Invalid("Bitte den Zweck der Recherche nachvollziehbar beschreiben (mind. 10 Zeichen).")
        if len(legal) < 3:
            raise Invalid("Bitte Rechtsgrundlage bzw. Auftrag/Einwilligung angeben.")
        mandate = self._mandate_check(payload.get("mandate_check"), ctype)
        default_level = int(self._setting("default_opsec_level", "1"))
        lv = ops.level(payload.get("opsec_level") or default_level)
        codename = (payload.get("codename") or "").strip().upper()[:40] or (ops.new_codename() if lv.codename else "")
        egress = payload.get("egress_profile") or ""
        if egress:
            self.egress_profile(egress)
        restricted = bool(payload.get("restricted")) or lv.force_restricted
        year = datetime.now().year
        count = (self.db.one("SELECT COUNT(*) AS n FROM cases WHERE reference LIKE ?", (f"EE-{year}-%",)) or {"n": 0})["n"]
        ts = now_iso()
        cid = self.db.insert("cases", {
            "reference": f"EE-{year}-{count + 1:04d}", "title": title, "case_type": ctype, "purpose": purpose,
            "legal_basis": legal, "client": (payload.get("client") or "").strip(), "analyst": (payload.get("analyst") or "").strip(),
            "status": "offen", "notes": payload.get("notes") or "", "created_at": ts, "updated_at": ts,
            "owner_id": self._uid(), "due_date": (payload.get("due_date") or "").strip(),
            "priority": payload.get("priority") if payload.get("priority") in {"niedrig", "normal", "hoch", "dringend"} else ("dringend" if ctype == "vermisst" else "normal"),
            "restricted": 1 if restricted else 0, "opsec_level": lv.key, "codename": codename, "egress_profile": egress,
            "mandate_check": json.dumps(mandate, ensure_ascii=False) if mandate else ""})
        if mandate:
            self.log(cid, "Auftragsprüfung", f"{len(mandate['warnings'])} Warnsignal(e)" + (f" – übergangen mit Begründung: {mandate['override_reason']}" if mandate["warnings"] else " – unauffällig"))
        self.log(cid, "Fall angelegt", f"{CASE_TYPES[ctype]}: {title} · Zweck: {purpose} · Grundlage: {legal} · OPSEC-Stufe {lv.key}"
                 + (f" · Deckname {codename}" if codename else ""))
        subject = payload.get("subject")
        if subject and (subject.get("label") or "").strip():
            self.create_entity(cid, {**subject, "type": "person", "is_subject": True})
        if ctype in {"vermisst", "investigativ"}:
            self.generate_tasks(cid)
        return self.get_case(cid)

    def _mandate_check(self, data: Any, ctype: str) -> dict[str, Any] | None:
        """Wertet die Auftragsprüfung aus. Warnsignale verlangen eine Begründung durch Teamleitung oder Administration."""
        if not data:
            return None
        answers = data.get("answers") or {}
        warnings = []
        for q in MANDATE_QUESTIONS:
            if q["key"] == "freiwillig" and ctype != "vermisst":
                continue
            ans = answers.get(q["key"])
            if ans is None:
                raise Invalid("Bitte alle Fragen der Auftragsprüfung beantworten.")
            if bool(ans) == q["risk"]:
                warnings.append(q["text"])
        reason = str(data.get("override_reason") or "").strip()
        user = current_user.get()
        if warnings:
            if not user or user["role"] not in {"leitung", "admin"}:
                raise Forbidden("Die Auftragsprüfung zeigt Warnsignale (" + str(len(warnings)) + "). Solche Aufträge darf nur die Teamleitung "
                                "nach eigener Prüfung annehmen. Bitte Teamleitung einbinden oder den Auftrag ablehnen.")
            if len(reason) < 30:
                raise Invalid("Bei Warnsignalen ist eine ausführliche Begründung nötig (mind. 30 Zeichen), warum der Auftrag dennoch zulässig ist.")
        return {"answers": {k: bool(v) for k, v in answers.items()}, "warnings": warnings, "override_reason": reason if warnings else "",
                "checked_by": user["display_name"] if user else "System", "checked_at": now_iso()}

    # ------------------------------------------------------------------ Löschfristen
    def retention_months(self) -> int:
        return int(self._setting("retention_months", "12"))

    def set_retention_months(self, months: int) -> int:
        if not 1 <= int(months) <= 120:
            raise Invalid("Löschfrist bitte zwischen 1 und 120 Monaten wählen.")
        self._set_setting("retention_months", str(int(months)))
        self.log(None, "Standard-Löschfrist geändert", f"{int(months)} Monate nach Abschluss")
        return int(months)

    def retention_overview(self) -> dict[str, Any]:
        today = date.today().isoformat()
        soon = date.fromordinal(date.today().toordinal() + 30).isoformat()
        rows = self.db.all("SELECT c.id, c.reference, c.title, c.status, c.restricted, c.retention_until, u.display_name AS owner_name FROM cases c "
                           "LEFT JOIN users u ON u.id = c.owner_id WHERE c.retention_until != '' AND c.retention_until <= ? ORDER BY c.retention_until", (soon,))
        for r in rows:
            r["due"] = r["retention_until"] <= today
            if r["restricted"]:
                r["title"] = "[vertraulicher Fall]"
        return {"months": self.retention_months(), "cases": rows,
                "without_deadline": int(self.db.scalar("SELECT COUNT(*) AS n FROM cases WHERE retention_until = '' AND status IN ('abgeschlossen', 'archiviert')") or 0)}

    def retention_reminders(self) -> int:
        """Einmalige Erinnerung an Verantwortliche und Teamleitung, wenn die Löschfrist eines Falls erreicht ist."""
        from .monitor import notify

        today = date.today().isoformat()
        n = 0
        leads = {u["id"] for u in self.db.all("SELECT id FROM users WHERE role = 'leitung' AND active = 1")}
        for c in self.db.all("SELECT * FROM cases WHERE retention_until != '' AND retention_until <= ?", (today,)):
            if self.db.scalar("SELECT COUNT(*) AS n FROM notifications WHERE case_id = ? AND kind = 'loeschfrist'", (c["id"],)):
                continue
            targets = ({c["owner_id"]} if c["owner_id"] else set()) | (set() if c["restricted"] else leads)
            label = c["codename"] if ops.level(c["opsec_level"]).codename and c["codename"] else c["reference"]
            n += notify(self, targets, c["id"], f"Löschfrist erreicht: Fall {label} (seit {c['retention_until']}). Bitte löschen oder Frist begründet verlängern.",
                        f"#/case/{c['id']}/overview", "loeschfrist")
        return n

    def list_cases(self, view: str = "") -> list[dict[str, Any]]:
        rows = self.db.all("""
            SELECT c.*,
              (SELECT COUNT(*) FROM entities e WHERE e.case_id = c.id) AS entity_count,
              (SELECT COUNT(*) FROM findings f WHERE f.case_id = c.id AND f.status = 'neu') AS open_findings,
              (SELECT COUNT(*) FROM findings f WHERE f.case_id = c.id AND f.status = 'bestätigt') AS confirmed_findings,
              (SELECT label FROM entities e WHERE e.case_id = c.id AND e.is_subject = 1 ORDER BY e.id LIMIT 1) AS subject_label,
              (SELECT display_name FROM users u WHERE u.id = c.owner_id) AS owner_name,
              (SELECT display_name FROM users u WHERE u.id = c.reviewer_id) AS reviewer_name
            FROM cases c ORDER BY c.updated_at DESC, c.id DESC""")
        user = current_user.get()
        today = date.today().isoformat()
        out = []
        for r in rows:
            perms = self.permissions(r, user)
            if "read" not in perms:
                continue
            r["case_type_label"] = CASE_TYPES.get(r["case_type"], r["case_type"])
            r["my_role"] = self.member_role(r, user) if user else None
            if ops.level(r["opsec_level"]).codename and r["codename"]:
                r["display_name"], r["subject_label"], r["title"] = r["codename"], None, f"Deckname {r['codename']}"
            else:
                r["display_name"] = r["subject_label"] or r["title"]
            r["overdue"] = bool(r["due_date"]) and r["due_date"] < today and r["status"] not in {"freigegeben", "abgeschlossen", "archiviert"}
            mine = bool(user) and r["my_role"] in {"bearbeiter", "pruefer"}
            if view == "mine" and not mine:
                continue
            if view == "review" and not (r["status"] == "zur Prüfung" and "review" in perms and (not user or r["owner_id"] != user["id"])):
                continue
            if view == "overdue" and not r["overdue"]:
                continue
            out.append(r)
        return out

    def get_case(self, case_id: int) -> dict[str, Any]:
        case = self.db.one("SELECT * FROM cases WHERE id = ?", (case_id,))
        if not case:
            raise NotFound("Fall nicht gefunden.")
        case["case_type_label"] = CASE_TYPES.get(case["case_type"], case["case_type"])
        return case

    def case_team(self, case: dict[str, Any]) -> dict[str, Any]:
        names = {u["id"]: u for u in self.db.all("SELECT id, username, display_name, role FROM users")}
        members = self.db.all("SELECT m.user_id, m.role, u.display_name, u.username FROM case_members m JOIN users u ON u.id = m.user_id "
                              "WHERE m.case_id = ? ORDER BY u.display_name", (case["id"],))
        return {"owner": names.get(case.get("owner_id")), "reviewer": names.get(case.get("reviewer_id")), "members": members}

    def update_case(self, case_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        case = self.get_case(case_id)
        user = current_user.get()
        perms = self.permissions(case, user)
        basic = {"title", "purpose", "legal_basis", "client", "analyst", "notes"}
        team = {"owner_id", "reviewer_id", "due_date", "priority", "restricted", "opsec_level", "codename", "egress_profile", "retention_until"}
        values = {k: v for k, v in payload.items() if k in basic | team | {"status"} and v is not None}
        if "opsec_level" in values:
            new_lv = int(values["opsec_level"])
            if new_lv not in LEVELS:
                raise Invalid("Unbekannte OPSEC-Stufe.")
            values["opsec_level"] = new_lv
            if new_lv < case["opsec_level"] and len((payload.get("opsec_reason") or "").strip()) < 10:
                raise Invalid("Das Absenken der OPSEC-Stufe bitte begründen (mind. 10 Zeichen).")
            lv_new = ops.level(new_lv)
            if lv_new.force_restricted:
                values["restricted"] = 1
            if lv_new.codename and not (values.get("codename") or case["codename"]):
                values["codename"] = ops.new_codename()
        if "codename" in values:
            values["codename"] = str(values["codename"]).strip().upper()[:40]
        if "egress_profile" in values and values["egress_profile"]:
            self.egress_profile(values["egress_profile"])
        if "restricted" in values and not values["restricted"] and ops.level(values.get("opsec_level", case["opsec_level"])).force_restricted:
            raise Invalid("Diese OPSEC-Stufe verlangt einen vertraulichen Fall.")
        if set(values) & (basic | team) and "manage" not in perms:
            raise Forbidden("Nur Fallverantwortliche oder die Teamleitung dürfen Stammdaten und Team ändern.")
        for key in ("owner_id", "reviewer_id"):
            if key in values:
                values[key] = int(values[key]) if values[key] not in ("", 0, "0") else None
                if values[key] and not self.db.one("SELECT id FROM users WHERE id = ? AND active = 1", (values[key],)):
                    raise Invalid("Ausgewählte Person existiert nicht oder ist deaktiviert.")
        owner = values.get("owner_id", case["owner_id"])
        reviewer = values.get("reviewer_id", case["reviewer_id"])
        if owner and reviewer and owner == reviewer:
            raise Invalid("Vier-Augen-Prinzip: Bearbeitung und Prüfung müssen verschiedene Personen sein.")
        if "priority" in values and values["priority"] not in {"niedrig", "normal", "hoch", "dringend"}:
            raise Invalid("Ungültige Priorität.")
        if "restricted" in values:
            values["restricted"] = 1 if values["restricted"] else 0
            if values["restricted"] and not owner:
                raise Invalid("Ein vertraulicher Fall braucht eine verantwortliche Person.")
        if "status" in values:
            self._check_status_change(case, values["status"], user, perms, reviewer)
        if "due_date" in values and values["due_date"] and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", values["due_date"]):
            raise Invalid("Fälligkeit bitte als Datum angeben.")
        if "retention_until" in values and values["retention_until"] and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(values["retention_until"])):
            raise Invalid("Löschfrist bitte als Datum angeben.")
        if values.get("status") in {"abgeschlossen", "archiviert"} and not (values.get("retention_until") or case.get("retention_until")):
            months = self.retention_months()
            d = date.today()
            y, m = divmod(d.month - 1 + months, 12)
            values["retention_until"] = date(d.year + y, m + 1, min(d.day, 28)).isoformat()
        values["updated_at"] = now_iso()
        self.db.update("cases", case_id, values, expected_version=payload.get("version"))
        changed = [k for k in values if k != "updated_at"]
        names = {u["id"]: u["display_name"] for u in self.db.all("SELECT id, display_name FROM users")}
        labels = {"owner_id": "Verantwortlich", "reviewer_id": "Prüfperson", "due_date": "Fällig", "priority": "Priorität",
                  "restricted": "Vertraulich", "status": "Status", "opsec_level": "OPSEC-Stufe", "codename": "Deckname",
                  "egress_profile": "Netzausgang", "retention_until": "Löschfrist"}

        def fmt(k: str) -> str:
            if k in {"owner_id", "reviewer_id"}:
                return f"{labels[k]} → {names.get(values[k], 'niemand')}"
            if k == "restricted":
                return f"Vertraulich → {'ja' if values[k] else 'nein'}"
            return f"{labels[k]} → {values[k]}" if k in labels else k

        detail = ", ".join(fmt(k) for k in changed)
        if "opsec_level" in changed and values["opsec_level"] != case["opsec_level"]:
            self.log(case_id, "OPSEC-Stufe geändert", f"{case['opsec_level']} → {values['opsec_level']}"
                     + (f" · Begründung: {payload.get('opsec_reason')}" if payload.get("opsec_reason") else ""))
        self.log(case_id, "Status geändert" if changed == ["status"] else "Fall geändert", detail)
        return self.get_case(case_id)

    def _check_status_change(self, case: dict[str, Any], status: str, user: dict[str, Any] | None, perms: set[str], reviewer: Any) -> None:
        if status not in CASE_STATUSES:
            raise Invalid("Ungültiger Status.")
        if status == case["status"]:
            return
        if user is None:
            return
        if status == "freigegeben":
            if "review" not in perms:
                raise Forbidden("Freigeben dürfen nur die zugewiesene Prüfperson oder die Teamleitung.")
            if case["owner_id"] == user["id"]:
                raise Forbidden("Vier-Augen-Prinzip: Den eigenen Fall kann man nicht selbst freigeben.")
            if case["status"] != "zur Prüfung":
                raise Invalid("Freigeben ist nur aus dem Status „zur Prüfung“ möglich.")
        elif status == "zur Prüfung":
            if "write" not in perms:
                raise Forbidden("Keine Berechtigung.")
            if not reviewer:
                raise Invalid("Bitte zuerst eine Prüfperson zuweisen (Fall bearbeiten → Team).")
        elif "write" not in perms and "manage" not in perms:
            raise Forbidden("Keine Berechtigung, den Status zu ändern.")

    def set_members(self, case_id: int, members: list[dict[str, Any]]) -> dict[str, Any]:
        case = self.get_case(case_id)
        clean: dict[int, str] = {}
        for m in members:
            uid = int(m.get("user_id") or 0)
            role = m.get("role") or "bearbeiter"
            if role not in MEMBER_ROLES:
                raise Invalid("Unbekannte Rolle im Fall.")
            if not self.db.one("SELECT id FROM users WHERE id = ?", (uid,)):
                raise Invalid("Unbekannte Person.")
            if uid not in (case["owner_id"], case["reviewer_id"]):
                clean[uid] = role
        with self.db.tx():
            self.db.run_in_tx("DELETE FROM case_members WHERE case_id = ?", (case_id,))
            for uid, role in clean.items():
                self.db.run_in_tx("INSERT INTO case_members (case_id, user_id, role, added_at) VALUES (?, ?, ?, ?)", (case_id, uid, role, now_iso()))
        names = {u["id"]: u["display_name"] for u in self.db.all("SELECT id, display_name FROM users")}
        self.log(case_id, "Team geändert", ", ".join(f"{names.get(u, u)} ({MEMBER_ROLES[r]})" for u, r in clean.items()) or "keine weiteren Mitglieder")
        return self.case_team(self.get_case(case_id))

    def emergency_access(self, case_id: int, reason: str) -> None:
        """Administrativer Notfallzugriff auf einen vertraulichen Fall – nur mit Begründung, dauerhaft protokolliert."""
        user = current_user.get()
        if not user or user["role"] != "admin":
            raise Forbidden("Nur die Administration darf Notfallzugriff erteilen.")
        if len((reason or "").strip()) < 15:
            raise Invalid("Bitte den Notfallzugriff ausführlich begründen (mind. 15 Zeichen).")
        self.get_case(case_id)
        self.db.execute("DELETE FROM case_members WHERE case_id = ? AND user_id = ?", (case_id, user["id"]))
        self.db.insert("case_members", {"case_id": case_id, "user_id": user["id"], "role": "leser", "added_at": now_iso()}, returning=False)
        self.log(case_id, "NOTFALLZUGRIFF", f"{user['display_name']}: {reason.strip()}")

    def restricted_cases(self) -> list[dict[str, Any]]:
        return self.db.all("SELECT c.id, c.reference, c.created_at, c.status, u.display_name AS owner_name FROM cases c "
                           "LEFT JOIN users u ON u.id = c.owner_id WHERE c.restricted = 1 ORDER BY c.id DESC")

    def delete_case(self, case_id: int) -> None:
        case = self.get_case(case_id)
        for e in self.db.all("SELECT photo FROM entities WHERE case_id = ? AND photo != ''", (case_id,)):
            (self.data_dir / "photos" / e["photo"]).unlink(missing_ok=True)
        for ev in self.db.all("SELECT file, warc_file, text_file FROM evidence WHERE case_id = ?", (case_id,)):
            for name in (ev["file"], ev["warc_file"], ev["text_file"]):
                if name:
                    (self.data_dir / "evidence" / name).unlink(missing_ok=True)
        self.db.execute("DELETE FROM cases WHERE id = ?", (case_id,))
        # Personenbezogene Protokolltexte schwärzen; Hashes bleiben, damit die Kette prüfbar bleibt
        self.db.execute("UPDATE audit SET detail = '[gelöscht]', redacted = 1 WHERE case_id = ?", (case_id,))
        self.log(case_id, "Fall gelöscht", f"Fall {case['reference']} inkl. aller Daten gelöscht; Protokolltexte geschwärzt")

    def touch(self, case_id: int) -> None:
        self.db.execute("UPDATE cases SET updated_at = ? WHERE id = ?", (now_iso(), case_id))

    # ------------------------------------------------------------------ Entitäten
    def _entity(self, case_id: int, entity_id: int) -> dict[str, Any]:
        e = self.db.one("SELECT * FROM entities WHERE id = ? AND case_id = ?", (entity_id, case_id))
        if not e:
            raise NotFound("Eintrag nicht gefunden.")
        return e

    def create_entity(self, case_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        self.get_case(case_id)
        etype = payload.get("type") or "person"
        label = (payload.get("label") or "").strip()
        if etype not in ENTITY_TYPES:
            raise Invalid("Unbekannter Typ.")
        if not label:
            raise Invalid("Bitte eine Bezeichnung bzw. einen Namen angeben.")
        data = {k: v for k, v in (payload.get("data") or {}).items() if v not in (None, "")}
        eid = self.db.insert("entities", {"case_id": case_id, "type": etype, "label": label,
                                          "is_subject": 1 if payload.get("is_subject") else 0, "data": data, "created_at": now_iso()})
        if etype == "person":
            self.add_identifier(case_id, eid, {"kind": "name", "value": label, "verified": True}, log=False)
        for ident in payload.get("identifiers") or []:
            if (ident.get("value") or "").strip():
                self.add_identifier(case_id, eid, ident, log=False)
        if etype == "ort":
            coords = self._geocode(self.get_case(case_id), label)
            if coords:
                data.update({"lat": coords[0], "lon": coords[1]})
                self.db.update("entities", eid, {"data": data})
        self.log(case_id, "Eintrag angelegt", f"{ENTITY_TYPES[etype]}: {label}" + (" (Zielperson)" if payload.get("is_subject") else ""))
        self.touch(case_id)
        return self.get_entity(case_id, eid)

    def get_entity(self, case_id: int, entity_id: int) -> dict[str, Any]:
        e = self._entity(case_id, entity_id)
        e["identifiers"] = self.db.all("SELECT * FROM identifiers WHERE entity_id = ? ORDER BY kind, id", (entity_id,))
        e["type_label"] = ENTITY_TYPES.get(e["type"], e["type"])
        if e["type"] == "person":
            e["risk"] = self.risk_assessment(e)
        return e

    def list_entities(self, case_id: int) -> list[dict[str, Any]]:
        self.get_case(case_id)
        out = []
        for e in self.db.all("SELECT * FROM entities WHERE case_id = ? ORDER BY is_subject DESC, type, label", (case_id,)):
            e["identifiers"] = self.db.all("SELECT * FROM identifiers WHERE entity_id = ? ORDER BY kind, id", (e["id"],))
            e["type_label"] = ENTITY_TYPES.get(e["type"], e["type"])
            e["finding_count"] = (self.db.one("SELECT COUNT(*) AS n FROM findings WHERE entity_id = ?", (e["id"],)) or {})["n"]
            out.append(e)
        return out

    def update_entity(self, case_id: int, entity_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        e = self._entity(case_id, entity_id)
        values: dict[str, Any] = {}
        if payload.get("label"):
            values["label"] = payload["label"].strip()
        if "data" in payload and isinstance(payload["data"], dict):
            data = {**e["data"], **payload["data"]}
            values["data"] = {k: v for k, v in data.items() if v not in (None, "", [])}
        if "is_subject" in payload:
            values["is_subject"] = 1 if payload["is_subject"] else 0
        self.db.update("entities", entity_id, values, expected_version=payload.get("version"))
        self.log(case_id, "Eintrag geändert", f"{e['label']}: " + ", ".join(values))
        self.touch(case_id)
        return self.get_entity(case_id, entity_id)

    def delete_entity(self, case_id: int, entity_id: int) -> None:
        e = self._entity(case_id, entity_id)
        if e["photo"]:
            (self.data_dir / "photos" / e["photo"]).unlink(missing_ok=True)
        self.db.execute("DELETE FROM entities WHERE id = ?", (entity_id,))
        self.log(case_id, "Eintrag gelöscht", e["label"])

    def set_photo(self, case_id: int, entity_id: int, content: bytes, filename: str) -> dict[str, Any]:
        e = self._entity(case_id, entity_id)
        ext = Path(filename).suffix.lower()
        if ext not in {".jpg", ".jpeg", ".png", ".webp"}:
            raise Invalid("Nur JPG, PNG oder WEBP erlaubt.")
        if len(content) > 8_000_000:
            raise Invalid("Bild ist größer als 8 MB.")
        content, removed = strip_image_metadata(content)
        name = f"{entity_id}_{hashlib.sha256(content).hexdigest()[:16]}{'.jpg' if ext == '.jpeg' else ext}.enc"
        if e["photo"]:
            (self.data_dir / "photos" / e["photo"]).unlink(missing_ok=True)
        (self.data_dir / "photos" / name).write_bytes(self.vault.encrypt(content))
        self.db.update("entities", entity_id, {"photo": name})
        self.log(case_id, "Foto hinterlegt", e["label"] + (f" · Metadaten entfernt: {', '.join(removed)}" if removed else " · keine Metadaten enthalten"))
        return self.get_entity(case_id, entity_id)

    def photo_bytes(self, case_id: int, entity_id: int) -> tuple[bytes, str] | None:
        """Entschlüsseltes Foto und Medientyp (Altbestände ohne Verschlüsselung werden ebenfalls gelesen)."""
        path = self.photo_path(case_id, entity_id)
        if not path:
            return None
        name = path.name.removesuffix(".enc")
        media = {"png": "image/png", "webp": "image/webp"}.get(name.rsplit(".", 1)[-1], "image/jpeg")
        return self.vault.decrypt(path.read_bytes()), media

    def photo_path(self, case_id: int, entity_id: int) -> Path | None:
        e = self._entity(case_id, entity_id)
        if not e["photo"]:
            return None
        p = self.data_dir / "photos" / e["photo"]
        return p if p.exists() else None

    # ------------------------------------------------------------------ Identifikatoren
    def add_identifier(self, case_id: int, entity_id: int, payload: dict[str, Any], log: bool = True, source: str = "Analyst",
                       finding_id: int | None = None) -> dict[str, Any]:
        e = self._entity(case_id, entity_id)
        kind = payload.get("kind") or "other"
        value = (payload.get("value") or "").strip()
        if kind not in IDENTIFIER_KINDS:
            raise Invalid("Unbekannte Art des Identifikators.")
        if not value:
            raise Invalid("Bitte einen Wert eingeben.")
        if kind == "email" and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value):
            raise Invalid("Ungültige E-Mail-Adresse.")
        if kind == "phone" and len(re.sub(r"\D", "", value)) < 6:
            raise Invalid("Telefonnummer zu kurz.")
        norm = normalize(kind, value)
        existing = self.db.one("SELECT * FROM identifiers WHERE entity_id = ? AND kind = ? AND normalized = ?", (entity_id, kind, norm))
        if existing:
            return existing
        iid = self.db.insert("identifiers", {"case_id": case_id, "entity_id": entity_id, "kind": kind, "value": value,
                                             "normalized": norm, "source": payload.get("source") or source,
                                             "verified": 1 if payload.get("verified") else 0, "created_at": now_iso(), "finding_id": finding_id})
        if log:
            self.log(case_id, "Identifikator ergänzt", f"{e['label']}: {IDENTIFIER_KINDS[kind]} = {value}")
            self.touch(case_id)
        return self.db.one("SELECT * FROM identifiers WHERE id = ?", (iid,))  # type: ignore[return-value]

    def delete_identifier(self, case_id: int, ident_id: int) -> None:
        row = self.db.one("SELECT * FROM identifiers WHERE id = ? AND case_id = ?", (ident_id, case_id))
        if not row:
            raise NotFound("Identifikator nicht gefunden.")
        self.db.execute("DELETE FROM identifiers WHERE id = ?", (ident_id,))
        self.log(case_id, "Identifikator entfernt", f"{row['kind']}: {row['value']}")

    # ------------------------------------------------------------------ Suche
    def available_sources(self) -> list[dict[str, Any]]:
        keys = self.api_keys()
        health = self.source_health()
        return [{"key": s.key, "label": s.label, "description": s.description, "kinds": list(s.kinds),
                 "kind_labels": [IDENTIFIER_KINDS.get(k, k) for k in s.kinds], "group": s.group, "local": s.local,
                 "exposure": "lokal" if s.local else SOURCE_EXPOSURE.get(s.key, "plattform"),
                 "requires_key": s.requires_key, "key_optional": s.key_optional, "key_set": bool(keys.get(s.key)),
                 "unavailable": self.source_unavailable(s, keys), "license": s.license, "cost": s.cost,
                 "reliability": s.reliability, "docs": s.docs, "key_help": s.key_help,
                 "produces": list(s.produces), "produces_labels": [IDENTIFIER_KINDS.get(k, k) for k in s.produces],
                 "health": health.get(s.key), "manual_only": s.key in MANUAL_ONLY} for s in self.all_sources()]

    def plan_search(self, case_id: int, entity_id: int, source_keys: list[str] | None = None,
                    only: tuple[str, str] | None = None) -> list[tuple[str, str, str]]:
        idents = self.db.all("SELECT * FROM identifiers WHERE entity_id = ? AND case_id = ?", (entity_id, case_id))
        smap = self.source_map()
        # ohne ausdrückliche Auswahl nie die Quellen, die nur einzeln laufen dürfen (Handelsregister)
        keys = source_keys or [k for k in smap if k not in MANUAL_ONLY]
        plan: list[tuple[str, str, str]] = []
        for key in keys:
            src = smap.get(key)
            if not src:
                continue
            seen = set()
            for ident in idents:
                kind = "name" if ident["kind"] == "alias" else ident["kind"]
                if only and (kind, ident["normalized"]) != only:
                    continue
                if kind in src.kinds and ident["normalized"] not in seen:
                    seen.add(ident["normalized"])
                    # Benutzernamen/E-Mails normalisiert abfragen (ohne @, Kleinschreibung)
                    value = ident["normalized"] if kind in {"username", "email"} else ident["value"]
                    plan.append((key, kind, value))
        return plan

    def run_search(self, case_id: int, entity_id: int, source_keys: list[str] | None = None,
                   only: tuple[str, str] | None = None, pivot: dict[str, Any] | None = None,
                   queries: list[tuple[str, str, str]] | None = None, user_agent: str = "") -> dict[str, Any]:
        """``only`` begrenzt die Suche auf eine Kennung (Art, normalisierter Wert); ``pivot`` hält fest, aus welchem
        Treffer diese Folgesuche entstand (Herkunftskette). ``queries``: fertige Abfrageliste (Quelle, Art, Wert) der
        Tiefenrecherche – Varianten, die nicht als Kennung der Person gespeichert werden. ``user_agent``: wechselnde
        Browserkennung je Suche (Tarnung)."""
        case = self.get_case(case_id)
        subject = self.get_entity(case_id, entity_id)
        lv = ops.level(case["opsec_level"])
        self.require_briefing(case)
        smap = self.source_map()
        keys_now = self.api_keys()
        full_plan = [q for q in queries if q[0] in smap] if queries is not None else self.plan_search(case_id, entity_id, source_keys, only)
        unavailable = [x for x in full_plan if self.source_unavailable(smap[x[0]], keys_now)]
        full_plan = [x for x in full_plan if x not in unavailable]
        expo = lambda k: "lokal" if smap[k].local else SOURCE_EXPOSURE.get(k, "plattform")  # noqa: E731
        plan = [x for x in full_plan if EXPOSURE[expo(x[0])]["rank"] <= lv.max_exposure]
        blocked = [x for x in full_plan if x not in plan]
        if not plan and unavailable:
            raise Invalid("Die gewählten Quellen sind nicht nutzbar: " + "; ".join(sorted({f"{smap[k].label}: {self.source_unavailable(smap[k], keys_now)}" for k, _, _ in unavailable})))
        if not full_plan:
            raise Invalid("Keine passenden Identifikatoren für die gewählten Quellen. Bitte z. B. Name, Benutzername oder E-Mail ergänzen.")
        if not plan:
            raise OpsecBlocked(f"Alle gewählten Quellen überschreiten die für OPSEC-Stufe {lv.key} erlaubte Exposition.")
        http = self.case_http(case, user_agent=user_agent)  # wirft OpsecBlocked, wenn der Ausgang fehlt oder nicht erreichbar ist
        from . import __version__

        # Konfigurations-Snapshot je Lauf (Muster aus SpiderFoot): macht nachvollziehbar, womit und worüber gesucht wurde
        snapshot = {"version": __version__, "opsec_level": lv.key, "egress": http.egress, "egress_kind": self.case_profile(case).kind,
                    "sources": [{"key": k, "label": smap[k].label, "reliability": smap[k].reliability, "exposure": expo(k),
                                 "license": smap[k].license} for k in dict.fromkeys(x[0] for x in plan)],
                    "blocked": sorted({smap[k].label for k, _, _ in blocked}), "unavailable": sorted({smap[k].label for k, _, _ in unavailable})}
        sid = self.db.insert("searches", {"case_id": case_id, "entity_id": entity_id, "started_at": now_iso(),
                                          "queries": [{"source": k, "kind": kd, "value": v} for k, kd, v in plan],
                                          "snapshot": snapshot, "pivot": pivot or {}})
        status: list[dict[str, Any]] = [{"source": smap[k].label, "query": v, "ok": False, "count": 0,
                                         "message": f"Durch OPSEC-Stufe {lv.key} gesperrt (Exposition „{EXPOSURE[expo(k)]['label']}“)"}
                                        for k, _, v in blocked]
        status += [{"source": smap[k].label, "query": v, "ok": False, "count": 0, "message": self.source_unavailable(smap[k], keys_now)}
                   for k, _, v in unavailable]
        candidates: list[dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=8) as pool:
            futures = {pool.submit(smap[k].run, kd, v, http): (k, kd, v) for k, kd, v in plan}
            for fut in as_completed(futures):
                k, kd, v = futures[fut]
                try:
                    res = fut.result()
                    candidates.extend(res)
                    status.append({"source": smap[k].label, "query": v, "ok": True, "count": len(res), "message": getattr(res, "note", "")})
                except SourceError as exc:
                    status.append({"source": smap[k].label, "query": v, "ok": False, "count": 0, "message": str(exc)})
                except Exception as exc:  # noqa: BLE001 - eine defekte Quelle darf die Suche nicht abbrechen
                    status.append({"source": smap[k].label, "query": v, "ok": False, "count": 0, "message": f"Fehler: {exc}"})
        new = new_facts = 0
        for c in candidates:
            score, reasons = score_candidate(subject, subject["identifiers"], c)
            fp = hashlib.sha1(f"{c['source_key']}|{c.get('url') or c.get('title')}".encode(), usedforsecurity=False).hexdigest()
            data = {**c.get("data", {}), "host": c.get("host", ""), "_names": [n for n in c.get("names", []) if n][:8],
                    "_locations": [x for x in c.get("locations", []) if x][:8]}
            try:
                fid = self.db.insert("findings", {
                    "case_id": case_id, "entity_id": entity_id, "search_id": sid, "source": c["source"],
                    "category": c.get("category", ""), "title": str(c.get("title", ""))[:300], "url": safe_url(c.get("url", "")),
                    "snippet": c.get("snippet", ""), "query": c.get("query", ""), "data": data, "score": score,
                    "reasons": reasons, "fingerprint": fp, "status": "neu", "created_at": now_iso()})
                new += 1
            except Exception:  # noqa: BLE001 - Duplikat (bereits bekannter Treffer)
                continue
            new_facts += self._store_claims(case_id, fid, subject, smap[c["source_key"]], c)
        self.db.update("searches", sid, {"finished_at": now_iso(), "source_status": status, "result_count": new})
        ok = sum(1 for s in status if s["ok"])
        self.log(case_id, "Folgesuche ausgeführt" if pivot else "Suche ausgeführt",
                 (f"aus „{pivot['origin'].get('label', '')}“ ({pivot['kind']}: {pivot['value']}, Tiefe {pivot['depth']}) · " if pivot else "")
                 + f"{subject['label']}: {len(plan)} Abfragen über „{http.egress}“, {ok} erfolgreich, {new} neue Treffer"
                 + (f", {len(blocked)} durch OPSEC gesperrt" if blocked else ""))
        self.touch(case_id)
        return {"search_id": sid, "case": case["reference"], "queries": len(plan), "new_findings": new, "new_facts": new_facts, "egress": http.egress,
                "blocked": len(blocked),
                "total_candidates": len(candidates), "status": sorted(status, key=lambda s: (s["ok"], s["source"]))}

    def _store_claims(self, case_id: int, finding_id: int, subject: dict[str, Any], src: Source, cand: dict[str, Any]) -> int:
        n = 0
        ts = now_iso()
        for cl in cand.get("claims") or []:
            if not cl.get("object"):
                continue
            own = not cl.get("subject")
            s_label = subject["label"] if own else cl["subject"]
            attrs = cl.get("attrs") or {}
            self.db.insert("facts", {
                "case_id": case_id, "finding_id": finding_id, "subject_entity_id": subject["id"] if own else None,
                "subject_label": s_label, "subject_type": "person" if own else (cl.get("subject_type") or "sonstiges"),
                "predicate": cl["predicate"], "object_label": cl["object"], "object_type": cl.get("object_type") or "wert",
                "valid_from": cl.get("valid_from") or "", "valid_to": cl.get("valid_to") or "", "data": attrs,
                "source_key": src.key, "source_label": src.label, "source_url": safe_url(attrs.get("quelle_url") or cand.get("url", "")),
                "retrieved_at": ts, "status": "neu", "reliability": src.reliability,
                "norm_key": norm_key(s_label, cl["predicate"], cl["object"]), "created_at": ts})
            n += 1
        return n

    def list_facts(self, case_id: int, status: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM facts WHERE case_id = ?"
        params: list[Any] = [case_id]
        if status:
            sql += " AND status = ?"
            params.append(status)
        rows = self.db.all(sql + " ORDER BY subject_label, predicate, valid_from, id", params)
        for r in rows:
            meta = PREDICATES.get(r["predicate"], {})
            r["predicate_label"] = predicate_label(r["predicate"])
            r["category"] = meta.get("category", "Sonstiges")
        return rows

    # ------------------------------------------------------------------ Schritt 4: freigegebene KI-Zusammenfassung
    def approved_ai_summary(self, case_id: int) -> dict[str, Any] | None:
        from . import ai

        return ai.approved(self, case_id)

    # ------------------------------------------------------------------ Schritt 3: Berichtslayout
    BRANDING_KEYS = ("org_name", "footer", "disclaimer", "color")

    def branding(self) -> dict[str, Any]:
        raw = self._setting("branding")
        data = json.loads(raw) if raw else {}
        data["has_logo"] = self.branding_logo() is not None
        return data

    def save_branding(self, payload: dict[str, Any]) -> dict[str, Any]:
        data = {k: str(payload.get(k) or "").strip()[:1000] for k in self.BRANDING_KEYS}
        if data["color"] and not re.fullmatch(r"#?[0-9a-fA-F]{6}", data["color"]):
            raise Invalid("Farbe bitte als Hex-Wert angeben, z. B. #0F2A4A.")
        self._set_setting("branding", json.dumps(data, ensure_ascii=False))
        self.log(None, "Berichtslayout geändert", data["org_name"])
        return self.branding()

    def branding_logo(self) -> Path | None:
        folder = self.data_dir / "branding"
        for name in ("logo.png", "logo.jpg"):
            if (folder / name).exists():
                return folder / name
        return None

    def set_branding_logo(self, content: bytes | None) -> dict[str, Any]:
        folder = self.data_dir / "branding"
        folder.mkdir(parents=True, exist_ok=True)
        for name in ("logo.png", "logo.jpg"):
            (folder / name).unlink(missing_ok=True)
        if content:
            if len(content) > 2_000_000:
                raise Invalid("Logo größer als 2 MB.")
            clean, _ = strip_image_metadata(content)
            from io import BytesIO

            from PIL import Image
            img = Image.open(BytesIO(clean))
            img.thumbnail((1200, 400))
            buf = BytesIO()
            img.save(buf, "PNG")
            (folder / "logo.png").write_bytes(buf.getvalue())
        self.log(None, "Firmenlogo " + ("hinterlegt" if content else "entfernt"), "")
        return self.branding()

    # ------------------------------------------------------------------ Schritt 2: Kandidaten, Bewertung, Red Flags
    def candidates(self, case_id: int, entity_id: int, include_reviewed: bool = False) -> list[dict[str, Any]]:
        subject = self.get_entity(case_id, entity_id)
        findings = self.list_findings(case_id, None if include_reviewed else "neu", entity_id)
        return analysis.candidate_groups(findings, subject)

    def review_many(self, case_id: int, finding_ids: list[int], status: str, note: str = "") -> dict[str, Any]:
        if status not in {"bestätigt", "verworfen", "neu"}:
            raise Invalid("Ungültiger Status.")
        created: list[str] = []
        for fid in finding_ids:
            created += self.review_finding(case_id, int(fid), {"status": status, "note": note or "Gruppenprüfung"}).get("created", [])
        self.log(case_id, f"Kandidatengruppe {status}", f"{len(finding_ids)} Treffer" + (f" · {note}" if note else ""))
        return {"count": len(finding_ids), "created": sorted(set(created))}

    def redflag_config(self) -> dict[str, dict[str, Any]]:
        return analysis.rule_config(self._setting("redflag_rules"))

    def save_redflag_config(self, data: dict[str, Any]) -> dict[str, Any]:
        cfg = {}
        for key, val in data.items():
            if key not in analysis.RULES:
                raise Invalid(f"Unbekannte Regel: {key}")
            if val.get("severity") not in {"hoch", "mittel", "niedrig"}:
                raise Invalid("Schweregrad muss hoch, mittel oder niedrig sein.")
            cfg[key] = {"enabled": bool(val.get("enabled", True)), "severity": val["severity"]}
        self._set_setting("redflag_rules", json.dumps(cfg))
        self.log(None, "Red-Flag-Regeln geändert", ", ".join(f"{k}={'an' if v['enabled'] else 'aus'}/{v['severity']}" for k, v in cfg.items()))
        return self.redflag_config()

    def assessment(self, case_id: int) -> dict[str, Any]:
        facts = self.list_facts(case_id)
        profiles = {e["id"]: e for e in self.db.all("SELECT id, data FROM entities WHERE case_id = ? AND type = 'person'", (case_id,))}
        fams = self.evidence_families(case_id)
        res = analysis.assess(facts, profiles, origins=fams["url_family"])
        res["redflags"] = analysis.red_flags(res, self.redflag_config())
        res["stats"]["redflags"] = len(res["redflags"])
        from . import correlation

        res["correlations"] = correlation.evaluate(correlation.load_rules(self), facts)
        res["stats"]["correlations"] = len(res["correlations"])
        res["origins"] = {"documents": fams["documents"], "independent_origins": fams["independent_origins"], "duplicate_documents": fams["duplicate_documents"]}
        res["legend"] = {"reliability": analysis.RELIABILITY, "credibility": analysis.CREDIBILITY}
        return res

    def evidence_families(self, case_id: int, level: str = "normal") -> dict[str, Any]:
        """Quellfamilien der Belege eines Falls: „N Belege / M unabhängige Ursprünge“ (siehe lineage.py)."""
        from . import evidence as ev
        from . import lineage

        if level not in lineage.LEVELS:
            raise Invalid("Unbekannte Stufe (streng, normal, locker).")
        rows = self.db.all("SELECT id, kind, url, final_url, title, filename, retrieved_at, text_file FROM evidence WHERE case_id = ? ORDER BY id", (case_id,))
        docs = [{"id": r["id"], "title": r["title"] or r["filename"] or r["url"], "url": r["url"], "kind": r["kind"],
                 "first_seen": r["retrieved_at"], "text": ev.text_of(self, r)} for r in rows]
        res = lineage.source_families(docs, level)
        fam_of = lineage.origin_map(res)
        # Adresse → Familie: nur Familien mit mehreren Mitgliedern verändern die Zählung unabhängiger Quellen
        multi = {f["family"] for f in res["families"] if f["size"] > 1}
        res["url_family"] = {u: fam_of[r["id"]] for r in rows for u in (r["url"], r["final_url"]) if u and fam_of.get(r["id"]) in multi}
        for fam in res["families"]:
            for m in fam["members"]:
                m["label"] = f"B{m['id']:04d}"
        return res

    def network_analysis(self, case_id: int) -> dict[str, Any]:
        from . import network

        return network.analyse(self.graph(case_id))

    def update_fact(self, case_id: int, fact_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        fa = self.db.one("SELECT * FROM facts WHERE id = ? AND case_id = ?", (fact_id, case_id))
        if not fa:
            raise NotFound("Aussage nicht gefunden.")
        values: dict[str, Any] = {}
        user = current_user.get()
        if "status" in payload:
            if payload["status"] not in {"neu", "bestätigt", "verworfen"}:
                raise Invalid("Ungültiger Status.")
            values.update({"status": payload["status"], "reviewed_by": user["display_name"] if user else "System"})
        if "reliability" in payload:
            if payload["reliability"] not in analysis.RELIABILITY:
                raise Invalid("Verlässlichkeit muss A–F sein.")
            values["reliability"] = payload["reliability"]
        if "credibility" in payload:
            if int(payload["credibility"]) not in range(0, 7):
                raise Invalid("Glaubwürdigkeit muss 1–6 sein (0 = automatisch).")
            values["credibility"] = int(payload["credibility"])
        if "note" in payload:
            values["note"] = str(payload["note"])[:1000]
        if not values:
            raise Invalid("Keine Änderung.")
        self.db.update("facts", fact_id, values)
        created = self._promote_facts(case_id, fact_ids=[fact_id]) if values.get("status") == "bestätigt" else []
        self.log(case_id, "Aussage bewertet", f"{fa['subject_label']} – {predicate_label(fa['predicate'])} – {fa['object_label']}: "
                 + ", ".join(f"{k}={v}" for k, v in values.items() if k != "reviewed_by"))
        self.touch(case_id)
        return {**self.db.one("SELECT * FROM facts WHERE id = ?", (fact_id,)), "created": created}  # type: ignore[dict-item]

    def list_searches(self, case_id: int) -> list[dict[str, Any]]:
        return self.db.all("SELECT s.*, e.label AS entity_label FROM searches s LEFT JOIN entities e ON e.id = s.entity_id "
                           "WHERE s.case_id = ? ORDER BY s.id DESC", (case_id,))

    def list_findings(self, case_id: int, status: str | None = None, entity_id: int | None = None) -> list[dict[str, Any]]:
        sql = "SELECT f.*, e.label AS entity_label FROM findings f LEFT JOIN entities e ON e.id = f.entity_id WHERE f.case_id = ?"
        params: list[Any] = [case_id]
        if status:
            sql += " AND f.status = ?"
            params.append(status)
        if entity_id:
            sql += " AND f.entity_id = ?"
            params.append(entity_id)
        rows = self.db.all(sql + " ORDER BY CASE f.status WHEN 'neu' THEN 0 WHEN 'bestätigt' THEN 1 ELSE 2 END, f.score DESC, f.id DESC", params)
        facts: dict[int, list] = {}
        for fa in self.db.all("SELECT id, finding_id, subject_label, predicate, object_label, valid_from, valid_to, data, status FROM facts "
                              "WHERE case_id = ? AND finding_id IS NOT NULL ORDER BY id", (case_id,)):
            fa["predicate_label"] = predicate_label(fa["predicate"])
            facts.setdefault(fa["finding_id"], []).append(fa)
        ev = {r["finding_id"]: r["n"] for r in self.db.all("SELECT finding_id, COUNT(*) AS n FROM evidence WHERE case_id = ? AND finding_id IS NOT NULL "
                                                         "GROUP BY finding_id", (case_id,))}
        for r in rows:
            r["confidence"] = confidence_label(r["score"])
            r["facts"] = facts.get(r["id"], [])
            r["evidence_count"] = ev.get(r["id"], 0)
        return rows

    def add_manual_finding(self, case_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        entity_id = int(payload.get("entity_id") or 0) or None
        if entity_id:
            self._entity(case_id, entity_id)
        title = (payload.get("title") or "").strip()
        if not title:
            raise Invalid("Bitte einen Titel für die Erkenntnis angeben.")
        fid = self.db.insert("findings", {
            "case_id": case_id, "entity_id": entity_id, "source": payload.get("source") or "Manuelle Erfassung",
            "category": payload.get("category") or "Hinweis", "title": title, "url": safe_url(payload.get("url") or ""),
            "snippet": payload.get("snippet") or "", "data": {}, "score": int(payload.get("score") or 60),
            "reasons": ["Manuell durch Analyst erfasst"], "fingerprint": hashlib.sha1(f"manual|{title}|{now_iso()}".encode(), usedforsecurity=False).hexdigest(),
            "status": "bestätigt" if payload.get("confirmed") else "neu", "created_at": now_iso(),
            "reviewed_at": now_iso() if payload.get("confirmed") else None})
        self.log(case_id, "Erkenntnis manuell erfasst", title)
        return self.db.one("SELECT * FROM findings WHERE id = ?", (fid,))  # type: ignore[return-value]

    def review_finding(self, case_id: int, finding_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        f = self.db.one("SELECT * FROM findings WHERE id = ? AND case_id = ?", (finding_id, case_id))
        if not f:
            raise NotFound("Treffer nicht gefunden.")
        status = payload.get("status")
        if status not in {"neu", "bestätigt", "verworfen"}:
            raise Invalid("Status muss neu, bestätigt oder verworfen sein.")
        user = current_user.get()
        self.db.update("findings", finding_id, {"status": status, "review_note": (payload.get("note") or "").strip(),
                                                "reviewed_at": now_iso(), "reviewed_by": user["display_name"] if user else "System"})
        self.db.execute("UPDATE facts SET status = ?, reviewed_by = ? WHERE finding_id = ?",
                        (status, user["display_name"] if user else "System", finding_id))
        created: list[str] = []
        has_facts = bool(self.db.scalar("SELECT COUNT(*) AS n FROM facts WHERE finding_id = ?", (finding_id,)))
        if status == "bestätigt" and payload.get("add_to_graph", True) and f["entity_id"]:
            if has_facts:
                created = self._promote_facts(case_id, finding_id)
                if f["category"] == "Konto":
                    created += self._promote_finding(case_id, f)
            else:
                created = self._promote_finding(case_id, f)
        self.log(case_id, f"Treffer {status}", f"{f['title']} ({f['source']})" + (f" · Notiz: {payload.get('note')}" if payload.get("note") else ""))
        self.touch(case_id)
        out = self.db.one("SELECT * FROM findings WHERE id = ?", (finding_id,))
        out["created"] = created  # type: ignore[index]
        return out  # type: ignore[return-value]

    def _find_or_create(self, case_id: int, etype: str, label: str, data: dict[str, Any] | None = None) -> tuple[int, bool]:
        row = self.db.one("SELECT id FROM entities WHERE case_id = ? AND type = ? AND lower(label) = lower(?)", (case_id, etype, label))
        if row:
            return row["id"], False
        return self.db.insert("entities", {"case_id": case_id, "type": etype, "label": label, "data": data or {}, "created_at": now_iso()}), True

    def _link_once(self, case_id: int, s: int, t: int, relation: str, confidence: int, evidence: str) -> None:
        if self.db.one("SELECT id FROM links WHERE case_id = ? AND source_id = ? AND target_id = ? AND relation = ?", (case_id, s, t, relation)):
            return
        self.db.insert("links", {"case_id": case_id, "source_id": s, "target_id": t, "relation": relation,
                                 "confidence": confidence, "evidence": evidence, "created_at": now_iso()})

    def _promote_facts(self, case_id: int, finding_id: int | None = None, fact_ids: list[int] | None = None) -> list[str]:
        """Bestätigte Aussagen als Knoten und Kanten in den Graphen übernehmen (Beziehungen, nicht Einzelwerte)."""
        if fact_ids:
            rows = self.db.all(f"SELECT * FROM facts WHERE case_id = ? AND id IN ({', '.join('?' for _ in fact_ids)})", [case_id, *fact_ids])
        else:
            rows = self.db.all("SELECT * FROM facts WHERE case_id = ? AND finding_id = ?", (case_id, finding_id))
        created: list[str] = []
        for fa in rows:
            meta = PREDICATES.get(fa["predicate"], {})
            subj = fa["subject_entity_id"]
            if not subj:
                stype = GRAPH_TYPES.get(fa["subject_type"], "sonstiges")
                subj, new = self._find_or_create(case_id, stype, fa["subject_label"])
                if new:
                    created.append(fa["subject_label"])
            obj = fa["object_entity_id"]
            if fa["object_type"] in GRAPH_TYPES and not obj:
                obj, new = self._find_or_create(case_id, GRAPH_TYPES[fa["object_type"]], fa["object_label"])
                if new:
                    created.append(fa["object_label"])
            self.db.update("facts", fa["id"], {"subject_entity_id": subj, "object_entity_id": obj})
            if obj and obj != subj:
                role = (fa["data"] or {}).get("rolle")
                relation = meta.get("relation") or predicate_label(fa["predicate"])
                if role and fa["predicate"] in {"funktion_bei", "offshore_funktion"}:
                    relation = f"{relation} ({role})"[:60]
                period = " · ".join(x for x in [f"seit {fa['valid_from']}" if fa["valid_from"] else "", f"bis {fa['valid_to']}" if fa["valid_to"] else ""] if x)
                self._link_once(case_id, subj, obj, relation, RELIABILITY_CONFIDENCE.get(fa["reliability"] or "F", 50),
                                f"{fa['source_label']}: {fa['source_url'] or ''}" + (f" ({period})" if period else ""))
        return sorted(set(created))

    def _promote_finding(self, case_id: int, f: dict[str, Any]) -> list[str]:
        """Übernimmt einen bestätigten Treffer als Knoten/Kante in den Verbindungsgraphen."""
        person = f["entity_id"]
        data = f["data"] or {}
        conf = max(40, min(95, f["score"]))
        created: list[str] = []
        evidence = f"{f['source']}: {f['url'] or f['title']}"
        if f["category"] == "Konto" and data.get("plattform"):
            label = f"{data['plattform']}: {data.get('benutzername') or f['title']}"
            eid, new = self._find_or_create(case_id, "konto", label, {"url": f["url"], "plattform": data["plattform"]})
            self._link_once(case_id, person, eid, "besitzt Konto", conf, evidence)
            created.append(label)
            if data.get("benutzername"):
                self.add_identifier(case_id, person, {"kind": "username", "value": str(data["benutzername"]).split("@")[0], "verified": True}, log=False,
                                    source=f["source"], finding_id=f["id"])
            if f["url"]:
                self.add_identifier(case_id, person, {"kind": "url", "value": f["url"], "verified": True}, log=False, source=f["source"], finding_id=f["id"])
            if data.get("organisation"):
                oid, _ = self._find_or_create(case_id, "organisation", str(data["organisation"]).lstrip("@"))
                self._link_once(case_id, person, oid, "arbeitet bei", max(30, conf - 20), evidence)
                created.append(str(data["organisation"]))
        elif f["category"] == "Beruf/Bildung":
            for inst in (data.get("institutionen") or [])[:3]:
                oid, _ = self._find_or_create(case_id, "organisation", inst)
                self._link_once(case_id, person, oid, "arbeitet bei", conf, evidence)
                created.append(inst)
        elif f["category"] == "Ort" and data.get("lat") is not None:
            label = f["title"].removeprefix("Ort: ").split(",")[0]
            oid, _ = self._find_or_create(case_id, "ort", label, {"lat": data["lat"], "lon": data["lon"]})
            self._link_once(case_id, person, oid, "hält sich auf in", conf, evidence)
            created.append(label)
        else:
            label = f["title"][:80]
            did, _ = self._find_or_create(case_id, "dokument", label, {"url": f["url"]})
            self._link_once(case_id, person, did, "erwähnt in", conf, evidence)
            created.append(label)
        return created

    # ------------------------------------------------------------------ Verbindungen
    def create_link(self, case_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        s, t = int(payload.get("source_id") or 0), int(payload.get("target_id") or 0)
        a, b = self._entity(case_id, s), self._entity(case_id, t)
        if s == t:
            raise Invalid("Eine Verbindung braucht zwei verschiedene Einträge.")
        relation = (payload.get("relation") or "").strip() or "sonstige Verbindung"
        conf = int(payload.get("confidence") or 50)
        if not 0 <= conf <= 100:
            raise Invalid("Sicherheit muss zwischen 0 und 100 liegen.")
        lid = self.db.insert("links", {"case_id": case_id, "source_id": s, "target_id": t, "relation": relation, "confidence": conf,
                                       "evidence": payload.get("evidence") or "", "note": payload.get("note") or "", "created_at": now_iso()})
        self.log(case_id, "Verbindung angelegt", f"{a['label']} — {relation} → {b['label']} ({conf} %)")
        self.touch(case_id)
        return self.db.one("SELECT * FROM links WHERE id = ?", (lid,))  # type: ignore[return-value]

    def delete_link(self, case_id: int, link_id: int) -> None:
        row = self.db.one("SELECT * FROM links WHERE id = ? AND case_id = ?", (link_id, case_id))
        if not row:
            raise NotFound("Verbindung nicht gefunden.")
        self.db.execute("DELETE FROM links WHERE id = ?", (link_id,))
        self.log(case_id, "Verbindung gelöscht", f"#{link_id} {row['relation']}")

    def list_links(self, case_id: int) -> list[dict[str, Any]]:
        return self.db.all("""SELECT l.*, a.label AS source_label, a.type AS source_type, b.label AS target_label, b.type AS target_type
                              FROM links l JOIN entities a ON a.id = l.source_id JOIN entities b ON b.id = l.target_id
                              WHERE l.case_id = ? ORDER BY l.id""", (case_id,))

    def graph(self, case_id: int, min_confidence: int = 0) -> dict[str, Any]:
        self.get_case(case_id)
        ents = self.db.all("SELECT id, type, label, is_subject, data, photo FROM entities WHERE case_id = ?", (case_id,))
        links = [l for l in self.list_links(case_id) if l["confidence"] >= min_confidence]
        adj = g.adjacency([e["id"] for e in ents], links)
        # Gleiche Verfahren wie die Netzwerkanalyse (und die EagleEye-Fallakte): gewichtet nach Konfidenz.
        weighted = [(l["source_id"], l["target_id"], l["confidence"] / 100) for l in links]
        ids = [e["id"] for e in ents]
        bc = {k: round(v, 4) for k, v in g.weighted_betweenness(ids, weighted).items()}
        groups = {n: i for i, members in enumerate(g.louvain(ids, weighted)) for n in members}
        nodes = [{"id": e["id"], "label": e["label"], "type": e["type"], "type_label": ENTITY_TYPES.get(e["type"], e["type"]),
                  "subject": bool(e["is_subject"]), "degree": len(adj[e["id"]]), "betweenness": bc.get(e["id"], 0.0),
                  "group": groups.get(e["id"], 0), "has_photo": bool(e["photo"]),
                  "lat": (e["data"] or {}).get("lat"), "lon": (e["data"] or {}).get("lon")} for e in ents]
        edges = [{"id": l["id"], "source": l["source_id"], "target": l["target_id"], "relation": l["relation"],
                  "confidence": l["confidence"], "evidence": l["evidence"], "note": l["note"]} for l in links]
        key = sorted(nodes, key=lambda n: (-n["betweenness"], -n["degree"]))[:5]
        return {"nodes": nodes, "edges": edges,
                "key_nodes": [{"id": n["id"], "label": n["label"], "degree": n["degree"], "betweenness": n["betweenness"]} for n in key if n["degree"]],
                "group_count": len(set(groups.values())) if groups else 0}

    def find_paths(self, case_id: int, a: int, b: int, max_len: int = 5) -> dict[str, Any]:
        self._entity(case_id, a)
        self._entity(case_id, b)
        ents = {e["id"]: e for e in self.db.all("SELECT id, label, type FROM entities WHERE case_id = ?", (case_id,))}
        links = self.list_links(case_id)
        adj = g.adjacency(ents, links)
        edge_by_pair: dict[frozenset, dict] = {}
        for l in links:
            k = frozenset((l["source_id"], l["target_id"]))
            if k not in edge_by_pair or l["confidence"] > edge_by_pair[k]["confidence"]:
                edge_by_pair[k] = l
        paths = g.simple_paths(adj, a, b, max_len=max_len, limit=12)
        shortest = g.shortest_paths(adj, a, b)
        out = []
        for p in paths:
            steps = []
            conf = 1.0
            for x, y in zip(p, p[1:]):
                l = edge_by_pair[frozenset((x, y))]
                conf *= l["confidence"] / 100
                steps.append({"from": ents[x]["label"], "to": ents[y]["label"], "relation": l["relation"], "confidence": l["confidence"], "link_id": l["id"]})
            out.append({"nodes": p, "labels": [ents[n]["label"] for n in p], "length": len(p) - 1,
                        "combined_confidence": round(conf * 100), "steps": steps})
        out.sort(key=lambda x: (x["length"], -x["combined_confidence"]))
        common = sorted(adj.get(a, set()) & adj.get(b, set()))
        self.log(case_id, "Verbindungssuche", f"{ents[a]['label']} ↔ {ents[b]['label']}: {len(out)} Pfade")
        return {"paths": out, "shortest_length": (len(shortest[0]) - 1) if shortest else None,
                "common_neighbours": [{"id": c, "label": ents[c]["label"], "type": ents[c]["type"]} for c in common]}

    def suggestions(self, case_id: int) -> list[dict[str, Any]]:
        """Vorschläge für noch nicht erfasste Verbindungen (müssen geprüft werden)."""
        ents = {e["id"]: e for e in self.db.all("SELECT id, label, type FROM entities WHERE case_id = ?", (case_id,))}
        linked = {frozenset((l["source_id"], l["target_id"])) for l in self.list_links(case_id)}
        out: list[dict[str, Any]] = []
        seen: set[frozenset] = set()

        def add(a: int, b: int, reason: str, relation: str, conf: int) -> None:
            k = frozenset((a, b))
            if a == b or k in linked or k in seen or a not in ents or b not in ents:   # nie Einträge anderer Fälle vorschlagen
                return
            seen.add(k)
            out.append({"source_id": a, "target_id": b, "source_label": ents[a]["label"], "target_label": ents[b]["label"],
                        "reason": reason, "relation": relation, "confidence": conf})

        rows = self.db.all("""SELECT a.entity_id AS a, b.entity_id AS b, a.kind, a.value FROM identifiers a
                              JOIN identifiers b ON a.normalized = b.normalized AND a.kind = b.kind AND a.entity_id < b.entity_id
                              WHERE a.case_id = ? AND b.case_id = ? AND a.kind != 'name'""", (case_id, case_id))
        for r in rows:
            kind = IDENTIFIER_KINDS.get(r["kind"], r["kind"])
            rel = "wohnt in" if r["kind"] == "location" else "identisch mit (vermutet)" if r["kind"] in {"email", "phone", "username"} else "Kontakt mit"
            add(r["a"], r["b"], f"Gemeinsamer Identifikator ({kind}): {r['value']}", rel, 60 if r["kind"] in {"email", "phone"} else 40)
        names = self.db.all("SELECT a.entity_id AS a, b.entity_id AS b, a.value FROM identifiers a JOIN identifiers b "
                            "ON a.normalized = b.normalized AND a.kind IN ('name','alias') AND b.kind IN ('name','alias') AND a.entity_id < b.entity_id "
                            "WHERE a.case_id = ? AND b.case_id = ?", (case_id, case_id))   # beide Seiten auf den Fall begrenzen
        for r in names:
            add(r["a"], r["b"], f"Gleicher Name „{r['value']}“ – möglicherweise dieselbe Person (Dublette?)", "identisch mit (vermutet)", 30)
        # Begründeter Namensabgleich über Schreibweisen und Schriften (aus Build 492) – nur Prüfvorschlag, nie Zusammenführung
        from .namematch import is_candidate

        for etype in ("person", "organisation"):
            same = sorted((e for e in ents.values() if e["type"] == etype), key=lambda e: e["id"])[:300]
            for i, ea in enumerate(same):
                for eb in same[i + 1:]:
                    hit, score, reason = is_candidate(ea["label"], eb["label"])
                    if hit:
                        add(ea["id"], eb["id"], f"Mögliche Dublette ({round(score * 100)} %): {reason}", "identisch mit (vermutet)", 35)
        persons = [e for e in ents.values() if e["type"] == "person"]
        for f in self.db.all("SELECT entity_id, title, snippet, url FROM findings WHERE case_id = ? AND status = 'bestätigt'", (case_id,)):
            text = fold(f"{f['title']} {f['snippet']}")
            for p in persons:
                if p["id"] != f["entity_id"] and f["entity_id"] in ents and len(p["label"]) > 4 and fold(p["label"]) in text:
                    add(f["entity_id"], p["id"], f"Gemeinsame Erwähnung in bestätigter Quelle: {f['title'][:80]}", "Kontakt mit", 35)
        evs = self.db.all("SELECT entity_id, location FROM events WHERE case_id = ? AND entity_id IS NOT NULL AND location != ''", (case_id,))
        by_loc: dict[str, set[int]] = {}
        for ev in evs:
            by_loc.setdefault(fold(ev["location"].split(",")[0]), set()).add(ev["entity_id"])
        for loc, ids in by_loc.items():
            ids_l = sorted(i for i in ids if i in ents)
            for i, a in enumerate(ids_l):
                for b in ids_l[i + 1:]:
                    add(a, b, f"Beide in der Zeitleiste am selben Ort: {loc.title()}", "Kontakt mit", 30)
        adj = g.adjacency(ents, self.list_links(case_id))
        for a in persons:
            for b in persons:
                if a["id"] < b["id"]:
                    common = adj[a["id"]] & adj[b["id"]]
                    if len(common) >= 2:
                        add(a["id"], b["id"], f"{len(common)} gemeinsame Verbindungen: " + ", ".join(ents[c]["label"] for c in list(common)[:3]), "Kontakt mit", 45)
        return sorted(out, key=lambda s: -s["confidence"])

    # ------------------------------------------------------------------ Zeitleiste
    def create_event(self, case_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        self.get_case(case_id)
        when = (payload.get("occurred_at") or "").strip()
        if not when:
            raise Invalid("Bitte Datum/Uhrzeit angeben.")
        entity_id = int(payload.get("entity_id") or 0) or None
        if entity_id:
            self._entity(case_id, entity_id)
        lat, lon = payload.get("lat"), payload.get("lon")
        location = (payload.get("location") or "").strip()
        if location and (lat in (None, "") or lon in (None, "")):
            coords = self._geocode(self.get_case(case_id), location)
            lat, lon = coords if coords else (None, None)
        eid = self.db.insert("events", {
            "case_id": case_id, "entity_id": entity_id, "occurred_at": when, "kind": payload.get("kind") or "Ereignis",
            "location": location, "lat": float(lat) if lat not in (None, "") else None, "lon": float(lon) if lon not in (None, "") else None,
            "description": payload.get("description") or "", "source": payload.get("source") or "",
            "reliability": payload.get("reliability") or "ungeprüft", "created_at": now_iso()})
        self.log(case_id, "Zeitleiste ergänzt", f"{when} {payload.get('kind')}: {location}")
        self.touch(case_id)
        return self.db.one("SELECT * FROM events WHERE id = ?", (eid,))  # type: ignore[return-value]

    def list_events(self, case_id: int) -> list[dict[str, Any]]:
        return self.db.all("SELECT ev.*, e.label AS entity_label FROM events ev LEFT JOIN entities e ON e.id = ev.entity_id "
                           "WHERE ev.case_id = ? ORDER BY ev.occurred_at, ev.id", (case_id,))

    def delete_event(self, case_id: int, event_id: int) -> None:
        if not self.db.execute("DELETE FROM events WHERE id = ? AND case_id = ?", (event_id, case_id)):
            raise NotFound("Ereignis nicht gefunden.")
        self.log(case_id, "Zeitleisteneintrag gelöscht", f"#{event_id}")

    # ------------------------------------------------------------------ Vermisstenmodul
    def risk_assessment(self, person: dict[str, Any]) -> dict[str, Any]:
        data = person.get("data") or {}
        flags = set(data.get("risiko") or [])
        age = _age(data.get("geburtsdatum", ""))
        if age is not None:
            if age < 14:
                flags.add("kind")
            elif age < 18:
                flags.add("jugendlich")
            elif age > 75:
                flags.add("senior")
        points = sum(RISK_FACTORS[f][1] for f in flags if f in RISK_FACTORS)
        level = "hoch" if points >= 6 else "erhöht" if points >= 3 else "normal"
        advice = {
            "hoch": "Akute Gefahr möglich: sofort Polizei (110) informieren bzw. Kontakt zur zuständigen Dienststelle halten.",
            "erhöht": "Erhöhtes Risiko: Polizei einbinden, Suchmaßnahmen priorisieren und eng dokumentieren.",
            "normal": "Keine besonderen Risikofaktoren erfasst – Einschätzung regelmäßig überprüfen.",
        }[level]
        return {"age": age, "points": points, "level": level, "advice": advice,
                "factors": [{"key": f, "label": RISK_FACTORS[f][0], "weight": RISK_FACTORS[f][1]} for f in sorted(flags) if f in RISK_FACTORS]}

    def generate_tasks(self, case_id: int) -> list[dict[str, Any]]:
        case = self.get_case(case_id)
        existing = {t["title"] for t in self.db.all("SELECT title FROM tasks WHERE case_id = ?", (case_id,))}
        if case["case_type"] == "vermisst":
            template = [
                ("Vermisstenanzeige bei der Polizei sicherstellen und Aktenzeichen notieren", "hoch"),
                ("Letzte Sichtung exakt erfassen (Zeit, Ort, Kleidung, Begleitung)", "hoch"),
                ("Aktuelles Foto beschaffen und im Profil hinterlegen", "hoch"),
                ("Engste Kontaktpersonen befragen (Familie, Freunde, Partner, Arbeit/Schule)", "hoch"),
                ("Krankenhäuser und Notaufnahmen im Umkreis abfragen", "hoch"),
                ("Letzte Online-Aktivität in sozialen Netzwerken prüfen", "normal"),
                ("Bekannte Anlaufpunkte und Lieblingsorte aufsuchen/abklären", "normal"),
                ("Bahnhöfe, ÖPNV, Taxiunternehmen als Bewegungsoptionen prüfen", "normal"),
                ("Hinweise auf mögliche Videoaufnahmen sammeln (Sicherung nur durch Polizei)", "normal"),
                ("Suchplakat erstellen (Export) und – in Abstimmung mit der Polizei – verbreiten", "normal"),
                ("Notunterkünfte, Beratungsstellen und Hilfseinrichtungen informieren", "normal"),
                ("Zeitleiste fortlaufend pflegen und Hinweise bewerten", "normal"),
            ]
        elif case["case_type"] == "investigativ":
            template = [
                ("Recherchehypothese und Leitfragen schriftlich festhalten", "hoch"),
                ("Quellenschutz klären: Fall als vertraulich markieren, Kontaktwege zu Hinweisgebenden absichern", "hoch"),
                ("Akteure, Organisationen und Identifikatoren vollständig erfassen", "hoch"),
                ("Automatische Quellensuche ausführen und Treffer einzeln prüfen", "hoch"),
                ("Register prüfen: Handelsregister, Beteiligungen (North Data), Grundbuch-/Gerichtsauskünfte soweit zulässig", "normal"),
                ("Belege sichern (Archivkopie/Screenshot mit Datum) bevor Inhalte verschwinden", "hoch"),
                ("Verbindungen im Graphen modellieren, Pfade zwischen Schlüsselakteuren prüfen", "normal"),
                ("Gegenrecherche: entlastende Informationen und alternative Erklärungen suchen", "hoch"),
                ("Jede Kernaussage mit mindestens zwei unabhängigen Quellen belegen", "hoch"),
                ("Betroffene vor Veröffentlichung mit konkreten Vorwürfen konfrontieren, Frist und Antwort dokumentieren", "hoch"),
                ("Vier-Augen-Prüfung (Prüfperson zuweisen, Status „zur Prüfung“)", "normal"),
                ("Recherchedossier exportieren; personenbezogene Daten nach Abschluss löschen bzw. minimieren", "normal"),
            ]
        else:
            template = [
                ("Zweck und Rechtsgrundlage der Recherche dokumentieren und prüfen", "hoch"),
                ("Bekannte Identifikatoren erfassen (Namen, Aliasse, Benutzernamen, E-Mail, Telefon, Orte)", "hoch"),
                ("Automatische Quellensuche ausführen und Treffer einzeln prüfen", "hoch"),
                ("Manuelle Recherchelinks (Suchmaschinen, Netzwerke, Register) abarbeiten", "normal"),
                ("Bestätigte Konten auf weitere Verknüpfungen (Freunde, Arbeitgeber, Orte) prüfen", "normal"),
                ("Verbindungen im Graphen modellieren und Schlüsselpersonen identifizieren", "normal"),
                ("Widersprüche und offene Fragen dokumentieren", "normal"),
                ("Dossier exportieren und Ergebnisse vier-Augen-prüfen lassen", "normal"),
            ]
        made = []
        for title, prio in template:
            if title not in existing:
                made.append(self.db.insert("tasks", {"case_id": case_id, "title": title, "priority": prio, "origin": "Leitfaden", "created_at": now_iso()}))
        if made:
            self.log(case_id, "Leitfaden-Aufgaben erzeugt", f"{len(made)} Aufgaben")
        return self.list_tasks(case_id)

    def list_tasks(self, case_id: int) -> list[dict[str, Any]]:
        return self.db.all("SELECT * FROM tasks WHERE case_id = ? ORDER BY done, CASE priority WHEN 'hoch' THEN 0 ELSE 1 END, id", (case_id,))

    def create_task(self, case_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        self.get_case(case_id)
        title = (payload.get("title") or "").strip()
        if not title:
            raise Invalid("Bitte eine Aufgabe eingeben.")
        tid = self.db.insert("tasks", {"case_id": case_id, "title": title, "detail": payload.get("detail") or "",
                                       "priority": payload.get("priority") or "normal", "created_at": now_iso()})
        return self.db.one("SELECT * FROM tasks WHERE id = ?", (tid,))  # type: ignore[return-value]

    def update_task(self, case_id: int, task_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        t = self.db.one("SELECT * FROM tasks WHERE id = ? AND case_id = ?", (task_id, case_id))
        if not t:
            raise NotFound("Aufgabe nicht gefunden.")
        values = {}
        if "done" in payload:
            values["done"] = 1 if payload["done"] else 0
        for k in ("title", "detail", "priority"):
            if payload.get(k):
                values[k] = payload[k]
        self.db.update("tasks", task_id, values)
        if "done" in values:
            self.log(case_id, "Aufgabe erledigt" if values["done"] else "Aufgabe wieder geöffnet", t["title"])
        return self.db.one("SELECT * FROM tasks WHERE id = ?", (task_id,))  # type: ignore[return-value]

    def delete_task(self, case_id: int, task_id: int) -> None:
        self.db.execute("DELETE FROM tasks WHERE id = ? AND case_id = ?", (task_id, case_id))

    # ------------------------------------------------------------------ Übersicht
    def subject(self, case_id: int) -> dict[str, Any] | None:
        row = self.db.one("SELECT id FROM entities WHERE case_id = ? AND is_subject = 1 ORDER BY id LIMIT 1", (case_id,))
        if not row:
            row = self.db.one("SELECT id FROM entities WHERE case_id = ? AND type = 'person' ORDER BY id LIMIT 1", (case_id,))
        return self.get_entity(case_id, row["id"]) if row else None

    def overview(self, case_id: int) -> dict[str, Any]:
        case = self.get_case(case_id)
        subj = self.subject(case_id)
        q = [("entities", "SELECT COUNT(*) FROM entities WHERE case_id = ?"),
             ("persons", "SELECT COUNT(*) FROM entities WHERE case_id = ? AND type = 'person'"),
             ("identifiers", "SELECT COUNT(*) FROM identifiers WHERE case_id = ?"),
             ("searches", "SELECT COUNT(*) FROM searches WHERE case_id = ?"),
             ("open_findings", "SELECT COUNT(*) FROM findings WHERE case_id = ? AND status = 'neu'"),
             ("confirmed", "SELECT COUNT(*) FROM findings WHERE case_id = ? AND status = 'bestätigt'"),
             ("rejected", "SELECT COUNT(*) FROM findings WHERE case_id = ? AND status = 'verworfen'"),
             ("links", "SELECT COUNT(*) FROM links WHERE case_id = ?"),
             ("events", "SELECT COUNT(*) FROM events WHERE case_id = ?"),
             ("open_tasks", "SELECT COUNT(*) FROM tasks WHERE case_id = ? AND done = 0"),
             ("exports", "SELECT COUNT(*) FROM audit WHERE case_id = ? AND action = 'Dossier exportiert'")]
        counts = self.db.one("SELECT " + ", ".join(f"({sql}) AS {name}" for name, sql in q), [case_id] * len(q)) or {}
        steps = [
            {"key": "fall", "label": "Fall mit Zweck & Rechtsgrundlage angelegt", "done": True, "tab": "overview"},
            {"key": "person", "label": "Zielperson erfasst", "done": bool(subj), "tab": "persons"},
            {"key": "ident", "label": "Mindestens 2 Identifikatoren (z. B. Benutzername, E-Mail, Ort)",
             "done": bool(subj) and len(subj["identifiers"]) >= 2, "tab": "persons"},
            {"key": "search", "label": "Quellensuche ausgeführt", "done": counts["searches"] > 0, "tab": "search"},
            {"key": "review", "label": "Treffer geprüft (bestätigt/verworfen)",
             "done": counts["searches"] > 0 and counts["open_findings"] == 0 and (counts["confirmed"] + counts["rejected"]) > 0, "tab": "search"},
            {"key": "links", "label": "Verbindungen erfasst", "done": counts["links"] > 0, "tab": "graph"},
            {"key": "dossier", "label": "Dossier als Word-Dokument exportiert", "done": counts["exports"] > 0, "tab": "dossier"},
        ]
        if case["case_type"] == "vermisst":
            steps.insert(3, {"key": "timeline", "label": "Letzte Sichtung in der Zeitleiste erfasst", "done": counts["events"] > 0, "tab": "timeline"})
        nxt = next((s for s in steps if not s["done"]), None)
        user = current_user.get()
        perms = sorted(self.permissions(case, user))
        return {"case": case, "subject": subj, "counts": counts, "steps": steps, "next_step": nxt, "permissions": perms,
                "team": self.case_team(case), "my_role": self.member_role(case, user) if user else None,
                "progress": round(100 * sum(s["done"] for s in steps) / len(steps)),
                "recent": self.db.all("SELECT * FROM audit WHERE case_id = ? ORDER BY id DESC LIMIT 8", (case_id,))}

    def audit(self, case_id: int) -> list[dict[str, Any]]:
        return self.db.all("SELECT * FROM audit WHERE case_id = ? ORDER BY id DESC", (case_id,))

    def links_for(self, case_id: int, entity_id: int) -> list[dict[str, Any]]:
        idents = self.db.all("SELECT * FROM identifiers WHERE entity_id = ? AND case_id = ?", (entity_id, case_id))
        e = self._entity(case_id, entity_id)
        case = self.get_case(case_id)
        return research_links(e, idents, missing=case["case_type"] == "vermisst")
