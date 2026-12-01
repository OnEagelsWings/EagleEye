# Die 14 versteckten Seiten: Nutzbarkeit und Sinn für das Büro

Stand 01.12.2026. Geprüft wurde, ob die Seite funktioniert (Tests der jeweiligen Builds, Aufruf im echten Browser), ob man
sie ohne Programmierkenntnisse bedienen kann (Knöpfe, Formulare) und ob sie etwas kann, das die heutige Fallakte nicht kann.
Von den ursprünglich 17 Seiten sind drei bereits übernommen: Darknet (Seite 8) und TED (Seite 5, Procurement/Public Money) als eigene Module im Menü, die Belegprüfung (Seite 15) wieder verlinkt. Bewertet werden die übrigen 14.

| Seite | Funktioniert | Bedienbar | Fachlicher Wert heute | Ergebnis |
|---|---|---|---|---|
| 1 Alte Fallansicht (364) | ja (Tests grün) | teilweise: KI-Wellen, Sprachsteuerung, Abruf-Kapseln, Darknet-Register | alles hat einen Nachfolger: Geführter Ablauf, Web-Belege, neues Darknet-Modul; Sprachsteuerung braucht ein nicht eingerichtetes Sprachmodell | entfernen |
| 2 KI-Ermittlungsbriefing | ja | nur „Vorlesen“ | Zusammenfassung geprüfter Fakten; ersetzt durch Arbeitsbericht und KI-Ermittlungsplan (498) | entfernen |
| 3 Operations (365) | ja | nein (keine Knöpfe) | Betriebsdaten für Entwickler; für das Büro genügt die Startdiagnose | entfernen |
| 4 Corporate Live Data (366) | ja | nein (reine Anzeige) | Firmendaten aus GLEIF (LEI) und SEC EDGAR über die alte Abrufwarteschlange; beide Quellen laufen heute als Quellen der Fallakte (GLEIF, SEC EDGAR) und in PersonOSINT (GLEIF) | entfernen |
| 6 Reference Intelligence (368) | ja | nein | US-Bundesanzeiger und Archiv-Metadaten; Sanktionslisten dort nur vorbereitet. Ersetzt durch den Abgleich mit den amtlichen Sanktionslisten (EU, UN, USA) | entfernen |
| 7 Crawler Production (369) | ja | nein | wiederkehrende Abrufe nach Zeitplan; die Idee „Quelle beobachten“ gibt es im Vault bereits als Beobachtung | entfernen |
| 9 Entity Resolution v2 (371) | ja | nein | zwei gute Regeln: Veto bei widersprüchlichen Kennungen (in der PersonOSINT-Vorsortierung über das Geburtsjahr bereits vorhanden) und **Abzug bei häufigen Namen (fehlte, jetzt in der Trefferbewertung übernommen)** | Regel übernommen, Seite entfernen |
| 10 Entity Resolution Eval (372) | ja | nein | Messwerkzeug für die Entwicklung | entfernen |
| 11 Analyst Graph (373) | ja | nein | ersetzt durch Netzwerkanalyse (492) | entfernen |
| 12 Case Workflow (374) | ja | nein („über die Schnittstelle einrichten“) | Budgets und Übergaben; Team-Zuordnung im Büro deckt den Bedarf | entfernen |
| 13 Sprache → Crawler (378) | ja | ja, aber ohne Spracherkennung wirkungslos | hängt an Seite 12 | entfernen |
| 14 /legacy (450) | ja | wie Seite 1 | bereits in Build 476 bewusst stillgelegt | entfernen |
| 16 Sicherung alt (479) | ja | nein (nur Text) | beschreibt die unverschlüsselte Sicherung per .bat; widerspricht der verschlüsselten Datensicherung | entfernen, samt `EAGLEEYE_SICHERUNG.bat` (unverschlüsselt). `EAGLEEYE_WIEDERHERSTELLEN.bat` bleibt: Sie spielt auch die verschlüsselten Büro-Sicherungen zurück |
| 17 Prüfcheckpoint 489 | ja | nein | doppelt zu „Arbeitsbericht & Prüfung“ | entfernen |

**Ergebnis:** Keine der 14 Seiten wird im Büroalltag gebraucht; 10 haben gar keine Bedienelemente. Übernommen wurde die Regel
„Abzug bei häufigen Namen“ aus Seite 9 (Trefferbewertung in PersonOSINT); das Widerspruchs-Veto gab es dort schon. Die Seiten selbst, ihre Schnittstellen und die nur von ihnen genutzten Dienste fallen im
Aufräumschritt weg (Liste: `docs/verschlankung/module.csv`, `adressen.csv`).

## Umsetzung (01.12.2026)

Alle 14 Seiten und ihre eigenen Schnittstellen sind aus der ausgelieferten Anwendung entfernt (`src/eagleeye/interfaces/web/retired500.py`,
Test `tests/test_retired500.py`: jede Adresse antwortet mit 404, kein Menü verlinkt sie). Die Seiten waren in bis zu 20
historischen Programmschichten jeweils neu definiert; die oberste Schicht nimmt sie deshalb zentral heraus. Die alte
Sicherungsseite (16) ist auch im Quelltext gelöscht, ebenso `EAGLEEYE_SICHERUNG.bat`. Dienste, die spätere Bausteine
mitbenutzen (z. B. der Fallablauf aus Build 374 für Dossier und Prüfungen), bleiben bis zum Entfernen der historischen
Schichten. Das Windows-Setup hat dafür einen eigenen Eintrag **Werkzeuge → Sicherung wiederherstellen** bekommen.

**Nachtrag:** Auch die alten Seiten 5 (Procurement/Public Money, Build 367) und 8 (Controlled Tor Gateway, Build 370) sind
entfernt. Ihre Aufgabe übernehmen die Module EU-Ausschreibungen (TED) und Darknet (Tor), die eigene Einstellungen und Abfragen haben.
Von den ursprünglich 17 versteckten Seiten bleibt nur die Belegprüfung (15), die wieder im Menü steht.
