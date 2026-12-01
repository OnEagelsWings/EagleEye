"""Benutzernamen-Suche über viele Plattformen (Tiefenpaket A1).

Die Plattformliste stammt aus dem Projekt Maigret (MIT-Lizenz, siehe ``data/MAIGRET-LICENSE.txt``) und wird
hier nicht ungeprüft übernommen: ``tools/username_sites.py`` prüft auf einem GitHub-Rechner jede Plattform mit
einem bekannten Konto (muss gefunden werden) und zwei sicher freien Namen (dürfen nicht gefunden werden).
Nur Plattformen, die alle drei Proben bestehen, stehen in ``data/username_sites.json``.

Bewusst ausgeschlossen sind Plattformen, deren bloße Mitgliedschaft besondere Kategorien personenbezogener
Daten nach Art. 9 DSGVO verrät (Sexualleben, Gesundheit, Religion), sowie Plattformen, die nur mit
Browser-Nachahmung, Anmeldung oder POST-Anfragen prüfbar sind.

Ergebnis je Plattform: ``gefunden``, ``nicht vorhanden`` oder ``nicht prüfbar`` (Sperre, Captcha, Zeitlimit).
„Nicht prüfbar“ ist nie „nicht vorhanden“. Ein gefundener Name ist ein Kandidat, keine Identität.
"""
from __future__ import annotations

import json
import re
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote, urlsplit

DATA = Path(__file__).resolve().parent / "data" / "username_sites.json"
#: Plattform-Kategorien, die nach Art. 9 DSGVO sensibel sind – nie in der Liste
SENSITIVE_TAGS = frozenset({"porn", "erotic", "webcam", "dating", "religion", "medicine", "psychology"})
#: Allgemeine Kennzeichen von Sperr- und Prüfseiten (aus Maigret ``errors.py``): Seite sagt nichts über das Konto
BLOCK_MARKERS = {
    "<title>Attention Required! | Cloudflare</title>": "Captcha (Cloudflare)",
    "<title>Just a moment": "Browserprüfung (Cloudflare)",
    "Please stand by, while we are checking your browser": "Browserprüfung (Cloudflare)",
    "Checking your browser before accessing": "Browserprüfung (Cloudflare)",
    "This website is using a security service to protect itself from online attacks.": "Zugriffssperre (Cloudflare)",
    "/cdn-cgi/challenge-platform/": "Browserprüfung (Cloudflare)",
    "DDoS Protection by</font> Blazingfast.io": "Browserprüfung (Blazingfast)",
    "<title>Доступ ограничен</title>": "Sperre durch Netzbetreiber",
    "captcha-delivery.com": "Captcha (DataDome)",
    "Pardon Our Interruption": "Bot-Sperre (Imperva)",
}
FOUND, ABSENT, UNKNOWN, SKIPPED = "gefunden", "nicht vorhanden", "nicht prüfbar", "nicht anwendbar"
USERNAME_RE = re.compile(r"[A-Za-z0-9._-]{2,40}")


@lru_cache(maxsize=1)
def catalog() -> dict[str, Any]:
    """Die kalibrierte Plattformliste (einmal geladen)."""
    data = json.loads(DATA.read_text(encoding="utf-8"))
    data["sites"] = [s for s in data.get("sites", []) if not SENSITIVE_TAGS & set(s.get("tags", []))]
    return data


def sites() -> list[dict[str, Any]]:
    return catalog()["sites"]


def hosts(site_list: list[dict[str, Any]] | None = None) -> tuple[str, ...]:
    out = set()
    for s in site_list if site_list is not None else sites():
        for key in ("url", "probe"):
            if s.get(key):
                out.add(urlsplit(s[key].replace("{u}", "x")).hostname or "")
    return tuple(sorted(h for h in out if h))


def urls(site: dict[str, Any], user: str) -> tuple[str, str]:
    """(Prüfadresse, Profiladresse) für einen Benutzernamen."""
    profile = site["url"].replace("{u}", quote(user, safe=""))
    probe = site["probe"].replace("{u}", quote(user, safe="")) if site.get("probe") else profile
    return probe, profile


def _same_page(a: str, b: str) -> bool:
    pa, pb = urlsplit(a), urlsplit(b)
    return ((pa.hostname or "").removeprefix("www.") == (pb.hostname or "").removeprefix("www.")
            and pa.path.rstrip("/").casefold() == pb.path.rstrip("/").casefold())


def verdict(site: dict[str, Any], status: int, requested: str, final: str, text: str) -> tuple[str, str]:
    """Bewertet eine Antwort nach der Prüfregel der Plattform (Maigret: status_code, message, response_url)."""
    for flag, reason in (site.get("errors") or {}).items():
        if flag in text:
            return UNKNOWN, reason
    for flag, reason in BLOCK_MARKERS.items():
        if flag in text:
            return UNKNOWN, reason
    if status == 403 and not site.get("ignore403"):
        return UNKNOWN, "Zugriff verweigert (HTTP 403)"
    if status in (401, 407):
        return UNKNOWN, f"Anmeldung verlangt (HTTP {status})"
    if status == 429:
        return UNKNOWN, "Abfragelimit (HTTP 429)"
    if status >= 500 or status == 999 or status <= 0:
        return UNKNOWN, f"Plattform antwortet nicht regulär (HTTP {status})"
    ok = 200 <= status < 300
    present = site.get("present") or []
    found_marker = not present or any(p in text for p in present)
    check = site["check"]
    if check == "status":
        return (FOUND, "") if ok else (ABSENT, "")
    if check == "message":
        absent = any(a in text for a in site.get("absent") or [])
        return (FOUND, "") if ok and found_marker and not absent else (ABSENT, "")
    if check == "redirect":
        # Maigret prüft hier ohne Weiterleitung: Jede Umleitung bedeutet „kein Konto“.
        return (FOUND, "") if ok and found_marker and _same_page(requested, final) else (ABSENT, "")
    return UNKNOWN, f"unbekannte Prüfregel {check}"


Getter = Callable[[str, dict[str, str]], Any]


def check(site: dict[str, Any], user: str, get: Getter) -> tuple[str, str, str]:
    """(Ergebnis, Grund, Profiladresse) für eine Plattform."""
    regex = site.get("regex")
    if regex and not re.search(regex, user):
        return SKIPPED, "Benutzername hat auf dieser Plattform ein anderes Format", ""
    probe, profile = urls(site, user)
    try:
        resp = get(probe, dict(site.get("headers") or {}))
    except Exception as exc:  # noqa: BLE001 - Netzfehler einer Plattform heißt „nicht prüfbar“, nie „nicht vorhanden“
        return UNKNOWN, f"nicht erreichbar ({str(exc)[:80]})", profile
    text = resp.body.decode(site.get("encoding") or "utf-8", "replace") if resp.body else ""
    result, reason = verdict(site, int(resp.status), probe, resp.url or probe, text)
    return result, reason, profile


def sweep(user: str, get: Getter, site_list: list[dict[str, Any]] | None = None, workers: int = 24,
          deadline: float = 100.0) -> dict[str, Any]:
    """Prüft alle Plattformen parallel; nach ``deadline`` Sekunden zählen offene Plattformen als „nicht prüfbar“."""
    user = user.strip().lstrip("@")
    if not USERNAME_RE.fullmatch(user):
        raise ValueError("Ungültiger Benutzername (erlaubt: Buchstaben, Ziffern, . _ -; 2–40 Zeichen)")
    todo = list(site_list if site_list is not None else sites())
    results: dict[str, dict[str, Any]] = {}
    lock = threading.Lock()
    pool = ThreadPoolExecutor(max_workers=max(1, workers))
    try:
        futures = {pool.submit(check, s, user, get): s for s in todo}
        end = time.monotonic() + deadline
        pending = set(futures)
        while pending and time.monotonic() < end:
            done, pending = wait(pending, timeout=max(0.0, end - time.monotonic()), return_when=FIRST_COMPLETED)
            for fut in done:
                s = futures[fut]
                result, reason, profile = fut.result()
                with lock:
                    results[s["name"]] = {"name": s["name"], "result": result, "reason": reason, "url": profile,
                                          "tags": s.get("tags", []), "rank": s.get("rank", 0)}
        for fut in pending:
            fut.cancel()
            s = futures[fut]
            results[s["name"]] = {"name": s["name"], "result": UNKNOWN, "reason": "Zeitlimit der Suche erreicht",
                                  "url": urls(s, user)[1], "tags": s.get("tags", []), "rank": s.get("rank", 0)}
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    rows = sorted(results.values(), key=lambda r: (r["rank"] or 10**9, r["name"].casefold()))
    count = {k: sum(1 for r in rows if r["result"] == k) for k in (FOUND, ABSENT, UNKNOWN, SKIPPED)}
    return {"user": user, "checked": len(rows), "count": count, "found": [r for r in rows if r["result"] == FOUND],
            "unknown": [r for r in rows if r["result"] == UNKNOWN], "rows": rows}
