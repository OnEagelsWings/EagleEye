"""Tiefenpaket A: Benutzernamen-Suche über kalibrierte Plattformen, Abzug bei häufigen Namen."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest

from personosint import sources, usernames
from personosint.matching import is_common_name, score_candidate
from personosint.sources import HttpResponse, SourceError

ROOT = Path(__file__).resolve().parents[2]

SITES = [
    {"name": "Statusseite", "url": "https://status.example/u/{u}", "check": "status", "tags": ["forum"], "rank": 10},
    {"name": "Textseite", "url": "https://text.example/{u}", "check": "message", "present": ["profile-card"],
     "absent": ["Benutzer nicht gefunden"], "tags": ["social", "de"], "rank": 5},
    {"name": "Umleitung", "url": "https://redir.example/@{u}", "check": "redirect", "tags": ["blog"], "rank": 20},
    {"name": "Nur Buchstaben", "url": "https://letters.example/{u}", "check": "status", "regex": "^[a-z]+$", "tags": [], "rank": 30},
    {"name": "Prüfadresse", "url": "https://probe.example/user/{u}", "probe": "https://api.probe.example/v1/{u}",
     "check": "status", "tags": [], "rank": 40},
]


class SiteHttp:
    """Antworten je Adresse; Rest 404. Ein Wert ``"slow"`` simuliert eine hängende Plattform."""

    def __init__(self, answers: dict[str, object]):
        self.answers, self.calls = answers, []

    def get(self, url, headers=None):
        self.calls.append((url, dict(headers or {})))
        answer = self.answers.get(url)
        if answer == "slow":
            time.sleep(2)
            return HttpResponse(200, b"", url)
        if isinstance(answer, Exception):
            raise answer
        if answer is None:
            return HttpResponse(404, b"not here", url)
        status, body, final = (answer + (url,))[:3] if isinstance(answer, tuple) else (200, answer, url)
        return HttpResponse(status, body.encode() if isinstance(body, str) else body, final)


def _get(http):
    return lambda url, headers: http.get(url, headers)


def test_check_rules_status_message_redirect_and_blocks():
    status, text, redirect = SITES[0], SITES[1], SITES[2]
    http = SiteHttp({
        "https://status.example/u/anna": "<html>ok</html>",
        "https://text.example/anna": '<div class="profile-card">Anna</div>',
        "https://text.example/bert": "<p>Benutzer nicht gefunden</p> profile-card",
        "https://text.example/cara": "<html><title>Just a moment...</title></html>",
        "https://redir.example/@anna": "<html>Profil</html>",
        "https://redir.example/@bert": (200, "<html>Startseite</html>", "https://redir.example/"),
        "https://status.example/u/dora": (403, "verboten"),
        "https://status.example/u/emil": (429, ""),
        "https://status.example/u/fritz": sources.SourceError("Zeitüberschreitung"),
    })
    get = _get(http)
    assert usernames.check(status, "anna", get)[0] == usernames.FOUND
    assert usernames.check(status, "nobody", get)[0] == usernames.ABSENT
    assert usernames.check(text, "anna", get)[0] == usernames.FOUND
    assert usernames.check(text, "bert", get)[0] == usernames.ABSENT, "absence marker wins over presence marker"
    blocked = usernames.check(text, "cara", get)
    assert blocked[0] == usernames.UNKNOWN and "Cloudflare" in blocked[1], "a challenge page is never 'no account'"
    assert usernames.check(redirect, "anna", get)[0] == usernames.FOUND
    assert usernames.check(redirect, "bert", get)[0] == usernames.ABSENT, "a redirect away from the profile means no account"
    assert usernames.check(status, "dora", get)[0] == usernames.UNKNOWN
    assert usernames.check({**status, "ignore403": True}, "dora", get)[0] == usernames.ABSENT
    assert usernames.check(status, "emil", get)[0] == usernames.UNKNOWN
    unreachable = usernames.check(status, "fritz", get)
    assert unreachable[0] == usernames.UNKNOWN and "nicht erreichbar" in unreachable[1]
    assert usernames.check(SITES[3], "anna2", get)[0] == usernames.SKIPPED, "username format of the platform is respected"
    probe = usernames.check(SITES[4], "anna", SiteHttp({"https://api.probe.example/v1/anna": "{}"}).get)
    assert probe == (usernames.FOUND, "", "https://probe.example/user/anna"), "probe address is checked, profile address is shown"
    assert usernames.urls(status, "a b/c")[1] == "https://status.example/u/a%20b%2Fc"


def test_sweep_counts_orders_and_stops_at_deadline():
    http = SiteHttp({"https://status.example/u/anna": "ok", "https://text.example/anna": "profile-card",
                     "https://redir.example/@anna": "slow"})
    res = usernames.sweep("@anna", _get(http), SITES, workers=4, deadline=0.8)
    assert res["user"] == "anna" and res["checked"] == len(SITES)
    assert [r["name"] for r in res["found"]] == ["Textseite", "Statusseite"], "ordered by platform rank"
    slow = next(r for r in res["rows"] if r["name"] == "Umleitung")
    assert slow["result"] == usernames.UNKNOWN and "Zeitlimit" in slow["reason"]
    assert res["count"] == {usernames.FOUND: 2, usernames.ABSENT: 2, usernames.UNKNOWN: 1, usernames.SKIPPED: 0}
    with pytest.raises(ValueError):
        usernames.sweep("a b", _get(http), SITES)


@pytest.fixture()
def catalog(monkeypatch):
    data = {"calibrated": "2026-12-01", "sites": SITES + [
        {"name": "Erotikportal", "url": "https://adult.example/{u}", "check": "status", "tags": ["porn"], "rank": 1},
        {"name": "GitHub (doppelt)", "url": "https://github.com/{u}", "check": "status", "tags": ["coding"], "rank": 2}]}
    monkeypatch.setattr(usernames, "catalog", lambda: {**data, "sites": [s for s in data["sites"]
                                                                         if not usernames.SENSITIVE_TAGS & set(s["tags"])]})
    src = sources.SOURCE_MAP["username_sweep"]
    monkeypatch.setattr(src, "hosts", usernames.hosts(sources._sweep_sites()))
    return src


def test_sweep_source_findings_note_and_exclusions(catalog):
    hosts = set(catalog.hosts)
    assert "adult.example" not in hosts, "Art. 9 GDPR platforms are never queried"
    assert "github.com" not in hosts, "platforms of the precise API check are not queried twice"
    assert "api.probe.example" in hosts and "probe.example" in hosts
    http = SiteHttp({"https://status.example/u/maxmuster": "ok", "https://text.example/maxmuster": "profile-card"})
    found = catalog.run("username", "maxmuster", http)
    assert [f["data"]["plattform"] for f in found] == ["Textseite", "Statusseite"]
    first = found[0]
    assert first["url"] == "https://text.example/maxmuster" and first["source_key"] == "username_sweep"
    assert "kalibriert am 2026-12-01" in first["snippet"] and "nicht gleiche Person" in first["snippet"]
    assert found.note.startswith("5 Plattformen geprüft: 2 gefunden"), found.note
    assert all(h["Accept-Language"].startswith("de-DE") for _, h in http.calls)


def test_sweep_source_refuses_verdict_when_most_platforms_block(catalog):
    blocked = SiteHttp({u: (429, "") for u in ("https://status.example/u/maxmuster", "https://text.example/maxmuster",
                                                "https://redir.example/@maxmuster", "https://letters.example/maxmuster")})
    with pytest.raises(SourceError, match="Keine verlässliche Aussage"):
        catalog.run("username", "maxmuster", blocked)


def test_sweep_in_search_status_line(tmp_path, catalog):
    from conftest import H, build_app, setup_admin
    from test_personosint import make_case

    http = SiteHttp({"https://status.example/u/maxmuster": "ok"})
    c = setup_admin(build_app(tmp_path, http=http))
    cid = make_case(c)["id"]
    subj = c.get(f"/api/cases/{cid}/overview").json()["subject"]
    r = c.post(f"/api/cases/{cid}/search", json={"entity_id": subj["id"], "sources": ["username_sweep"]}, headers=H)
    assert r.status_code == 200, r.text
    status = next(s for s in r.json()["status"] if s["source"].startswith("Benutzernamen-Suche"))
    assert status["ok"] and status["count"] == 1 and "1 gefunden" in status["message"], status


def test_shipped_catalog_is_valid_if_present():
    if not usernames.DATA.exists():
        pytest.skip("Plattformliste noch nicht kalibriert")
    usernames.catalog.cache_clear()
    data = usernames.catalog()
    assert data["calibrated"] and "MIT" in data["source"] and len(data["sites"]) >= 100
    assert (usernames.DATA.parent / "MAIGRET-LICENSE.txt").exists()
    for s in data["sites"]:
        assert s["check"] in {"status", "message", "redirect"} and "{u}" in s["url"] and s["url"].startswith(("https://", "http://"))
        assert not usernames.SENSITIVE_TAGS & set(s["tags"])


def test_build_tool_selects_and_normalizes_maigret_sites(tmp_path):
    sys.path.insert(0, str(ROOT / "tools"))
    import username_sites as tool

    maigret = {"engines": {"Forum": {"site": {"checkType": "message", "absenceStrs": ["Kein Mitglied"], "url": "{urlMain}/members/{username}"}}},
               "sites": {
                   "Großportal": {"alexaRank": 50, "url": "https://big.example/{username}", "checkType": "status_code",
                                  "usernameClaimed": "a", "usernameUnclaimed": "b", "tags": ["social"]},
                   "Forum DE": {"engine": "Forum", "urlMain": "https://forum.example.de/", "tags": ["de", "forum"],
                                "usernameClaimed": "a", "usernameUnclaimed": "b"},
                   "Unbekannt": {"url": "https://x.example/{username}", "checkType": "status_code", "usernameClaimed": "a", "usernameUnclaimed": "b"},
                   "Aus": {"alexaRank": 1, "disabled": True, "url": "https://off.example/{username}", "checkType": "status_code",
                           "usernameClaimed": "a", "usernameUnclaimed": "b"},
                   "Schutz": {"alexaRank": 2, "protection": ["tls_fingerprint"], "url": "https://p.example/{username}",
                              "checkType": "status_code", "usernameClaimed": "a", "usernameUnclaimed": "b"},
                   "Sensibel": {"alexaRank": 3, "tags": ["dating"], "url": "https://d.example/{username}", "checkType": "status_code",
                                "usernameClaimed": "a", "usernameUnclaimed": "b"},
                   "Post": {"alexaRank": 4, "requestMethod": "POST", "url": "https://post.example/{username}", "checkType": "status_code",
                            "usernameClaimed": "a", "usernameUnclaimed": "b"},
               }}
    pool, skipped = tool.candidates(maigret)
    assert [s["name"] for s in pool] == ["Großportal", "Forum DE"]
    forum = pool[1]
    assert forum["url"] == "https://forum.example.de/members/{u}" and forum["check"] == "message" and forum["absent"] == ["Kein Mitglied"]
    assert skipped["in Maigret abgeschaltet"] == 1 and skipped["sensible Kategorie (Art. 9 DSGVO)"] == 1
    assert skipped["Bot-Schutz verlangt Browser-Nachahmung"] == 1 and skipped["nur per POST prüfbar"] == 1
    data = tmp_path / "data.json"
    data.write_text(json.dumps(maigret), encoding="utf-8")
    keep = tmp_path / "keep.txt"
    keep.write_text('Protokoll …\nBESTANDEN=["Forum DE"]\n', encoding="utf-8")
    out = tmp_path / "out.json"
    tool.OUT = out
    assert tool.main(["build", "--maigret", str(data), "--keep", str(keep), "--version", "0.6.7"]) == 0
    built = json.loads(out.read_text(encoding="utf-8"))
    assert [s["name"] for s in built["sites"]] == ["Forum DE"] and "Maigret 0.6.7" in built["source"]


def test_common_name_alone_is_a_weak_hint():
    assert is_common_name("Thomas Müller") and is_common_name("Schmidt") and not is_common_name("Kunigunde Ramsauer")
    assert not is_common_name("Thomas Ramsauer") and not is_common_name("Kunigunde Müller")
    subject = {"label": "Thomas Müller", "data": {}}
    idents = [{"kind": "name", "normalized": "thomas mueller"}]
    common, reasons = score_candidate(subject, idents, {"names": ["Thomas Müller"], "title": "Thomas Müller", "snippet": "", "match_kind": "name"})
    rare_subject = {"label": "Kunigunde Ramsauer", "data": {}}
    rare, _ = score_candidate(rare_subject, [{"kind": "name", "normalized": "kunigunde ramsauer"}],
                              {"names": ["Kunigunde Ramsauer"], "title": "Kunigunde Ramsauer", "snippet": "", "match_kind": "name"})
    assert common < rare and any("Häufiger Name" in r for r in reasons)
    with_place, place_reasons = score_candidate(subject, idents + [{"kind": "location", "normalized": "koeln"}],
                                                {"names": ["Thomas Müller"], "title": "Thomas Müller", "snippet": "lebt in Köln", "match_kind": "name"})
    assert not any("Häufiger Name" in r for r in place_reasons), "a second matching detail lifts the penalty"
    assert with_place > common


def test_all_open_follow_ups_run_in_one_approval_without_manual_only_sources(tmp_path, monkeypatch):
    from personosint import pivot
    from test_v15_zusammenfuehrung import _case, _confirmed_github

    app, admin, anna, cid, sid = _case(tmp_path)
    _confirmed_github(anna, cid, sid)
    before = anna.get(f"/api/cases/{cid}/entities/{sid}/pivots").json()["items"]
    employer = next(i for i in before if i["kind"] == "employer")
    assert "handelsregister" in {s["key"] for s in employer["sources"]}, "Handelsregister is offered for a company ..."
    monkeypatch.setattr(pivot, "BATCH_LIMIT", 3)
    r = anna.post(f"/api/cases/{cid}/entities/{sid}/pivots/run-all")
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["executed"]) == 3 and body["remaining"] == len(before) - 3 and body["limit"] == 3
    queried = {q["source"] for s in anna.get(f"/api/cases/{cid}/searches").json() for q in s["queries"]}
    assert "handelsregister" not in queried, "... but never in a batch approval (60 calls per hour rule)"
    assert any(a["action"] == "Folgesuchen gesammelt freigegeben" for a in anna.get(f"/api/cases/{cid}/audit").json())
    assert len(anna.get(f"/api/cases/{cid}/entities/{sid}/pivots").json()["items"]) < len(before)
