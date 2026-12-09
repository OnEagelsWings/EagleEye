# Öffentliche Sach- und Vergaberecherche – interner Arbeitsstand

Menü Recherche → Sach-/Unternehmens-/Vergaberecherche oder /workbench/sachrecherche?case_id=...
Regulären Fall mit Zweck/Leitfrage anlegen; vorhandenen Dokumentendienst für öffentliche PDF/TXT/MD nutzen.
Herkunft registrieren, tatsächliches Abrufdatum angeben und Original/Auszug korrekt unterscheiden.
Fundstellen über bestehende Befunde markieren; Originalwortlaut als Beobachtung speichern und menschlich prüfen.
Prüfseite und Revision öffnen, PDF oder bearbeitbares DOCX exportieren. Keine externe Freigabe.
Neue Tabellen enthalten Herkunftsregistrierungen, Abrufversuche und Revisionen; die Fallakte, Originale, Anker und menschlichen Prüfungen bleiben in den bestehenden Diensten.

## Sicherheits- und Aussagegrenzen

Nur für öffentliche institutionelle, nicht personenbezogene Sach- und Unternehmensdokumente.
Freie Interpretationen bleiben offen oder Hypothesen, auch bei vorhandenem Zitat und Quellenprüfung. Ein Befund ist hier ein menschlich geprüfter, wortgleicher Auszug, keine unabhängige Bestätigung.
Betragsautomatik nur für exakt strukturierte Zeilen, etwa:

Vorgang=TEST-06;Los=1;Zeitraum=2025;Betrag=100000.00;Währung=EUR;Steuer=netto;Wertart=geschätzt

Zwei unterschiedliche Dokumenthashes mit genau gleichen Bezugsmerkmalen erlauben eine nominale Differenz; unbekannte oder unterschiedliche Steuer- bzw. Wertbasis blockiert sie. Keine Zahlungs-, Mehrkosten- oder Rechtsverletzungsaussage. Nicht strukturierter Text: Hinweise auf Wert-/Steuerbegriffe, keine automatische Zuordnung. Fehlende erwartete Zeile betrifft nur markierte, geprüfte Zeilen, nicht die Vollständigkeit des Originals. Keine allgemeine Tabellenzellenerkennung oder semantische Wahrheitsprüfung.

TED-Abfrage nur ausdrücklich genehmigt und durch bestehendes Recherche-Gate. Status getrennt; Treffer sind Metadaten, keine gesicherten Originale. Abrufdatum und institutionelle Herkunft sind Bedienerangaben. Kein automatischer Cloudtransfer oder Modellaufruf. Die verlinkte Quellenbeziehungsliste und Aufnahmechronologie sind keine bestätigte Ereigniszeitleiste; bestehende Graph-/Timeline-Module bleiben unverändert.

PDF und DOCX enthalten Quellen-URL, Dokument-ID, Seite/Block, Anker-ID und Hashwerte als Textreferenzen; die Oberfläche verlinkt auf die vorhandenen Fundstellen. Keine klickbaren lokalen App-Links im Export. Geänderte Quelle oder Prüfung blockiert erneuten Export (409); die gespeicherte Revision wird nicht überschrieben. Begrenzung auf 100 Befunde bzw. Abrufversuche.

## Prüfstand

Lokaler isolierter HTTP/SQLite-Vertragstest mit den beiden neuen Modulen: 5 Tests bestanden (synthetische PDF-Originale, unterschiedliche Wert-/Steuerbasis, fehlende markierte Zeile, unpassender Aussageentwurf, simulierte Abrufstatus, erneutes Öffnen und Export, Integrität und Falltrennung). Bestehende Dienste wurden durch Vertragsadapter ersetzt; keine vollständige Build500-Abnahme. Build500-Integrationstest beigefügt, hier nicht ausgeführt. Echter öffentlicher Vergabefall nur anhand amtlicher Suchindexauszüge geprüft; Download vollständiger Originale fehlgeschlagen. Keine Live-TED- oder Windows-Abnahme, kein Release.
