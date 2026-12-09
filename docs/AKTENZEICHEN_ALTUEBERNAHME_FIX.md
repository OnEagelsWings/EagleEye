# Aktenzeichen und Altübernahme – interne Korrektur

Basis: 01b79e8b2bd02eb622c68c77105c103f5f3c1638. Keine Freigabe zur Produktion.

## Aktenzeichen
Neue Referenzen verwenden bewusst EE-YYYY-Nnnnn statt EE-YYYY-nnnn. Historisch gelöschte Nummern sind nicht vollständig rekonstruierbar; deshalb getrennter Nummernkreis. Transaktionale Datenbankreservierung, eindeutiger Index für neue Nummern, Zähler bleibt bei Löschung erhalten. Fehlgeschlagene Fallanlage darf eine Nummer verbrauchen. Sicherung enthält den Zähler; beim Einspielen in eine bestehende Datenbank wird der Höchststand zusammengeführt, nicht zurückgesetzt. Eine veraltete Sicherung in eine neue unabhängige Datenbank kennt spätere Vergaben nicht; Kopien dürfen nicht parallel als unabhängige produktive Nummernvergabestellen betrieben werden.

Bestandsnummern und Exporte werden nicht verändert. Der administrative GET-Endpunkt /api/admin/case-reference-report liefert einen Prüfbericht über aktuelle doppelte Referenzen mit internen Fall-IDs. Keine Titel oder Inhalte. Eine manuelle, dokumentierte Bestandsbereinigung ist ein separater Auftrag.

## Altübernahme
Nur bei vollständig beendeter Altinstallation; keine automatische Übernahme einer WAL/SHM/Journal-Datei. SQLite-Original und Schlüssel bleiben unverändert. Zwischenordner neben Ziel: <ziel>.legacy-staging. UEBERNAHME.json protokolliert Quelle, erwarteten Bestand und Status copying/verified. Beim Wiederanlauf werden passende Dateien anhand SHA-256 wiederverwendet; unvollständige Dateien werden erneut kopiert. Bei verändertem Original oder unbekanntem Ziel: Abbruch, keine Überschreibung. Aktivierung erst nach Inventar-/Hashvergleich, SQLite-Integritäts- und Fremdschlüsselprüfung sowie Prüfung referenzierter Dateien, durch Umbenennung auf demselben Dateisystem. Backups und Lockdateien sind wie bisher nicht Teil der Übernahme. Historisches UEBERNOMMEN.txt wird nicht als neue Integritätsprüfung ausgegeben. Ein unmarkiertes, nichtleeres Ziel mit vorhandener Altquelle muss manuell geprüft werden. Keine automatische Löschung solcher Daten.

Die Altinstallation muss geschlossen bleiben; der Zwischenordner ist genauso vertraulich wie das Original. Dateihashes sind keine externe Echtheitsprüfung, keine Signatur und kein Beweis gegen einen gleichzeitigen böswilligen Austausch. Windows-Dateisperren, PostgreSQL, echte Daten, vollständige Anwendungsintegration und unabhängige Abnahme sind offen.

## Lokale Regressionstests
python -m pytest -q tests/test_case_integrity_regressions.py
Ausschließlich synthetische Dateien, echte unabhängige SQLite-Verbindungen, gezielter Kopierabbruch. Tests des neuen Modulcodes mit kleinem Database-Vertragsadapter, keine vollständige Anwendungsabnahme.
