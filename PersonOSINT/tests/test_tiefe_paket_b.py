"""Tiefenpakete A2/A3 und B: Presse (RSS), Handelsregister, Brave-Websuche, amtliche Sanktionslisten."""
from __future__ import annotations

import pytest

from personosint import connectors3
from personosint.connectors3 import DEEP_SOURCES
from personosint.sources import HttpResponse, SourceError

SRC = {s.key: s for s in DEEP_SOURCES}

GOOGLE_RSS = """<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>Google News</title>
<item><title>Max Mustermann übernimmt Vorsitz - Kölner Stadt-Anzeiger</title>
<link>https://news.google.com/rss/articles/CBMiAbc?oc=5</link><pubDate>Mon, 30 Nov 2026 07:00:00 GMT</pubDate>
<description>&lt;a href="x"&gt;Max Mustermann&lt;/a&gt; wird Vorsitzender</description>
<source url="https://www.ksta.de">Kölner Stadt-Anzeiger</source></item>
<item><title>Ohne Link</title><link>javascript:alert(1)</link></item>
</channel></rss>"""

BING_RSS = """<?xml version="1.0" encoding="utf-8"?><rss xmlns:News="https://www.bing.com/news/search?q=x&amp;format=rss" version="2.0">
<channel><item><title>Beispiel GmbH meldet Insolvenz an</title>
<link>http://www.bing.com/news/apiclick.aspx?ref=FexRss&amp;aid=&amp;tid=1&amp;url=https%3a%2f%2fwww.example-zeitung.de%2fartikel%2f1&amp;c=1</link>
<description>Die Beispiel GmbH aus Köln …</description><pubDate>Tue, 01 Dec 2026 06:30:00 GMT</pubDate>
<News:Source>Example Zeitung</News:Source></item></channel></rss>"""


class Routes:
    def __init__(self, routes, keys=None):
        self.routes, self.calls, self.keys = routes, [], keys or {}

    def get(self, url, headers=None):
        self.calls.append((url, dict(headers or {})))
        for prefix, (status, body) in self.routes.items():
            if url.startswith(prefix):
                return HttpResponse(status, body.encode() if isinstance(body, str) else body, url)
        return HttpResponse(404, b"", url)


def test_google_and_bing_news_read_german_press_with_real_article_links():
    g = SRC["google_news"].run("name", "Max Mustermann", Routes({"https://news.google.com/rss/search": (200, GOOGLE_RSS)}))
    assert len(g) == 1, "items without an https link are dropped"
    assert g[0]["title"] == "Presse: Max Mustermann übernimmt Vorsitz" and g[0]["data"]["medium"] == "Kölner Stadt-Anzeiger"
    assert g[0]["data"]["erschienen"] == "2026-11-30" and g[0]["names"] == ["Max Mustermann"] and g[0]["category"] == "Presse"
    http = Routes({"https://www.bing.com/news/search": (200, BING_RSS)})
    b = SRC["bing_news"].run("employer", "Beispiel GmbH", http)
    assert b[0]["url"] == "https://www.example-zeitung.de/artikel/1", "Bing click-tracking link is resolved to the article"
    assert b[0]["data"]["medium"] == "Example Zeitung" and b[0]["names"] == ["Beispiel GmbH"]
    assert "q=%22Beispiel+GmbH%22" in http.calls[0][0] and "setlang=de" in http.calls[0][0], "exact phrase, German setting"
    with pytest.raises(SourceError, match="Dokumenttyp"):
        SRC["google_news"].run("name", "X Y", Routes({"https://news.google.com/": (200, '<!DOCTYPE x [<!ENTITY a "b">]><rss/>')}))


WELCOME = """<html><form id="headerForm" name="headerForm" method="post" action="/rp_web/welcome.xhtml">
<input type="hidden" name="headerForm" value="headerForm"/><input type="hidden" name="javax.faces.ViewState" value="head-vs"/>
<a href="#" onclick="PF('sidebar1').hide();PrimeFaces.addSubmitParam('headerForm',{'j_idt51':'j_idt51','target':'erweiterteSucheLink'}).submit('headerForm');return false;">Erweiterte Suche</a>
</form>
<form id="naviForm" name="naviForm" method="post" action="/rp_web/welcome.xhtml">
<input type="hidden" name="naviForm" value="naviForm"/><input type="hidden" name="javax.faces.ViewState" value="nav-vs"/>
<a id="naviForm:normaleSucheLink" href="#" onclick="mojarra.jsfcljs(document.getElementById('naviForm'),{'naviForm:normaleSucheLink':'naviForm:normaleSucheLink'},'');return false">Normale Suche</a>
<a id="naviForm:erweiterteSucheLink" href="#" onclick="pfWait.start();PrimeFaces.addSubmitParam('naviForm',{'naviForm:erweiterteSucheLink':'naviForm:erweiterteSucheLink','target':'erweiterteSucheLink'}).submit('naviForm');return false;">Erweiterte Suche</a>
</form></html>"""
FORM = """<html><form id="form" name="form" action="/rp_web/erweitertesuche.xhtml" method="post">
<input type="hidden" name="form" value="form"/><input type="hidden" name="javax.faces.ViewState" value="vs-123"/>
<textarea name="form:schlagwoerter"></textarea>
<select name="form:schlagwortOptionen"><option value="1">alle</option><option value="2" selected>mind. eins</option></select>
<input type="checkbox" name="form:aenlichLautendeSchlagwoerterBoolChkbox_input"/>
<select name="form:registerArt_input"><option value="">alle</option><option value="HRB">HRB</option></select>
<button type="submit" name="form:btnSuche" value="">Suchen</button></form></html>"""
RESULT = """<html><table role="grid"><tbody id="ergebnissForm:selectedSuchErgebnisFormTable_data">
<tr data-ri="0"><td>1</td><td>Berlin Amtsgericht Berlin (Charlottenburg) HRB 12345 B</td><td>Beispiel GmbH</td><td>Berlin</td><td>aktuell</td><td>AD CD HD</td></tr>
<tr data-ri="1"><td>2</td><td>Nordrhein-Westfalen Amtsgericht Köln HRB 9876</td><td>BG Beispiel GmbH &amp; Co. KG</td><td>Köln</td><td>gelöscht</td><td>AD</td>
<td><table><tr><td>Alte Firma GmbH</td><td>Bonn</td></tr></table></td></tr>
</tbody></table></html>"""


class FakeSession:
    def __init__(self, result=RESULT):
        self.calls, self.result = [], result

    def get(self, url, headers=None):
        self.calls.append(("GET", url, None))
        body = WELCOME if url.endswith("welcome.xhtml") else FORM
        return HttpResponse(200, body.encode(), url)

    def post(self, url, fields, headers=None):
        self.calls.append(("POST", url, fields))
        if url.endswith("welcome.xhtml"):      # Navigation: Weiterleitung auf das Suchformular
            return HttpResponse(200, FORM.encode(), "https://www.handelsregister.de/rp_web/erweitertesuche.xhtml")
        return HttpResponse(200, self.result.encode(), url)


class SessionHttp(Routes):
    def __init__(self, session):
        super().__init__({})
        self._session = session

    def session(self):
        return self._session


def test_handelsregister_form_flow_results_and_hourly_limit(monkeypatch):
    monkeypatch.setattr(connectors3, "_HR_CALLS", connectors3.deque())
    sess = FakeSession()
    hits = SRC["handelsregister"].run("employer", "Beispiel GmbH", SessionHttp(sess))
    assert [h["data"]["registernummer"] for h in hits] == ["HRB 12345 B", "HRB 9876"]
    first = hits[0]
    assert first["data"]["registergericht"] == "Berlin (Charlottenburg)" and first["data"]["sitz"] == "Berlin"
    assert first["data"]["status"] == "aktuell" and first["url"] != hits[1]["url"], "each company gets its own address (no duplicates)"
    assert [(c[0], c[1].rsplit("/", 1)[-1]) for c in sess.calls] == [("GET", "welcome.xhtml"), ("POST", "welcome.xhtml"),
                                                                     ("POST", "erweitertesuche.xhtml")]
    nav = dict(sess.calls[1][2])
    assert nav["naviForm:erweiterteSucheLink"] == "naviForm:erweiterteSucheLink" and nav["javax.faces.ViewState"] == "nav-vs"
    assert nav["target"] == "erweiterteSucheLink" and "j_idt51" not in nav, "the navigation form's own link is used"
    assert "naviForm:normaleSucheLink" not in nav, "only the clicked link is sent"
    sent = dict(sess.calls[-1][2])
    assert sent["form:schlagwoerter"] == "Beispiel GmbH" and sent["form:schlagwortOptionen"] == "1"
    assert sent["javax.faces.ViewState"] == "vs-123" and sent["form:btnSuche"] == "Suchen" and sent["form:registerArt_input"] == ""
    assert "form:aenlichLautendeSchlagwoerterBoolChkbox_input" not in sent, "unchecked boxes are not sent"
    for _ in range(connectors3.HR_SEARCHES_PER_HOUR - 1):
        SRC["handelsregister"].run("employer", "Beispiel GmbH", SessionHttp(FakeSession()))
    with pytest.raises(SourceError, match="höchstens 15 Suchen je Stunde"):
        SRC["handelsregister"].run("employer", "Beispiel GmbH", SessionHttp(FakeSession()))


def test_handelsregister_refuses_changed_pages_and_foreign_hosts(monkeypatch):
    monkeypatch.setattr(connectors3, "_HR_CALLS", connectors3.deque())
    changed = FakeSession(result='<table><tr data-ri="0"><td>neu</td><td>ganz anders</td></tr></table>')
    with pytest.raises(SourceError, match="geändert"):
        SRC["handelsregister"].run("employer", "Beispiel GmbH", SessionHttp(changed))
    assert SRC["handelsregister"].run("employer", "Beispiel GmbH", SessionHttp(FakeSession(result="<p>Keine Treffer</p>"))) == []

    class Elsewhere(FakeSession):
        def get(self, url, headers=None):
            if url.endswith("welcome.xhtml"):
                return HttpResponse(200, b'<a href="https://evil.example/x">Erweiterte Suche</a>', url)
            return super().get(url, headers)

    class PlainLink(FakeSession):
        def get(self, url, headers=None):
            if url.endswith("welcome.xhtml"):
                return HttpResponse(200, b'<a href="/rp_web/erweitertesuche.xhtml?cid=1">Erweiterte Suche</a>', url)
            return super().get(url, headers)

    plain = PlainLink()
    assert len(SRC["handelsregister"].run("employer", "Beispiel GmbH", SessionHttp(plain))) == 2
    assert plain.calls[0][:2] == ("GET", "https://www.handelsregister.de/rp_web/erweitertesuche.xhtml?cid=1"), "a plain link is followed"

    with pytest.raises(SourceError, match="nicht freigegeben"):
        SRC["handelsregister"].run("employer", "Beispiel GmbH", SessionHttp(Elsewhere()))
    with pytest.raises(SourceError, match="Sitzung"):
        SRC["handelsregister"].run("employer", "Beispiel GmbH", Routes({}))


def test_brave_search_uses_key_header_and_reports_used_up_credit():
    body = '{"web": {"results": [{"title": "Profil", "url": "https://example.org/max", "description": "Max Mustermann", "age": "2 Tage"}, {"url": "ftp://x"}]}}'
    http = Routes({"https://api.search.brave.com/": (200, body)}, keys={"brave_search": "geheim"})
    hits = SRC["brave_search"].run("dork", '"Max Mustermann" Köln', http)
    assert [h["url"] for h in hits] == ["https://example.org/max"] and http.calls[0][1]["X-Subscription-Token"] == "geheim"
    with pytest.raises(SourceError, match="Schlüssel"):
        SRC["brave_search"].run("dork", "x", Routes({}))
    with pytest.raises(SourceError, match="Guthaben"):
        SRC["brave_search"].run("dork", "x", Routes({"https://api.search.brave.com/": (402, "{}")}, keys={"brave_search": "k"}))


UN_XML = """<?xml version="1.0" encoding="UTF-8"?><CONSOLIDATED_LIST><INDIVIDUALS><INDIVIDUAL>
<DATAID>6908555</DATAID><FIRST_NAME>IVAN</FIRST_NAME><SECOND_NAME>PETROV</SECOND_NAME><THIRD_NAME/>
<UN_LIST_TYPE>DPRK</UN_LIST_TYPE><REFERENCE_NUMBER>KPi.033</REFERENCE_NUMBER><LISTED_ON>2016-11-30</LISTED_ON>
<COMMENTS1>Beispielperson</COMMENTS1><NATIONALITY><VALUE>Testland</VALUE></NATIONALITY>
<INDIVIDUAL_ALIAS><QUALITY>Good</QUALITY><ALIAS_NAME>Iwan Petrow</ALIAS_NAME></INDIVIDUAL_ALIAS>
<INDIVIDUAL_DATE_OF_BIRTH><TYPE_OF_DATE>EXACT</TYPE_OF_DATE><DATE>1964-07-17</DATE></INDIVIDUAL_DATE_OF_BIRTH></INDIVIDUAL></INDIVIDUALS>
<ENTITIES><ENTITY><DATAID>110</DATAID><FIRST_NAME>BEISPIEL TRADING CO</FIRST_NAME><UN_LIST_TYPE>DPRK</UN_LIST_TYPE>
<ENTITY_ALIAS><ALIAS_NAME>BTC LTD</ALIAS_NAME></ENTITY_ALIAS></ENTITY></ENTITIES></CONSOLIDATED_LIST>"""

OFAC_XML = """<?xml version="1.0" standalone="yes"?><sdnList xmlns="https://sanctionslistservice.ofac.treas.gov/api/PublicationPreview/exports/XML">
<sdnEntry><uid>36</uid><firstName>Juan</firstName><lastName>EJEMPLO</lastName><sdnType>Individual</sdnType>
<programList><program>SDNTK</program></programList>
<akaList><aka><uid>1</uid><type>a.k.a.</type><category>strong</category><firstName>Juanito</firstName><lastName>EJEMPLO</lastName></aka></akaList>
<dateOfBirthList><dateOfBirthItem><uid>2</uid><dateOfBirth>05 Mar 1971</dateOfBirth></dateOfBirthItem></dateOfBirthList>
<nationalityList><nationality><uid>3</uid><country>Mexico</country></nationality></nationalityList></sdnEntry>
<sdnEntry><uid>37</uid><lastName>EJEMPLO SHIPPING S.A.</lastName><sdnType>Entity</sdnType><programList><program>CUBA</program></programList></sdnEntry>
</sdnList>"""

EU_XML = """<?xml version="1.0" encoding="UTF-8"?><export xmlns="http://eu.europa.ec/fpi/fsd/export">
<sanctionEntity logicalId="13" euReferenceNumber="EU.27.28"><remark>Beispiel</remark>
<regulation programme="RUS" publicationDate="2022-02-23" numberTitle="2022/261 (OJ L42I)"/>
<subjectType code="person" classificationCode="P"/>
<nameAlias firstName="Anna" lastName="Beispielowa" wholeName="Anna Beispielowa"/><nameAlias wholeName="Anna Primerova"/>
<citizenship countryIso2Code="RU" countryDescription="RUSSIAN FEDERATION"/>
<birthdate birthdate="1975-04-02" year="1975"/></sanctionEntity></export>"""


def _service(tmp_path):
    from conftest import build_app

    return build_app(tmp_path).state.platform


def test_sanction_lists_import_and_match_with_claims(tmp_path):
    p = _service(tmp_path)
    for name, body in (("un_sanktionen", UN_XML), ("ofac_sdn", OFAC_XML), ("eu_sanktionen", EU_XML)):
        f = tmp_path / f"{name}.xml"
        f.write_text(body, encoding="utf-8")
        p.refdata.import_file(name, f)
    status = {s["name"]: s for s in p.refdata.status()}
    assert status["un_sanktionen"]["records"] == 2 and status["ofac_sdn"]["records"] == 2 and status["eu_sanktionen"]["records"] == 1
    un = p.refdata.findings("un_sanktionen", "name", "Iwan Petrow")
    assert un and un[0]["title"].startswith("SANKTIONSLISTE (UN-Sicherheitsrat): IVAN PETROV")
    preds = {c["predicate"]: c["object"] for c in un[0]["claims"]}
    assert preds["sanktioniert"].startswith("UN-Sicherheitsrat: DPRK") and preds["geburtsdatum"] == "1964-07-17"
    ofac = p.refdata.findings("ofac_sdn", "name", "Juan Ejemplo")
    assert ofac[0]["names"][0] == "Juan EJEMPLO" and any(c["object"] == "1971-03-05" for c in ofac[0]["claims"])
    assert p.refdata.findings("ofac_sdn", "employer", "Ejemplo Shipping S.A.")[0]["title"].endswith("EJEMPLO SHIPPING S.A.")
    eu = p.refdata.findings("eu_sanktionen", "name", "Anna Primerova")
    assert eu and "RUS" in eu[0]["snippet"] and "Namensgleichheit ist kein Treffer" in eu[0]["snippet"]
    assert not p.refdata.findings("eu_sanktionen", "name", "Erika Musterfrau")
    keys = {s.key for s in p.all_sources()}
    assert {"lokal_un_sanktionen", "lokal_ofac_sdn", "lokal_eu_sanktionen", "google_news", "bing_news", "handelsregister", "brave_search"} <= keys


def test_sanction_import_rejects_wrong_or_hostile_files(tmp_path):
    from personosint.refdata import RefDataError

    p = _service(tmp_path)
    hostile = tmp_path / "boese.xml"
    hostile.write_text('<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><CONSOLIDATED_LIST/>', encoding="utf-8")
    with pytest.raises(RefDataError, match="Dokumenttyp"):
        p.refdata.import_file("un_sanktionen", hostile)
    wrong = tmp_path / "falsch.xml"
    wrong.write_text(OFAC_XML, encoding="utf-8")
    with pytest.raises(RefDataError, match="Keine UN-Sanktionsliste"):
        p.refdata.import_file("un_sanktionen", wrong)


def test_handelsregister_runs_only_when_explicitly_selected(tmp_path):
    from personosint import deepsearch
    from test_v15_zusammenfuehrung import _case

    app, admin, anna, cid, sid = _case(tmp_path)
    p = app.state.platform
    anna.post(f"/api/cases/{cid}/entities/{sid}/identifiers", json={"kind": "employer", "value": "Beispiel GmbH"})
    default_plan = p.plan_search(cid, sid)
    assert default_plan and not any(k == "handelsregister" for k, _, _ in default_plan), "not in a search without explicit selection"
    assert any(k == "handelsregister" for k, _, _ in p.plan_search(cid, sid, ["handelsregister"])), "explicit selection still works"
    deep = deepsearch.plan(p, cid, sid, {})
    assert deep["queries"] and not any(q["source"] == "handelsregister" for q in deep["queries"]), "not in the deep search"
    meta = {s["key"]: s for s in anna.get("/api/meta").json()["sources"]}
    assert meta["handelsregister"]["manual_only"] is True and meta["google_news"]["manual_only"] is False, "UI leaves it unticked"
    watch = anna.post(f"/api/cases/{cid}/watches", json={"entity_id": sid, "sources": ["handelsregister", "google_news"], "interval_hours": 24})
    assert watch.status_code == 201, watch.text
    stored = p.db.one("SELECT sources FROM watches WHERE case_id = ?", (cid,))["sources"]
    assert stored == ["google_news"], "never in unattended monitoring"
