"""Live check with real internet and a real Tor service (GitHub runner): TED, Darknet, sources.

    python tools/live_probe.py ted|darknet|tiefe

Exit code 1 when the checked function does not work against the real service.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT), str(ROOT / "PersonOSINT")]

from eagleeye.application import ted  # noqa: E402
from eagleeye.application.darknet import service as darknet  # noqa: E402
from eagleeye.application.darknet import tor  # noqa: E402
from eagleeye.application.intel492 import webcapture  # noqa: E402

TORPROJECT = "2gzyxa5ihm7nsggfxnu52rck2vv4rvmdlkiu3zzui5du4xyclen53wid.onion"


def probe_ted() -> int:
    ok = True
    cases = [("Siemens", "gewinner", "DEU", "2025-01-01", ""), ("Deutsche Bahn", "auftraggeber", "", "2025-06-01", ""),
             ("Bundeswehr", "alle", "DEU", "2025-10-01", "")]
    for term, role, country, start, end in cases:
        query = ted.build_query(term, role=role, country=country, date_from=start, date_to=end)
        body = {"query": query, "fields": ted.FIELDS + ted.VALUE_FIELDS, "page": 1, "limit": 5, "scope": "ALL",
                "paginationMode": "PAGE_NUMBER"}
        try:
            data = ted._post(body)
            value_fields = True
        except ted.TedError as exc:
            print(f"  mit Wertfeldern abgelehnt: {str(exc)[:300]}")
            body["fields"] = ted.FIELDS
            try:
                data = ted._post(body)
                value_fields = False
            except ted.TedError as exc2:
                print(f"✗ TED {role} „{term}“: {exc2}")
                ok = False
                continue
        notices = [ted.parse_notice(n) for n in data.get("notices", [])]
        print(f"✓ TED {role:12s} „{term}“ {country}: {data.get('totalNoticeCount')} Bekanntmachungen, Wertfelder {'ja' if value_fields else 'nein'}")
        for n in notices[:2]:
            print("    ", json.dumps(n, ensure_ascii=False)[:400])
        if data.get("notices"):
            print("     Rohfelder:", sorted(data["notices"][0].keys()))
        if not notices:
            ok = False
    return 0 if ok else 1


def probe_darknet() -> int:
    local = tor.probe()
    print(("✓ " if local["ok"] else "✗ ") + local["detail"])
    if not local["ok"]:
        return 1
    channel = tor.TorTransport(isolation="live-probe")
    started = time.monotonic()
    home = channel.get(f"http://{darknet.AHMIA_ONION}/")
    fields = darknet.search_form_fields(home.body.decode("utf-8", "replace"))
    print(f"✓ Ahmia über Tor: HTTP {home.status} in {time.monotonic() - started:.1f} s, versteckte Formularfelder: {[k for k, _ in fields]}")
    total = 0
    for term in ("privacy", "news"):
        url = f"http://{darknet.AHMIA_ONION}/search/?q={term}" + "".join(f"&{k}={v}" for k, v in fields)
        page = channel.get(url)
        results = darknet.parse_results(page.body.decode("utf-8", "replace"), f"http://{darknet.AHMIA_ONION}/")
        total += len(results)
        print(f"{'✓' if results else '✗'} Ahmia-Suche „{term}“: HTTP {page.status}, {len(results)} gültige v3-Treffer")
        for r in results[:3]:
            print("    ", r["title"][:70], "|", r["url"][:90])
        if not results:
            print("     Seitenanfang:", page.body[:1500].decode("utf-8", "replace").replace("\n", " ")[:1500])
    result = webcapture.capture(f"http://{TORPROJECT}/", transport=tor.TorTransport(isolation="live-probe-2"),
                                kind="Darknet-Seite (Tor)", normalize=tor.normalize_onion_url, allow_pdf=False)
    if result.get("redirect"):
        print(f"  Tor Project leitet weiter nach {result.get('location')}")
        result = webcapture.capture(result["location"], transport=tor.TorTransport(isolation="live-probe-2"),
                                    kind="Darknet-Seite (Tor)", normalize=tor.normalize_onion_url, allow_pdf=False)
    print(f"✓ Onion-Seite gesichert: „{result['title']}“, {len(result['warc'])} Bytes WARC, SHA-256 {result['body_sha256'][:16]}…, {result['ip_address']}")
    return 0 if total else 1


def _hr_diagnose(http) -> None:
    """Zeigt, wie das Registerportal antwortet (Statuscodes, Weiterleitungen, Links, Formularfelder)."""
    from personosint import connectors3 as c3

    sess = http.session()
    start = sess.get(c3.HR_BASE + "welcome.xhtml")
    print(f"  Startseite: HTTP {start.status} → {start.url} ({len(start.body)} Bytes)")
    parsed = c3._parse(start.text)
    for href, text, ident, onclick in parsed.links:
        if "such" in (href + text).casefold() or "search" in (href + text).casefold():
            print(f"    Link: {text[:40]!r} → {href[:80]!r} id={ident!r} onclick={onclick[:160]!r}")
    print("    Formulare:", {k: [n for n, _ in f["fields"]][:12] + [b[0] for b in f["buttons"]][:6] for k, f in parsed.forms.items()})
    for link in parsed.links:
        click = c3._jsf_click(link)
        if click and "erweitert" in link[1].casefold() and click[0] in parsed.forms:
            form = parsed.forms[click[0]]
            nav = sess.post(c3.urljoin(start.url, form["action"] or "welcome.xhtml"), form["fields"] + click[1], {"Referer": start.url})
            forms = c3._parse(nav.text).forms
            print(f"  Navigation über {click[0]} {click[1]}: HTTP {nav.status} → {nav.url}; Formulare: "
                  f"{ {k: [n for n, _ in f['fields']][:25] + [b[0] for b in f['buttons']][:6] for k, f in forms.items()} }")
            if nav.status != 200:
                print("    Antwort:", " ".join(nav.text.split())[-800:])
    for target in (c3.HR_BASE + "erweitertesuche.xhtml",):
        page = sess.get(target, {"Referer": start.url or c3.HR_BASE})
        print(f"  {target.rsplit('/', 1)[-1]}: HTTP {page.status} → {page.url} ({len(page.body)} Bytes)")
        if page.status != 200:
            print("    Antwort:", " ".join(page.text.split())[:600])
        else:
            forms = c3._parse(page.text).forms
            print("    Formulare:", {k: [n for n, _ in f["fields"]][:25] + [b[0] for b in f["buttons"]][:6] for k, f in forms.items()})


def probe_tiefe() -> int:
    """Tiefenpakete A/B: Presse (Google/Bing), Handelsregister, amtliche Sanktionslisten (UN, OFAC, EU)."""
    import tempfile

    from personosint import connectors3
    from personosint.db import Database
    from personosint.refdata import DATASETS, RefData
    from personosint.sources import Http, SourceError

    ok = True
    http = Http(timeout=30)
    src = {s.key: s for s in connectors3.DEEP_SOURCES}
    for key, kind, value in (("google_news", "name", "Olaf Scholz"), ("bing_news", "name", "Olaf Scholz"),
                             ("google_news", "employer", "Deutsche Bahn"), ("handelsregister", "employer", "Deutsche Bahn AG")):
        started = time.monotonic()
        try:
            hits = src[key].run(kind, value, http)
        except SourceError as exc:
            print(f"✗ {src[key].label} „{value}“: {exc}")
            if key == "handelsregister":
                _hr_diagnose(http)
            ok = False
            continue
        print(f"{'✓' if hits else '✗'} {src[key].label} „{value}“: {len(hits)} Treffer in {time.monotonic() - started:.1f} s")
        if key == "handelsregister" and not hits:
            _hr_diagnose(http)
        for h in hits[:3]:
            print("    ", h["title"][:90], "|", h["url"][:100], "|", h["snippet"][:120])
        ok = ok and bool(hits)
    with tempfile.TemporaryDirectory() as tmp:
        ref = RefData(Database(Path(tmp) / "r.db"), Path(tmp))
        from personosint.opsec import DIRECT, build_opener

        for name, probe_name in (("un_sanktionen", ""), ("ofac_sdn", "Nicolas Maduro Moros"), ("eu_sanktionen", "Vladimir Putin")):
            started = time.monotonic()
            ref.download_async(name, lambda: build_opener(DIRECT))
            ref.wait(name, timeout=600)
            row = next(r for r in ref.status() if r["name"] == name)
            if not probe_name and row["records"]:   # einen tatsächlich gelisteten Namen nehmen
                probe_name = ref.db.one("SELECT name FROM ref_records WHERE dataset = ? AND kind = 'Person' ORDER BY id LIMIT 1", (name,))["name"]
            hits = ref.findings(name, "name", probe_name) if row["records"] else []
            good = row["records"] > 100
            print(f"{'✓' if good else '✗'} {DATASETS[name]['label']}: {row['status']}, {row['records']} Einträge in "
                  f"{time.monotonic() - started:.0f} s – {row['message'][:200]}; Abgleich „{probe_name}“: {len(hits)} Treffer")
            for h in hits[:2]:
                print("    ", h["title"][:100], "|", h["snippet"][:160])
            ok = ok and good
    return 0 if ok else 1


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "ted"
    sys.exit({"ted": probe_ted, "darknet": probe_darknet, "tiefe": probe_tiefe}[which]())
