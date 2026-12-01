"""Plattformliste der Benutzernamen-Suche aus Maigret-Daten bauen und kalibrieren (Tiefenpaket A1).

    python tools/username_sites.py calibrate --maigret data.json [--report kalibrierung.md]
    python tools/username_sites.py build --maigret data.json --keep bestanden.txt
    python tools/username_sites.py verify

``calibrate`` läuft auf einem Rechner mit Internet (GitHub-Lauf „Live-Recherche-Probe“): Jede Kandidatenplattform
wird mit einem bekannten Konto (muss gefunden werden) und zwei sicher freien Namen (dürfen nicht gefunden werden)
geprüft. Die bestandenen Plattformen stehen am Ende als Zeile ``BESTANDEN=[…]`` im Protokoll.
``build`` schreibt daraus ``PersonOSINT/personosint/data/username_sites.json``. ``verify`` prüft die
ausgelieferte Liste erneut und meldet Plattformen, deren Verhalten sich geändert hat.
"""
from __future__ import annotations

import argparse
import json
import re
import secrets
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "PersonOSINT"))

from personosint import usernames  # noqa: E402
from personosint.sources import SWEEP_HEADERS, Http  # noqa: E402

OUT = ROOT / "PersonOSINT" / "personosint" / "data" / "username_sites.json"
CHECK = {"status_code": "status", "message": "message", "response_url": "redirect"}
#: Kandidaten: Plattformen mit Bekanntheitsrang (Maigret „alexaRank“) und deutschsprachige Plattformen
MAX_RANK = 100_000


def _exclusion(site: dict) -> str:
    if site.get("disabled"):
        return "in Maigret abgeschaltet"
    if site.get("type", "username") != "username":
        return "andere Kennungsart"
    if site.get("protocol"):
        return "eigenes Protokoll (Tor/I2P)"
    if (site.get("requestMethod") or "GET").upper() != "GET" or site.get("requestPayload"):
        return "nur per POST prüfbar"
    if site.get("protection"):
        return "Bot-Schutz verlangt Browser-Nachahmung"
    if site.get("activation"):
        return "verlangt vorherige Anmeldung/Token"
    if site.get("similarSearch"):
        return "Suchseite statt Profilprüfung"
    if site.get("checkType") not in CHECK:
        return "unbekannte Prüfregel"
    if usernames.SENSITIVE_TAGS & set(site.get("tags", [])):
        return "sensible Kategorie (Art. 9 DSGVO)"
    if not site.get("usernameClaimed") or not site.get("usernameUnclaimed"):
        return "ohne Prüfkonten"
    return ""


def _absolute(template: str, site: dict) -> str:
    url = template.replace("{urlMain}", (site.get("urlMain") or "").rstrip("/")).replace("{urlSubpath}", site.get("urlSubpath") or "")
    url = url.replace("{username}", "{u}")
    url = re.sub(r"(?<!:)/+", "/", url)
    return url if url.startswith(("http://", "https://")) and "{u}" in url and "{" not in url.replace("{u}", "") else ""


def candidates(maigret: dict) -> tuple[list[dict], Counter]:
    engines = maigret.get("engines", {})
    out, skipped = [], Counter()
    for name, raw in maigret["sites"].items():
        site = {**(engines.get(raw.get("engine"), {}).get("site") or {}), **raw}
        tags = [t for t in site.get("tags", []) if isinstance(t, str)]
        if not (0 < int(site.get("alexaRank") or 0) <= MAX_RANK or "de" in tags):
            skipped["kein Rang und nicht deutschsprachig"] += 1
            continue
        why = _exclusion(site)
        url = _absolute(site.get("url") or "", site) if not why else ""
        probe = _absolute(site["urlProbe"], site) if site.get("urlProbe") and url else ""
        if not why and not url:
            why = "Adresse nicht auflösbar"
        if not why and site.get("urlProbe") and not probe:
            why = "Prüfadresse nicht auflösbar"
        if why:
            skipped[why] += 1
            continue
        entry = {"name": name, "url": url, "check": CHECK[site["checkType"]], "tags": tags[:8],
                 "rank": int(site.get("alexaRank") or 0), "claimed": site["usernameClaimed"], "unclaimed": site["usernameUnclaimed"]}
        if probe and probe != url:
            entry["probe"] = probe
        for key, target in (("presenseStrs", "present"), ("absenceStrs", "absent"), ("errors", "errors"),
                            ("regexCheck", "regex"), ("headers", "headers"), ("ignore403", "ignore403"), ("encoding", "encoding")):
            if site.get(key):
                entry[target] = site[key]
        out.append(entry)
    out.sort(key=lambda s: (s["rank"] or 10**9, s["name"].casefold()))
    return out, skipped


def _free_name() -> str:
    return "ee" + secrets.token_hex(6)


def calibrate(sites: list[dict], workers: int = 32, timeout: float = 15.0) -> list[dict]:
    http = Http(timeout=timeout)

    def get(url: str, headers: dict[str, str]):
        return http.get(url, {**SWEEP_HEADERS, **headers})

    def one(site: dict) -> dict:
        claimed = usernames.check(site, site["claimed"], get)
        unclaimed = usernames.check(site, site["unclaimed"], get)
        free = _free_name()
        random_free = usernames.check(site, free, get) if not site.get("regex") or re.search(site["regex"], free) else (usernames.ABSENT, "", "")
        ok = claimed[0] == usernames.FOUND and unclaimed[0] == usernames.ABSENT and random_free[0] == usernames.ABSENT
        if ok:
            why = ""
        elif usernames.UNKNOWN in (claimed[0], unclaimed[0], random_free[0]):
            why = "nicht prüfbar: " + next(r[1] for r in (claimed, unclaimed, random_free) if r[0] == usernames.UNKNOWN)
        elif claimed[0] != usernames.FOUND:
            why = "bekanntes Konto nicht gefunden"
        else:
            why = "freier Name als vorhanden gemeldet"
        return {"name": site["name"], "ok": ok, "why": why}

    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(one, sites))


def _report(results: list[dict], title: str) -> str:
    ok = [r["name"] for r in results if r["ok"]]
    reasons = Counter(re.sub(r"\(.*", "", r["why"]).strip() for r in results if not r["ok"])
    lines = [f"# {title}", "", f"{len(results)} Plattformen geprüft, **{len(ok)} bestanden**.", "", "| Grund | Anzahl |", "|---|---|"]
    lines += [f"| {k} | {v} |" for k, v in reasons.most_common(20)]
    lines += ["", "Nicht bestanden (Auszug): " + ", ".join(f"{r['name']} ({r['why'][:60]})" for r in results if not r["ok"])[:6000]]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("calibrate", "build"):
        p = sub.add_parser(name)
        p.add_argument("--maigret", required=True, type=Path, help="Maigret data.json")
        p.add_argument("--report", type=Path)
        if name == "build":
            p.add_argument("--keep", required=True, type=Path, help="Datei mit BESTANDEN=[…] oder einem Namen je Zeile")
            p.add_argument("--version", default="", help="Maigret-Version der Daten")
    v = sub.add_parser("verify")
    v.add_argument("--report", type=Path)
    v.add_argument("--min-ratio", type=float, default=0.8)
    args = ap.parse_args(argv)

    if args.cmd == "verify":
        results = calibrate(usernames.sites())
        text = _report(results, "Benutzernamen-Suche: ausgelieferte Plattformliste erneut geprüft")
        print(text)
        if args.report:
            args.report.write_text(text, encoding="utf-8")
        ratio = sum(r["ok"] for r in results) / max(1, len(results))
        print(f"Anteil weiterhin zuverlässig: {ratio:.0%}")
        return 0 if ratio >= args.min_ratio else 1

    maigret = json.loads(args.maigret.read_text(encoding="utf-8"))
    pool, skipped = candidates(maigret)
    print(f"{len(pool)} Kandidaten; ausgeschlossen: " + ", ".join(f"{k}: {v}" for k, v in skipped.most_common()))
    if args.cmd == "calibrate":
        results = calibrate(pool)
        text = _report(results, "Benutzernamen-Suche: Kalibrierung der Maigret-Plattformen")
        print(text)
        if args.report:
            args.report.write_text(text, encoding="utf-8")
        print("BESTANDEN=" + json.dumps(sorted(r["name"] for r in results if r["ok"]), ensure_ascii=True))
        return 0

    raw = args.keep.read_text(encoding="utf-8")
    match = re.search(r"BESTANDEN=(\[.*\])", raw)
    keep = set(json.loads(match.group(1))) if match else {line.strip() for line in raw.splitlines() if line.strip()}
    sites = [s for s in pool if s["name"] in keep]
    missing = keep - {s["name"] for s in sites}
    if missing:
        print("Nicht in den Maigret-Daten:", ", ".join(sorted(missing)))
    catalog = {"source": "Maigret " + (args.version or "") + " (https://github.com/soxoj/maigret), MIT-Lizenz – siehe MAIGRET-LICENSE.txt",
               "calibrated": date.today().isoformat(),
               "method": "Je Plattform: bekanntes Konto gefunden, zwei freie Namen nicht gefunden (GitHub-Rechner, ehrliche Programmkennung)",
               "sites": sites}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(catalog, ensure_ascii=False, indent=0, sort_keys=False) + "\n", encoding="utf-8")
    print(f"{len(sites)} Plattformen geschrieben: {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
