"""Tiefenpaket A2/A3 und B: deutsche Presse, Handelsregister, Brave-Websuche.

* **Presse (Google News, Bing News):** öffentliche RSS-Feeds der Nachrichtensuche, deutsch eingestellt, Suche nach
  dem genauen Namen. Ein Treffer ist eine Erwähnung, kein Beleg; der Artikel selbst wird bei Bedarf als Web-Beleg
  gesichert.
* **Handelsregister:** die öffentliche Erweiterte Suche des gemeinsamen Registerportals der Länder. Nur auf
  ausdrückliche Anfrage (Suche nach einer Firma), höchstens ``HR_SEARCHES_PER_HOUR`` Suchen je Stunde – das Portal
  erlaubt höchstens 60 Abrufe je Stunde, eine Suche braucht drei. Personensuche bietet das Portal nicht.
* **Brave Search:** offizielle Such-Schnittstelle mit eigenem Schlüssel (kostenloses Monatsguthaben); führt die
  Suchanfragen („Dorks“) der Tiefenrecherche aus, wenn keine eigene SearXNG-Instanz eingetragen ist.
"""
from __future__ import annotations

import re
import threading
import time
import xml.etree.ElementTree as ET
from collections import deque
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qs, quote, urlencode, urljoin, urlsplit

from .sources import Http, Source, SourceError, _clean, api_key

# --------------------------------------------------------------------------- Presse (RSS)


def _rss_items(body: bytes) -> list[dict[str, str]]:
    head = body[:4096].lower()
    if b"<!doctype" in head or b"<!entity" in head:
        raise SourceError("Antwort ist kein Nachrichten-Feed (Dokumenttyp-Deklaration abgelehnt)")
    try:
        root = ET.fromstring(body)
    except ET.ParseError as exc:
        raise SourceError("Nachrichten-Feed nicht lesbar") from exc
    items = []
    for item in root.iter("item"):
        row: dict[str, str] = {}
        for child in item:
            tag = child.tag.rsplit("}", 1)[-1].casefold()
            row[tag] = (child.text or "").strip()
            if tag == "source" and child.get("url"):
                row["source_url"] = child.get("url", "")
        items.append(row)
    return items


def _date(text: str) -> str:
    try:
        return parsedate_to_datetime(text).date().isoformat()
    except (TypeError, ValueError, IndexError):
        return ""


def _press_finding(value: str, title: str, url: str, outlet: str, date: str, description: str, engine: str) -> dict[str, Any]:
    text = f"{title} {description}"
    mentioned = value.casefold() in text.casefold()
    return {"title": f"Presse: {_clean(title, 200)}", "url": url,
            "snippet": _clean(f"{outlet or 'Medium unbekannt'} · {date or 'Datum unbekannt'} · {description}", 400),
            "category": "Presse", "names": [value] if mentioned else [],
            "data": {"medium": outlet, "erschienen": date, "suchdienst": engine}}


def _phrase(value: str) -> str:
    return '"' + " ".join(value.replace('"', " ").split()) + '"'


def _google_news(src: Source, kind: str, value: str, http: Http) -> list[dict]:
    r = src.get(http, "https://news.google.com/rss/search?" + urlencode({"q": _phrase(value), "hl": "de", "gl": "DE", "ceid": "DE:de"}),
                {"Accept": "application/rss+xml, application/xml;q=0.9"})
    if r.status != 200:
        raise SourceError(f"HTTP {r.status}")
    out = []
    for it in _rss_items(r.body)[:20]:
        title, outlet = it.get("title", ""), it.get("source", "")
        if outlet and title.endswith(" - " + outlet):
            title = title[: -len(outlet) - 3]
        if not it.get("link", "").startswith("https://"):
            continue
        out.append(_press_finding(value, title, it["link"], outlet, _date(it.get("pubdate", "")), _clean(it.get("description", ""), 250), "Google News"))
    return out


def _bing_news(src: Source, kind: str, value: str, http: Http) -> list[dict]:
    r = src.get(http, "https://www.bing.com/news/search?" + urlencode({"q": _phrase(value), "format": "rss", "setlang": "de", "cc": "DE"}),
                {"Accept": "application/rss+xml, application/xml;q=0.9"})
    if r.status != 200:
        raise SourceError(f"HTTP {r.status}")
    out = []
    for it in _rss_items(r.body)[:20]:
        link = it.get("link", "")
        target = (parse_qs(urlsplit(link).query).get("url") or [""])[0] if "apiclick" in link else link
        if not target.startswith(("https://", "http://")):
            continue
        out.append(_press_finding(value, it.get("title", ""), target, it.get("source", ""), _date(it.get("pubdate", "")),
                                  _clean(it.get("description", ""), 250), "Bing News"))
    return out


# --------------------------------------------------------------------------- Handelsregister

HR_BASE = "https://www.handelsregister.de/rp_web/"
HR_SEARCHES_PER_HOUR = 15
_HR_LOCK = threading.Lock()
_HR_CALLS: deque[float] = deque()
REGISTER_RE = re.compile(r"\b(HRA|HRB|GnR|PR|VR|GsR)\s?(\d+(?:\s?[A-Z]{1,2})?)\b")


def _hr_slot() -> None:
    """Gleitendes Stundenfenster für das ganze Programm: Das Portal erlaubt höchstens 60 Abrufe je Stunde."""
    with _HR_LOCK:
        now = time.monotonic()
        while _HR_CALLS and now - _HR_CALLS[0] > 3600:
            _HR_CALLS.popleft()
        if len(_HR_CALLS) >= HR_SEARCHES_PER_HOUR:
            wait = int((3600 - (now - _HR_CALLS[0])) / 60) + 1
            raise SourceError(f"Handelsregister: höchstens {HR_SEARCHES_PER_HOUR} Suchen je Stunde (Nutzungsordnung des Portals) – "
                              f"nächste Suche in etwa {wait} Minuten möglich")
        _HR_CALLS.append(now)


class _FormParser(HTMLParser):
    """Liest Formulare (Felder mit Vorgabewerten, wie ein Browser sie senden würde), Links und Tabellenzeilen."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.forms: dict[str, dict[str, Any]] = {}
        #: (href, Text, id, onclick) – JSF-Navigation steckt in id/onclick, href ist dann „#“
        self.links: list[tuple[str, str, str, str]] = []
        self.rows: list[list[str]] = []
        self._form: dict[str, Any] | None = None
        self._select: dict[str, Any] | None = None
        self._textarea: str | None = None
        self._link: list[Any] | None = None
        #: Ergebniszeile (tr mit data-ri): Zellen in Dokumentreihenfolge wie BeautifulSoup find_all("td"),
        #: verschachtelte Tabellen (Firmenhistorie) eingeschlossen
        self._row: list[list[str]] | None = None
        self._row_depth = 0
        self._open_cells: list[int] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: (v or "") for k, v in attrs}
        if tag == "form":
            self._form = {"action": a.get("action", ""), "fields": [], "buttons": []}
            self.forms[a.get("id") or a.get("name") or f"form{len(self.forms)}"] = self._form
        elif tag == "a":
            self._link = [a.get("href", ""), "", a.get("id", ""), a.get("onclick", "")]
        elif tag == "tr":
            if self._row is not None:
                self._row_depth += 1
            elif "data-ri" in a:
                self._row, self._row_depth, self._open_cells = [], 0, []
        elif tag == "td" and self._row is not None:
            self._row.append([])
            self._open_cells.append(len(self._row) - 1)
        if self._form is None:
            return
        name = a.get("name", "")
        if tag == "input" and name:
            kind = a.get("type", "text").casefold()
            if kind in {"submit", "image", "button"}:
                self._form["buttons"].append((name, a.get("value", "")))
            elif kind in {"checkbox", "radio"}:
                if "checked" in a:
                    self._form["fields"].append((name, a.get("value", "on")))
            elif kind not in {"file", "reset"}:
                self._form["fields"].append((name, a.get("value", "")))
        elif tag == "button" and name:
            self._form["buttons"].append((name, a.get("value", "")))
        elif tag == "select" and name:
            self._select = {"name": name, "first": None, "chosen": None}
        elif tag == "option" and self._select is not None:
            value = a.get("value", "")
            if self._select["first"] is None:
                self._select["first"] = value
            if "selected" in a:
                self._select["chosen"] = value
        elif tag == "textarea" and name:
            self._textarea = name
            self._form["fields"].append((name, ""))

    def handle_endtag(self, tag: str) -> None:
        if tag == "select" and self._select is not None and self._form is not None:
            chosen = self._select["chosen"] if self._select["chosen"] is not None else self._select["first"]
            if chosen is not None:
                self._form["fields"].append((self._select["name"], chosen))
            self._select = None
        elif tag == "form":
            self._form = None
        elif tag == "a" and self._link is not None:
            self.links.append((self._link[0], " ".join(self._link[1].split()), self._link[2], self._link[3]))
            self._link = None
        elif tag == "td" and self._row is not None and self._open_cells:
            self._open_cells.pop()
        elif tag == "tr" and self._row is not None:
            if self._row_depth:
                self._row_depth -= 1
            else:
                self.rows.append([" ".join("".join(c).split()) for c in self._row])
                self._row, self._open_cells = None, []
        elif tag == "textarea":
            self._textarea = None

    def handle_data(self, data: str) -> None:
        if self._link is not None:
            self._link[1] += data
        if self._row is not None:
            for i in self._open_cells:
                self._row[i].append(data)


def _parse(html: str) -> _FormParser:
    parser = _FormParser()
    parser.feed(html)
    parser.close()
    return parser


def _hr_row(cells: list[str]) -> dict[str, str] | None:
    # Gericht und Registernummer stehen in der zweiten Zelle; nur dort suchen, sonst hängt sich der
    # Anfang des Firmennamens aus der Nachbarzelle an die Nummer („HRB 745715 DB“)
    text = cells[1] if len(cells) > 1 and REGISTER_RE.search(cells[1]) else " ".join(cells)
    reg = REGISTER_RE.search(text)
    if not reg or len(cells) < 4:
        return None
    court = re.search(r"Amtsgericht\s+(.+?)\s+(?:HRA|HRB|GnR|PR|VR|GsR)\b", text)
    return {"court": court.group(1).strip() if court else "", "register": f"{reg.group(1)} {reg.group(2)}", "name": cells[2] if len(cells) > 2 else "",
            "seat": cells[3] if len(cells) > 3 else "", "status": cells[4] if len(cells) > 4 else ""}


def _jsf_click(link: tuple[str, str, str, str]) -> tuple[str, list[tuple[str, str]], str] | None:
    """(Formular, Parameter, Link-ID) eines JSF/PrimeFaces-Befehlslinks aus seinem onclick, z. B.
    ``PrimeFaces.addSubmitParam('naviForm',{'naviForm:x':'naviForm:x','target':'y'}).submit('naviForm')``."""
    onclick = link[3]
    form = re.search(r"(?:addSubmitParam\(\s*|getElementById\(\s*)'([^']+)'", onclick)
    block = re.search(r"\{([^{}]*)\}", onclick)
    if not form or not block:
        return None
    params = re.findall(r"'([^']+)'\s*:\s*'([^']*)'", block.group(1))
    return (form.group(1), params, link[2]) if params else None


def handelsregister_search(session: Any, term: str) -> list[dict[str, str]]:
    """Erweiterte Suche: Startseite (Sitzung), Suchformular, Formular absenden, Ergebnistabelle lesen."""
    start = session.get(HR_BASE + "welcome.xhtml")
    if start.status != 200:
        raise SourceError(f"Handelsregister nicht erreichbar (HTTP {start.status})")
    home = _parse(start.text)
    links = [lk for lk in home.links if re.search(r"erweiterte suche|advanced search", lk[1], re.I)]
    plain = next((lk for lk in links if lk[0] and not lk[0].startswith(("#", "javascript"))), None)
    jsf = sorted((c for c in (_jsf_click(lk) for lk in links) if c and c[0] in home.forms), key=lambda c: ":" not in c[2])
    target = HR_BASE + "erweitertesuche.xhtml"
    if plain:
        page = session.get(urljoin(start.url or HR_BASE, plain[0]))
    elif jsf:
        # JSF-Befehlslink: Das zugehörige Formular wird mit den Parametern des Links abgeschickt (wie ein Klick im Browser)
        form_id, params, _ = jsf[0]
        nav = home.forms[form_id]
        page = session.post(urljoin(start.url or HR_BASE, nav["action"] or "welcome.xhtml"), nav["fields"] + params,
                            {"Referer": start.url or HR_BASE})
        target = page.url or target
    else:
        page = session.get(target)
    if page.status != 200:
        raise SourceError(f"Suchformular des Handelsregisters nicht erreichbar (HTTP {page.status})")
    form = _parse(page.text).forms.get("form")
    if not form or not any(n == "form:schlagwoerter" for n, _ in form["fields"]):
        raise SourceError("Suchformular des Handelsregisters hat sich geändert – bitte vorerst manuell suchen")
    fields = [(n, v) for n, v in form["fields"] if n not in {"form:schlagwoerter", "form:schlagwortOptionen"}]
    fields += [("form:schlagwoerter", term), ("form:schlagwortOptionen", "1")]
    button = next((b for b in form["buttons"] if b[0].endswith("btnSuche")), None)
    if button:
        fields.append((button[0], button[1] or "Suchen"))
    result = session.post(urljoin(page.url or target, form["action"] or target), fields, {"Referer": target})
    if result.status != 200:
        raise SourceError(f"Handelsregister-Suche abgelehnt (HTTP {result.status})")
    parsed = _parse(result.text)
    rows = [r for r in (_hr_row(c) for c in parsed.rows) if r]
    if parsed.rows and not rows:
        raise SourceError("Ergebnisliste des Handelsregisters hat sich geändert – bitte vorerst manuell suchen")
    return rows


class _Guarded:
    """Sitzung, die nur die freigegebenen Hosts der Quelle anspricht (wie Source.get)."""

    def __init__(self, inner: Any, hosts: tuple[str, ...]):
        self.inner, self.hosts = inner, hosts

    def _check(self, url: str) -> None:
        if (urlsplit(url).hostname or "") not in self.hosts:
            raise SourceError(f"Host {urlsplit(url).hostname} ist für das Handelsregister nicht freigegeben")

    def get(self, url: str, headers: dict[str, str] | None = None):
        self._check(url)
        return self.inner.get(url, headers)

    def post(self, url: str, fields: list[tuple[str, str]], headers: dict[str, str] | None = None):
        self._check(url)
        return self.inner.post(url, fields, headers)


def _handelsregister(src: Source, kind: str, value: str, http: Http) -> list[dict]:
    term = " ".join(value.split())
    if len(term) < 3:
        raise SourceError("Firmenname zu kurz (mindestens 3 Zeichen)")
    session_factory = getattr(http, "session", None)
    if not callable(session_factory):
        raise SourceError("Handelsregister braucht eine Sitzung mit Formularversand – in diesem Abrufweg nicht verfügbar")
    _hr_slot()
    out = []
    for row in handelsregister_search(_Guarded(session_factory(), src.hosts), term)[:25]:
        anchor = quote(f"{row['court']} {row['register']}".strip())
        out.append({"title": f"Handelsregister: {row['name'] or term} ({row['register']})",
                    "url": f"{HR_BASE}erweitertesuche.xhtml#{anchor}",
                    "snippet": _clean(f"Amtsgericht {row['court'] or '?'} · {row['register']} · Sitz {row['seat'] or '?'} · {row['status'] or ''}. "
                                      "Registerauszug (AD/CD) im Portal kostenlos abrufbar; Suche dort mit Registernummer."),
                    "category": "Wirtschaft", "names": [], "locations": [row["seat"]] if row["seat"] else [],
                    "data": {"organisation": row["name"], "registergericht": row["court"], "registernummer": row["register"],
                             "sitz": row["seat"], "status": row["status"], "ort": row["seat"]}})
    return out


# --------------------------------------------------------------------------- Brave Search (Schlüssel, kostenloses Guthaben)


def _brave(src: Source, kind: str, value: str, http: Http) -> list[dict]:
    key = api_key(http, src.key)
    if not key:
        raise SourceError("API-Schlüssel fehlt – Verwaltung → Quellen & Daten")
    r = src.get(http, "https://api.search.brave.com/res/v1/web/search?" + urlencode({"q": value[:400], "count": 20, "country": "DE",
                                                                                  "search_lang": "de", "safesearch": "off"}),
                {"Accept": "application/json", "X-Subscription-Token": key})
    if r.status == 402:
        raise SourceError("Brave: Guthaben dieses Monats aufgebraucht")
    if r.status != 200:
        raise SourceError(f"HTTP {r.status}")
    out = []
    for hit in ((r.json().get("web") or {}).get("results") or [])[:20]:
        link = str(hit.get("url") or "")
        if not link.startswith(("http://", "https://")):
            continue
        out.append({"title": f"Web: {_clean(hit.get('title') or link, 200)}", "url": link, "snippet": _clean(hit.get("description"), 500),
                    "category": "Web", "names": [], "data": {"suchmaschinen": "Brave", "dork": value[:300], "host": urlsplit(link).hostname or "",
                                                             "alter": str(hit.get("age") or "")[:40]}})
    return out


DEEP_SOURCES: list[Source] = [
    Source("google_news", "Presse Deutschland (Google News)", "Deutschsprachige Presseberichte, in denen der genaue Name vorkommt (Nachrichtensuche, RSS).",
           ("name", "employer"), ("news.google.com",), "Presse", 0.6, "Presse & Medien", _google_news,
           license="Überschriften und Anrisse gehören den Verlagen; nur als Hinweis, Artikel selbst sichern", reliability="C",
           docs="https://news.google.com/", rate_per_min=10, test_query=("name", "Olaf Scholz")),
    Source("bing_news", "Presse Deutschland (Bing News)", "Zweite Nachrichtensuche (andere Quellenauswahl als Google), RSS, deutsch eingestellt.",
           ("name", "employer"), ("www.bing.com",), "Presse", 0.6, "Presse & Medien", _bing_news,
           license="Überschriften und Anrisse gehören den Verlagen; nur als Hinweis, Artikel selbst sichern", reliability="C",
           docs="https://www.bing.com/news", rate_per_min=10, test_query=("name", "Olaf Scholz")),
    Source("handelsregister", "Handelsregister (Registerportal der Länder)",
           f"Aktuelle Eintragungen deutscher Firmen nach Firmenname: Registergericht, Registernummer, Sitz, Status. Höchstens "
           f"{HR_SEARCHES_PER_HOUR} Suchen je Stunde; keine Personensuche im Portal.",
           ("employer",), ("www.handelsregister.de",), "Wirtschaft", 1.1, "Wirtschaft & Register", _handelsregister,
           license="Amtliches Registerportal; höchstens 60 Abrufe je Stunde (Nutzungsordnung); keine Massenabfragen", reliability="A",
           docs="https://www.handelsregister.de/rp_web/information.xhtml", rate_per_min=0, test_query=("employer", "Deutsche Bahn AG")),
    Source("brave_search", "Websuche (Brave Search API)", "Führt die Suchanfragen der Tiefenrecherche über die Brave-Schnittstelle aus "
           "(eigener Schlüssel, kostenloses Monatsguthaben).", ("dork",), ("api.search.brave.com",), "Web", 0.6, "Websuche", _brave,
           requires_key=True, key_help="api-dashboard.search.brave.com → Konto anlegen → Tarif „Search“ mit monatlichem Gratisguthaben "
           "(Kreditkarte zur Bestätigung nötig) → „API Keys“ → Schlüssel hier eintragen.",
           license="Treffer gehören den jeweiligen Seiten; Nutzungsbedingungen der Brave Search API", cost="kostenloses Monatsguthaben, danach kostenpflichtig",
           reliability="D", docs="https://api-dashboard.search.brave.com/app/documentation/web-search/get-started", rate_per_min=20,
           test_query=("dork", '"Olaf Scholz" Hamburg')),
]
