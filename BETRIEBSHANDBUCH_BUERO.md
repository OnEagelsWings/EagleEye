# EagleEye im Büroalltag – Betriebshandbuch

Für kleine Detekteien, OSINT- und Intelligence-Büros (1–10 Personen). Stand: 16.11.2026,
Build 500 mit Büroverwaltung. Dieses Handbuch beschreibt, was die App heute kann – und wo
ihre Grenzen liegen.

## 1. Installieren und starten (Windows)

1. ZIP vollständig entpacken, z. B. nach `C:\EagleEye`.
2. `START_EAGLEEYE_PRO.bat` doppelklicken. Beim ersten Start wird die Laufzeitumgebung
   eingerichtet (einige Minuten), danach öffnet sich der Browser.
3. Beim allerersten Start legst du das Konto der **Büroleitung** an (alle Rechte).
4. Die Arbeitsdaten liegen getrennt vom Programmordner (siehe Startmeldung). Ein Update
   ersetzt den Programmordner, nicht die Daten.

Nach der Anmeldung öffnet sich das **Büro**. Es ist ab jetzt die Startseite.

**Bedienung:** Links steht immer dieselbe Seitenleiste. Oben der aktuell geöffnete Auftrag
(Aktenzeichen, Titel, Stand) mit einer Auswahl, um zu einem anderen offenen Auftrag zu wechseln.
Darunter die Bereiche **Büro, Auftrag, Recherche, Belege, Auswertung, Bericht** und
**Weitere** (alle Werkzeuge, klassische Fallübersicht, Mein Konto) sowie „Abmelden“.
Mit der Tab-Taste erreichst du zuerst „Zum Inhalt springen“.

## 2. Einmal einrichten (Büroleitung)

**Büro → Einstellungen**

| Feld | Wofür |
|---|---|
| Name, Anschrift, Kontakt | Briefkopf von Bericht und Leistungsnachweis |
| Fußzeile für Berichte | z. B. „Vertraulich – nur für den genannten Empfänger bestimmt.“ |
| Standard-Stundensatz, Kilometersatz | Vorgabe für neue Aufträge und Fahrtkosten |
| Umsatzsteuer | Regelbesteuerung (Satz) oder Kleinunternehmer (§ 19 UStG) |
| Präfix für Aktenzeichen | z. B. `DA` → `DA-2026-0001` |
| Aufbewahrung nach Abschluss | Vorgabe 36 Monate – an das eigene Löschkonzept anpassen |

**Büro → Team**: Mitarbeitende mit Anmeldename, Anzeigename, Rolle und Startpasswort
anlegen. Rollen im Büro:

| Rolle | Darf |
|---|---|
| Büroleitung | alles, sieht alle Aufträge, Einstellungen, Team, Löschung |
| Ermittler/in | Aufträge anlegen, in zugeordneten Aufträgen recherchieren und buchen |
| Prüfer/in | Befunde zugeordneter Aufträge prüfen (Vier-Augen) |
| nur lesen | zugeordnete Aufträge ansehen |

Wer welchen Auftrag sieht, legst du in der **Auftragsakte → Team dieses Auftrags** fest
(Fallleitung, Ermittler/in, Analyst/in, Prüfer/in, Berichtsautor/in, nur lesen).

**Büro → Einstellungen → Beweissicherung (Web-Belege)**

| Feld | Wofür |
|---|---|
| Zeitstempeldienst (RFC 3161) | Vorgabe `http://timestamp.digicert.com` (kostenlos). Für qualifizierte Zeitstempel nach eIDAS die Adresse eines qualifizierten Anbieters eintragen. An den Dienst geht nur eine Prüfsumme. |
| Browser für Seitenbilder | Leer lassen: EagleEye nimmt das vorhandene Microsoft Edge (oder Chrome). Nur bei abweichender Installation den Pfad zu `msedge.exe`/`chrome.exe` eintragen. |

Konten: Jede Person ändert ihr Passwort unter **Büro → Mein Konto**. Die Büroleitung kann
unter **Team** ein Passwort zurücksetzen (die Person muss beim nächsten Anmelden ein eigenes
wählen) und Konten sperren – gesperrte Konten werden sofort abgemeldet.

## 2a. Der Arbeitsplatz (Startseite)

Nach dem Anmelden öffnet sich der **Arbeitsplatz**:

- oben die Suche über alle Aufträge (Aktenzeichen, Mandant, Titel) und **+ Neuer Auftrag**;
- **Weiterarbeiten**: je offenem Auftrag eine Karte mit Stand, Abgabefrist, Fortschritt der Arbeitsliste und den
  nächsten Schritten (Weiterarbeiten, Recherche, Beleg sichern, Befunde, Bericht). Solange die Auftragsprüfung offen ist,
  führt die Karte direkt dorthin;
- **Braucht Aufmerksamkeit**: offene Prüfungen, Fristen, Budget, überfällige Rechnungen, Sicherung;
- **Werkzeuge** nach Arbeitsschritt (Recherchieren, Belegen, Auswerten, Berichten) für den gewählten Auftrag;
- darunter alle Aufträge als Tabelle.

## 3. Ein Auftrag von Anfang bis Ende

### 3.1 Auftrag anlegen
**Büro → Neuen Auftrag anlegen.** Mandant wählen oder neu erfassen, Titel, Auftragsart,
Auftrag und Zweck, Rechtsgrundlage (mit Erläuterung), Eingang, Abgabefrist, Honorar
(Stundensatz oder Pauschale, optional Budget-Obergrenze), Ergebnisempfänger und
Empfängerstufe des Berichts. Fall und Auftragsakte entstehen in einem Schritt, das
Aktenzeichen wird fortlaufend vergeben.

### 3.2 Auftragsprüfung (Pflicht vor der Recherche)
Schützt Zielpersonen vor Missbrauch der Ergebnisse und dich vor einer Mitverantwortung.

- Fragen zu persönlicher Beziehung, Schutzsuche, Schutzanordnung/Auskunftssperre,
  Anschriftenermittlung ohne Anspruch, freiwilligem Kontaktabbruch (nur Vermisstensuche),
  geprüfter Identität des Auftraggebers. **„Unklar“ zählt als Warnsignal.**
- Warnsignal → Annahme nur mit schriftlicher Begründung (mindestens 30 Zeichen) durch die
  Fallleitung oder Büroleitung.
- Bekannte Schutzanordnung oder Auskunftssperre → **nur Ablehnung möglich**, außer ein
  Gericht oder eine Behörde ist Auftraggeber.
- Checkliste Identitätsprüfung (Ausweis eingesehen – keine Kopie ohne Rechtsgrundlage,
  Vollmacht, Anspruchsunterlagen, Zweck, Ergebnisempfänger).

Bis zur Annahme – und wieder nach Abschluss, Ablehnung oder Anhalten – sperrt EagleEye für
diesen Fall Web-Sicherungen und Live-Abfragen über die Quellen-Adapter. Suchlinks, die du
selbst im Browser öffnest, kann die App nicht sperren. Taucht später ein
Warnsignal auf (z. B. Hinweis auf ein Frauenhaus): **Auftragsakte → Warnsignal melden**.
Der Auftrag ruht, bis die Prüfung wiederholt ist.

### 3.3 Arbeitsliste der Auftragsart
Jede Auftragsart (Due Diligence, Hintergrundprüfung, Wirtschaftsermittlung, Personen- oder
Anschriftenermittlung, Vermisstensuche, Online-Recherche) bringt eine feste Arbeitsliste mit, die
in der Auftragsakte steht. Jeder Punkt hat einen Link zum passenden Werkzeug und wird als
**erledigt** oder **entfällt** (mit kurzer Begründung) markiert. Das Büro zeigt den Fortschritt
(z. B. „4/11“). Im Mandantenbericht erscheint die Liste als **Prüfumfang**: geprüft, nicht geprüft
oder entfällt mit Grund – so ist für den Mandanten nachvollziehbar, was geprüft wurde und was nicht.

### 3.4 Recherchieren
**Auftragsakte → Zur Recherche** öffnet den geführten Arbeitsablauf dieses Falls:

1. Webseiten und PDFs als Beleg sichern (WARC mit SHA-256, Haupttext, frühere Fassungen
   über das Internet Archive). **OPSEC:** Der Abruf geht von eurer Internetverbindung aus;
   die Gegenseite sieht eure IP-Adresse. EagleEye anonymisiert nicht – bei Bedarf eine
   eigene, dafür vorgesehene Verbindung verwenden.
   Beim Sichern zwei Zusätze (siehe 3.4.1): **Zeitstempel** (Vorgabe an) und **Seitenbild**.
2. Dokumente importieren (PDF, Word, Scans mit Texterkennung), Extraktion prüfen.
3. Befunde schreiben – jeder Befund hängt an seiner Originalfundstelle – und mit einer
   **Schutzklasse** versehen: offen, intern, besonders schutzwürdig (Art. 9/10 DSGVO).
4. Befunde prüfen (selbst oder durch ein zweites Konto).
5. Quellenunabhängigkeit, Entitäten-Abgleich und Netzwerkanalyse nutzen.
6. Dateien lokal auswerten (Metadaten, Texterkennung, Video, Datenträgerspuren): im Startmenü **7 Analyse-Arbeitsplatz**,
   den Befund danach in der Fallakte unter **Auswertung → Analysewerkzeuge** als Quelldokument übernehmen.

Suchbegriffe (Namen) werden in Formularen übertragen, nicht in der Adresszeile – sie
landen nicht im Browserverlauf.

#### 3.4.1 Zeitstempel, Seitenbild und Prüfpaket

- **Unabhängiger Zeitstempel (RFC 3161).** EagleEye schreibt zu jedem Web-Beleg ein kurzes
  *Beweismanifest* (Fall, Adresse, Abrufzeit, SHA-256 der WARC-Datei, der Serverantwort und
  des Seitenbilds) und lässt dessen Prüfsumme von einem Zeitstempeldienst signieren. Damit
  ist belegt, dass genau diese Sicherung zu diesem Zeitpunkt vorlag – auch gegenüber Dritten,
  die EagleEye nicht vertrauen. Der Dienst sieht nur die Prüfsumme, keine Adresse und keinen
  Inhalt. Die Antwort wird vor dem Speichern geprüft (Signatur, Prüfsumme, Einmalwert,
  Zertifikat für Zeitstempel). War der Dienst nicht erreichbar, bleibt die Sicherung
  vollständig; der Knopf **Zeitstempel einholen** in der Liste holt ihn nach. Ein später
  eingeholter Stempel wird als „nachträglich“ gekennzeichnet.
- **Seitenbild.** Auf Wunsch nimmt EagleEye mit dem vorhandenen Edge (unsichtbar, ohne
  Anmeldung, mit frischem Profil) ein Bild der ganzen Seite auf – sinnvoll bei Seiten, die
  erst im Browser entstehen (Soziale Netzwerke, Shops). **OPSEC:** Der Browser lädt die Seite
  mit allen eingebundenen Inhalten; auch Werbe- und Statistikanbieter sehen den Abruf. Ein
  Filter lässt nur öffentliche Adressen auf Port 80/443 zu und nur Server, die die Seite selbst
  anfordert: Die Seite kann den Browser weder ins Büronetz (Router, Drucker, NAS) schicken
  noch laufen Hintergrunddienste des Browsers mit. Gesperrte Anfragen werden in der Liste
  gezählt. Wird ein Seitenbild später ergänzt, zeigt es den *heutigen* Stand der Seite; der
  vorhandene Zeitstempel wird dann automatisch durch einen neuen ersetzt.
- **Prüfpaket.** Je Web-Beleg als ZIP: WARC-Datei, Seitenbild, Manifest, Zeitstempel
  (`.tsr`), Zertifikatskette, Prüfsummen und eine Anleitung, wie man alles ohne EagleEye
  nachprüft (`certutil -hashfile …`, `openssl ts -verify …`). Das Paket ist für Anwalt,
  Gericht oder Gutachter gedacht.
- Im **Mandantenbericht** steht beim Quellenverzeichnis, ob ein Seitenbild und ein gültiger
  Zeitstempel vorliegen.

Was das nicht leistet: Ein Zeitstempel belegt den Zeitpunkt der Sicherung, nicht die
Richtigkeit des Inhalts. Ein einfacher (nicht qualifizierter) Zeitstempel unterliegt der
freien Beweiswürdigung.

#### 3.4.2 EU-Ausschreibungen (TED)

**Recherche → EU-Ausschreibungen (TED)** durchsucht das Amtsblatt der EU für öffentliche Aufträge:
eine Firma als **Gewinner** von Aufträgen, als **Auftraggeber** oder **überall** im Text, wahlweise
nur für ein Land (z. B. `DEU`) und einen Zeitraum. Jede Zeile zeigt Datum, Bekanntmachung,
Auftraggeber, Gewinner und, soweit veröffentlicht, den Wert. **Als Web-Beleg sichern** übernimmt
die amtliche Bekanntmachung mit WARC-Datei, Zeitstempel und Prüfpaket in die Akte. Erfasst sind
Aufträge oberhalb der EU-Schwellenwerte; ein Treffer belegt einen veröffentlichten Auftrag,
keine Zahlung. Jede Suche wird mit Trefferliste in der Akte dokumentiert.

#### 3.4.3 Darknet (Tor)

**Recherche → Darknet (Tor)** – ab Werk ausgeschaltet.

1. **Tor auf dem Rechner:** Tor Browser öffnen (Port 9150) oder den Tor-Dienst installieren (Port 9050).
   EagleEye nutzt nur diesen lokalen Tor-Zugang, für jeden Fall über eine eigene Tor-Verbindung.
2. **Einschalten (Büroleitung):** „Einstellungen“ → Port wählen, „eingeschaltet“ anhaken,
   `DARKNET FREIGEBEN` eintippen. „Verbindung prüfen“ zeigt, ob Tor läuft und ein Onion-Dienst antwortet.
3. **Suchen:** Suchbegriff eingeben; gesucht wird über Ahmia (eine Tor-Suchmaschine, die bekannte
   Missbrauchsseiten ausfiltert). Ahmia sieht den Begriff, nicht die IP-Adresse des Büros.
4. **Quelle vorschlagen:** Onion-Adresse, Name, Art und Begründung. Geprüft wird die Prüfsumme der
   Adresse (nur gültige v3-Adressen).
5. **Freigeben oder sperren (Büroleitung):** Abgerufen wird nur von freigegebenen Quellen.
6. **Seite sichern:** Die Seite wird über Tor als Beleg „Darknet (Tor)“ gespeichert – WARC-Datei,
   SHA-256, Text; Zeitstempel und Prüfpaket wie bei Web-Belegen. Es werden **nur Textseiten**
   gesichert: keine Bilder, keine Skripte, keine PDFs, kein Seitenbild.

Die Dienstanweisung steht auf der Seite: nur im angenommenen Auftrag, nur lesen, nichts kaufen
oder herunterladen, kein Kontakt. Bei Darstellungen von Kindesmissbrauch sofort abbrechen, nichts
sichern, Büroleitung informieren, Meldung an Polizei bzw. jugendschutz.net.

#### 3.4.4 Personenrecherche in der Tiefe (PersonOSINT)

Die Personenrecherche ist **Teil der Fallakte**: im Auftrag Menü **Recherche → Personenrecherche**
(oder die Kachel auf dem Arbeitsplatz). Eine eigene Anmeldung gibt es nicht – wer in der Fallakte
angemeldet ist, ist es auch hier. Die Startmenü-Einträge *PersonOSINT* und *PersonOSINT als Server*
entfallen; das Setup entfernt sie.

- **Beginnen.** Beim ersten Öffnen zeigt die Seite Zweck und Rechtsgrundlage des Auftrags;
  **Personenrecherche beginnen** legt den Personenfall an (Titel = Aktenzeichen und Auftragstitel).
  Beginnen kann, wer am Auftrag recherchieren darf. Danach öffnet der Menüpunkt den Fall direkt.
- **Wer sieht was.** Zugriff hat, wer Zugriff auf den Auftrag hat – geprüft bei jedem Abruf. Wird
  jemand aus dem Auftrag genommen, ist die Personenrecherche für ihn sofort zu. Rollen kommen aus
  der Fallakte (Büroleitung = Verwaltung, Ermittler/in = Recherche, Prüfer/in = Prüfen, Lesen = Lesen).
- **Netz nur bei freigegebenem Auftrag.** Suche, Folgesuchen, Tiefenrecherche, Überwachung und
  Beweissicherung fragen das Netz nur an, solange der Auftrag angenommen und offen ist – dieselbe
  Sperre wie überall in der Fallakte, auch für Läufe im Hintergrund. Notizen, Prüfen und Export
  bleiben möglich.
- **In die Akte übernehmen.** Im Fallkopf **⇪ In die Akte übernehmen**: bestätigte Treffer mit
  öffentlicher HTTPS-Adresse werden *ungeprüfte Suchhinweise* der Akte (Recherche → Suchhinweise),
  höchstens 50 je Durchgang, Doppelte werden übersprungen. Identitäten, Belege und
  Prüfentscheidungen gehen nicht mit – die prüft ihr in der Akte wie jeden anderen Hinweis.
- **Zurück.** **↩ Zur Auftragsakte** im Fallkopf, **← Arbeitsplatz** oben rechts.
- **Was die Fallakte führt**, ist in der Personenrecherche gesperrt: Anmeldung, Passwort und
  Zwei-Faktor (Mein Konto), Benutzer (Büro → Team), Team eines Auftrags, freie neue Fälle,
  eigene Sicherungen, Löschen.
- **Sicherung und Löschung.** Die Daten liegen im Arbeitsordner der Fallakte (`data\personen`) und
  sind in der verschlüsselten Büro-Sicherung enthalten. Wird der Auftrag endgültig gelöscht, geht
  die Personenrecherche mit (Personen, Treffer, Fotos, Belege; Protokolltexte geschwärzt, freier
  Speicher überschrieben).
- **Bisherige Einzelinstallation.** Gab es auf dem Rechner schon PersonOSINT, übernimmt die Fallakte
  beim ersten Öffnen eine **Kopie** dieser Fälle (das Original bleibt unberührt). Sie erscheinen bei
  Konten mit gleichem Benutzernamen; die Büroleitung sieht alle nicht vertraulichen.
- Der **EagleEye Vault** bleibt eine eigene, verschlüsselte Station mit eigener Anmeldung.

Seit dieser Version gibt es in der Personenrecherche zusätzlich:

| Quelle | Was sie liefert | Grenzen |
|---|---|---|
| **Benutzernamen-Suche (viele Plattformen)** | Auf welchen von gut 700 Plattformen ein Benutzername vergeben ist (Foren, soziale Netzwerke, Spiele, Technik, Kleinanzeigen) | Gleicher Name heißt nicht gleiche Person. Die Statuszeile nennt, wie viele Plattformen nicht prüfbar waren (Sperre, Captcha) – „nicht prüfbar“ heißt nie „kein Konto“. Plattformen, deren Mitgliedschaft Gesundheit, Religion oder Sexualleben verrät (Art. 9 DSGVO), sind ausgeschlossen. |
| **Presse Deutschland (Google News, Bing News)** | Presseberichte, in denen der genaue Name oder die Firma vorkommt | Nur Überschrift und Anriss; den Artikel selbst als Web-Beleg sichern. |
| **Handelsregister** | Zu einer **Firma**: Registergericht, Registernummer, Sitz, Status | Nur einzeln (bei der Firma „Suchen“), höchstens 15 Suchen je Stunde – das Portal erlaubt 60 Abrufe je Stunde. Personensuche bietet das Portal nicht: Firma suchen, Auszug (AD) im Portal öffnen. |
| **Sanktionslisten UN, USA (OFAC), EU** | Abgleich mit den amtlichen Listen, mit Aliasnamen und Geburtsdatum | Einmal laden unter **Verwaltung → Quellen & Daten** (Knopf „Herunterladen“); danach wird lokal gesucht, nichts verlässt den Rechner. Namensgleichheit ist kein Treffer. Lädt die EU-Liste nicht, die Datei nach kostenloser EU-Anmeldung herunterladen und hochladen. |
| **Websuche über Brave** | Führt die Suchanfragen der Tiefenrecherche aus | Eigener Schlüssel nötig (kostenloses Monatsguthaben, Kreditkarte zur Bestätigung): api-dashboard.search.brave.com → Schlüssel unter **Quellen & Daten** eintragen. Wird nur genutzt, wenn keine eigene SearXNG-Instanz eingetragen ist. |
| **UK Companies House** | Funktionen von Personen in britischen Firmen | Kostenloser Schlüssel: developer.company-information.service.gov.uk → „Create an application“ → REST-Schlüssel unter **Quellen & Daten**. |

**Folgesuchen gesammelt freigeben.** Aus bestätigten Treffern entstehen Vorschläge (neuer
Benutzername, Firma, Domain …). Neben der einzelnen Freigabe gibt es **Alle freigeben & suchen**:
höchstens 10 Vorschläge je Klick, das Handelsregister nie dabei, die Freigabe steht im Protokoll.
Die Tiefenrecherche verfolgt starke neue Spuren – jetzt auch Firmen – selbständig bis zur
eingestellten Tiefe.

**Geführte Recherchewege** (Links, nichts wird automatisch abgefragt): Insolvenzbekanntmachungen
(Name mit Sitz oder Wohnort; Einträge werden nach sechs Monaten gelöscht), Unternehmensregister
und Bundesanzeiger.

### 3.5 Zeit, Auslagen, Wiedervorlagen
In der Auftragsakte:

- **Zeit buchen**: Datum, Dauer (`1,5` oder `1:30`), Tätigkeit, Beschreibung, abrechenbar ja/nein.
- **Auslage buchen**: Fahrtkilometer (mit km-Satz) oder Betrag (Gebühren, Datenbankabfragen, Reisekosten).
- Falsche Einträge werden **storniert** (mit Grund), nicht gelöscht – sie bleiben durchgestrichen sichtbar.
- **Wiedervorlagen** mit Datum. Fällige und überfällige erscheinen im Büro unter „Braucht Aufmerksamkeit“.
- Ab 80 % des Budgets warnt das Büro.

### 3.6 Abrechnung und Rechnung
Einmalig unter **Büro → Rechnungen → Rechnungsangaben** Steuernummer (oder USt-IdNr.), IBAN,
BIC, Bank, Zahlungsziel und den Präfix der Rechnungsnummer eintragen; Name und Anschrift des
Büros stehen in den Einstellungen, die Anschrift des Mandanten in der Mandantenliste.

In der Auftragsakte zeigt **Abrechnung**, was noch nicht abgerechnet ist, und die Positionen der
nächsten Rechnung (Zeit je Tätigkeit × Stundensatz bzw. das Pauschalhonorar einmalig,
Fahrtkilometer, Auslagen). **Rechnung erstellen** vergibt die nächste fortlaufende Nummer
(z. B. `RE-2026-0001`), sperrt die abgerechneten Einträge und erzeugt die Rechnung als PDF mit
den Angaben nach § 14 UStG und dem Leistungsnachweis als Anlage. Fehlt eine Pflichtangabe, sagt
die App, welche – eine unvollständige Rechnung entsteht nicht.

- **Korrektur:** „stornieren“ erzeugt eine Stornorechnung mit eigener Nummer; die Nummern
  bleiben lückenlos, die Einträge werden wieder frei und können neu abgerechnet werden.
- **Zahlung:** „als bezahlt vermerken“. Überfällige Rechnungen erscheinen im Büro unter
  „Braucht Aufmerksamkeit“.
- **Buchhaltung:** Büro → Rechnungen zeigt das Rechnungsausgangsbuch je Jahr (netto, brutto,
  bezahlt, offen) und exportiert es samt Positionen als CSV.

Die steuerliche Einordnung (Umsatzsteuer, Kleinunternehmer, Aufbewahrung der Rechnungen) bitte
mit der Steuerberatung abstimmen.

### 3.7 Bericht und Leistungsnachweis
- **Bericht für Mandant (PDF)**: Briefkopf, Empfänger, Aktenzeichen, Auftrag, Ergebnisse
  mit nummerierten Quellenangaben, Methodik und Grenzen, Quellenverzeichnis mit Abrufzeit
  und SHA-256. Enthalten sind nur Befunde, die für die Empfängerstufe freigegeben sind:
  - *Mandant*: geprüfte Befunde mit Schutzklasse „offen“,
  - *Behörde/Gericht*: von einem zweiten Konto geprüfte Befunde mit unveränderter Quelle,
  - *intern*: alles (nicht zur Weitergabe).
  Was zurückgehalten wird, zeigt die Auftragsakte – nicht die Kopie des Mandanten.
- **Leistungsnachweis (PDF/CSV)**: Zeiten, Auslagen, Honorar, Umsatzsteuer. Er ist
  **keine Rechnung**; die Rechnung entsteht unter „Abrechnung“ (Abschnitt 3.6).
- **Büro → Zeiten für die Buchhaltung**: alle Zeiten eines Monats als CSV (für Excel).

### 3.8 Abschließen und löschen
- **Stand ändern → Abgeschlossen**: ab heute läuft die Aufbewahrungsfrist.
- Nach Fristablauf erscheint der Auftrag im Büro unter „Löschung prüfen“.
- **Löschung vorbereiten** (nur Büroleitung) zeigt, was gelöscht wird. Bestätigung durch
  Abtippen des Aktenzeichens. Vor Fristablauf nur mit Begründung (z. B. Löschverlangen).
- Vorher werden alle Datenbanken nur gelesen. Ist eine nicht lesbar, wird **nichts** gelöscht und
  die Vorschau nennt die Datei.
- Bricht die Löschung ab (z. B. Datei gesperrt), ist der Löschauftrag vermerkt: Das Büro meldet
  „Löschung unvollständig“, im **Löschprotokoll → Löschung fortsetzen** wird sie zu Ende geführt.
- Dateien, die den Fall nur im Inhalt erwähnen (z. B. gemeinsame Übersichten), werden nicht
  gelöscht, sondern in Vorschau und Löschprotokoll zur Prüfung aufgeführt.
- Gelöscht werden alle Inhalte des Falls in allen Datenbanken, Dokument- und Berichtsdateien; freie
  Datenbankseiten werden überschrieben. Bestehen bleiben: der Mandant in der
  Mandantenliste, das Löschprotokoll (nur Aktenzeichen, Daten, Umfang) und Einträge in
  zwei fallübergreifend verketteten Protokollen (nur Kennungen) – das Löschprotokoll
  weist sie aus.
- **Frühere Sicherungen enthalten den Fall weiterhin**, bis sie ersetzt werden.

## 4. Datensicherung

**Verschlüsselt per Knopfdruck (empfohlen):** Büro → **Datensicherung** (nur Büroleitung).

1. Einmalig unter „Einstellungen“ den Sicherungsordner festlegen – am besten ein externes
   Laufwerk, z. B. `E:\EagleEye-Sicherung`. Ohne Angabe liegt er neben dem Arbeitsordner.
2. Sicherungspasswort (mindestens 12 Zeichen) zweimal eingeben, bestätigen, dass es getrennt
   aufbewahrt wird, und „Verschlüsselte Sicherung erstellen“. EagleEye muss dafür nicht
   geschlossen werden.
3. Die Datei `EagleEye-Sicherung_….eebak` ist mit AES-256 verschlüsselt. Ohne Passwort ist sie
   nicht lesbar – und nicht wiederherstellbar. Das Passwort wird nirgends gespeichert.
4. **Prüfen:** In der Liste „prüfen“ wählen und das Passwort eingeben. EagleEye entschlüsselt
   probeweise und vergleicht jede Datei mit ihrer Prüfsumme.
5. Es werden die letzten N Sicherungen aufbewahrt (Einstellung), ältere werden entfernt.
6. Ist die letzte Sicherung älter als das eingestellte Intervall (Vorgabe 7 Tage), erinnert das
   Büro unter „Braucht Aufmerksamkeit“.

**Wiederherstellen:** EagleEye schließen, im Startmenü **EagleEye → Werkzeuge → Sicherung
wiederherstellen** starten (ZIP-Fassung: `EAGLEEYE_WIEDERHERSTELLEN.bat`), die
`.eebak`-Datei wählen, im Fenster das Passwort eingeben und einen Zielordner wählen. Es entsteht
ein neuer Arbeitsordner; der bisherige bleibt unverändert. Alle Anmeldungen müssen danach neu
erfolgen.

Empfehlung: wöchentlich sichern, eine Kopie außer Haus aufbewahren, die Wiederherstellung einmal
im Quartal ausprobieren.

## 5. Was EagleEye nicht ist

- Keine Buchhaltungssoftware: Rechnungen und das Rechnungsausgangsbuch gehen als PDF/CSV an die Buchhaltung.
- Keine Anonymisierung von Abrufen.
- Keine automatische Wahrheitsfeststellung: KI-Vorschläge, Treffer und Beziehungen bleiben
  Hinweise, bis ein Mensch sie am Original geprüft hat.
- Kein zertifiziertes forensisches Produkt. Die App zeigt den Hinweis „Entwicklungsstand:
  keine Produktivfreigabe“. Vor dem Einsatz mit echten personenbezogenen Daten:
  Sicherungs- und Wiederherstellungsprobe auf dem Zielrechner, Festplattenverschlüsselung,
  eigenes Verzeichnis von Verarbeitungstätigkeiten und Löschkonzept.

## 6. Kurz: der Tagesablauf

1. Büro öffnen → „Braucht Aufmerksamkeit“ abarbeiten (Prüfungen, Fristen, Wiedervorlagen).
2. Im Auftrag recherchieren, Belege sichern, Befunde schreiben und prüfen.
3. Zeiten und Auslagen sofort buchen.
4. Bericht und Leistungsnachweis erzeugen, Auftrag abschließen.
5. Freitags verschlüsselt sichern (Büro → Datensicherung).
