"""Stillgelegte Seiten und Schnittstellen (Bewertung: docs/verschlankung/VERSTECKTE_SEITEN_BEWERTUNG.md).

Alle 16 alten Seiten: die 14 bewerteten und die zwei, deren Aufgabe neue Module übernommen haben (5 → TED, 8 → Darknet).

Die alten Seiten aus Build 364 bis 378 waren nur per direkter Adresse erreichbar und werden im Büro nicht
gebraucht; jede hat einen Nachfolger im Menü. Sie stecken in historischen Programmschichten, die aufeinander
aufbauen (dieselbe Adresse ist dort teils mehrfach neu definiert). Damit keine dieser Schichten sie wieder
einführt, nimmt die oberste Schicht sie hier zentral heraus. Danach antwortet jede dieser Adressen mit 404.

Die Dienste dahinter bleiben vorerst bestehen, weil spätere Bausteine sie mitbenutzen (z. B. der Fallablauf
aus Build 374 für Dossier und Prüfungen). Sie fallen mit der Entfernung der historischen Schichten weg.
"""
from __future__ import annotations

from fastapi import FastAPI

C = "/cases/{case_id}"
A = "/api/cases/{case_id}"

#: (Seite laut Bewertung, Methode, Adresse)
RETIRED: tuple[tuple[str, str, str], ...] = (
    # 1 Alte Fallansicht (364) samt ihrer Formularziele und ihres Skripts
    ("1", "GET", C), ("1", "GET", C + "/search"), ("1", "POST", C + "/search/local"), ("1", "GET", "/assets/build364.js"),
    ("1", "POST", C + "/ai/wave/evaluate"), ("1", "POST", C + "/images"), ("1", "POST", C + "/objects/text"),
    ("1", "POST", C + "/crawler/source"), ("1", "POST", C + "/connectors/official"), ("1", "POST", C + "/crawler/{source_id}/review"),
    ("1", "POST", C + "/capsules/clearnet"), ("1", "POST", "/capsules/{search_run_id}/preflight"),
    ("1", "POST", "/capsules/{search_run_id}/close"), ("1", "POST", C + "/darknet/source"),
    ("1", "POST", C + "/darknet/source/{source_id}/approve"), ("1", "POST", C + "/darknet/research"),
    # 2 KI-Ermittlungsbriefing (364)
    ("2", "GET", C + "/ai/briefing"), ("2", "POST", C + "/ai/intake"), ("2", "POST", C + "/ai/go"), ("2", "POST", C + "/ai/tick"),
    # 3 Operations (365)
    ("3", "GET", C + "/operations"), *(("3", "GET", A + "/operations/" + p) for p in ("metrics", "workers", "trace", "incidents", "readiness")),
    # 4 Corporate Live Data (366)
    ("4", "GET", C + "/corporate"), ("4", "GET", "/api/build366/corporate/connectors"), ("4", "POST", A + "/corporate/prepare"),
    ("4", "POST", A + "/corporate/{source_id}/enqueue"), ("4", "GET", A + "/corporate/receipts"), ("4", "GET", A + "/corporate/summary"),
    # 5 Procurement / Public Money (367) – ersetzt durch EU-Ausschreibungen (TED) im Menü
    ("5", "GET", C + "/public-money"), ("5", "GET", "/api/build367/public-money/connectors"), ("5", "POST", A + "/public-money/prepare"),
    ("5", "POST", A + "/public-money/{source_id}/enqueue"), ("5", "GET", A + "/public-money/receipts"), ("5", "GET", A + "/public-money/summary"),
    # 6 Reference Intelligence (368)
    ("6", "GET", C + "/reference-intelligence"), ("6", "GET", "/api/build368/reference/connectors"), ("6", "POST", A + "/reference/prepare"),
    ("6", "POST", A + "/reference/{source_id}/enqueue"), ("6", "GET", A + "/reference/receipts"), ("6", "GET", A + "/reference/summary"),
    # 7 Crawler Production (369)
    ("7", "GET", C + "/crawler-production"), ("7", "GET", A + "/crawler369/status"), ("7", "POST", A + "/crawler369/sources/{source_id}/schedule"),
    ("7", "POST", A + "/crawler369/scheduler-tick"), ("7", "GET", A + "/crawler369/soak"),
    # 8 Controlled Tor Gateway (370) – ersetzt durch das Darknet-Modul (eigene Einstellungen, Freigabe je Quelle)
    ("8", "GET", C + "/tor-gateway"), ("8", "GET", "/api/build370/tor-status"), ("8", "POST", "/api/build370/tor-config"),
    ("8", "POST", A + "/tor370/sources/{source_id}/enqueue"), ("8", "GET", A + "/tor370/status"), ("8", "GET", "/api/build370/crawler-roadmap"),
    # 9 Entity Resolution v2 (371) – die Regel „häufige Namen“ lebt in der PersonOSINT-Trefferbewertung weiter
    ("9", "GET", C + "/entity-resolution-v2"), ("9", "GET", A + "/entity371/status"), ("9", "POST", A + "/entity371/compare"),
    ("9", "POST", A + "/entity371/crawl-lead"),
    # 10 Entity Resolution Eval (372)
    ("10", "GET", C + "/entity-resolution-eval"), ("10", "GET", A + "/entity372/source-quality"),
    ("10", "GET", A + "/entity372/lead-quality/{job_id}"), ("10", "POST", A + "/entity372/evaluate"),
    # 11 Analyst Graph (373)
    ("11", "GET", C + "/analyst-graph"), ("11", "GET", A + "/graph373"), ("11", "GET", A + "/graph373/focus"),
    ("11", "GET", A + "/graph373/navigation-status"), ("11", "POST", A + "/graph373/navigation-plan"), ("11", "POST", A + "/graph373/navigate"),
    # 12 Case Workflow (374)
    ("12", "GET", C + "/workflow374"), ("12", "POST", C + "/crawler/{source_id}/enqueue"),
    *(("12", "POST", A + "/workflow374/" + p) for p in ("configure", "pause", "resume", "handoff", "handoff/accept", "complete",
                                                          "crawler/{source_id}/enqueue")),
    ("12", "GET", A + "/workflow374/status"),
    # 13 Sprache → Crawler (378)
    ("13", "GET", C + "/voice378"), ("13", "POST", A + "/voice378/crawler-intent/preview"),
    ("13", "POST", A + "/voice378/crawler-intent/{intent_id}/confirm"), ("13", "POST", A + "/voice378/transcribe"),
    ("13", "GET", A + "/voice378/interactions"),
    # 14 /legacy (450)
    ("14", "GET", "/legacy"),
    # 16 Sicherung alt (479) – ersetzt durch Büro → Datensicherung (verschlüsselt)
    ("16", "GET", "/workbench/recovery"),
    # 17 Prüfcheckpoint 489
    ("17", "GET", "/workbench/checkpoint489"),
)


def retire(app: FastAPI) -> int:
    """Nimmt alle stillgelegten Adressen aus der Anwendung; Rückgabe: Zahl der entfernten Routen."""
    gone = {(method, path) for _, method, path in RETIRED}
    before = len(app.router.routes)
    app.router.routes[:] = [r for r in app.router.routes
                            if not any((m, getattr(r, "path", None)) in gone for m in (getattr(r, "methods", None) or ()))]
    app.state.retired_routes = before - len(app.router.routes)
    return app.state.retired_routes
