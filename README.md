# Stadtbibliothek Mönchengladbach für Home Assistant

Inoffizielle Home-Assistant-Integration für das Benutzerkonto der
Stadtbibliothek Mönchengladbach im Axiell-Arena-Katalog.

[![Repository in HACS hinzufügen](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Eibelucas&repository=stadtbibliothek-moenchengladbach-ha&category=integration)

## Funktionen

- Anzahl ausgeliehener Medien
- Nächste Fälligkeit
- Eigene Entität pro ausgeliehenem Medium
- Offene Gebühren mit Aufschlüsselung
- Reservierungen und abholbereite Medien
- Eigene Entität pro Reservierung
- Ausleihhistorie
- Axiell-Merkzettel mit eigener Entität pro Medium
- Verfügbarkeitsstatus und Benachrichtigung beim Wechsel auf verfügbar
- Ausweis-Gültigkeit, sofern Axiell sie bereitstellt
- Manuelle Verlängerungsbuttons für verlängerbare Medien
- Manueller Button zum sofortigen Aktualisieren aller Bibliotheksdaten
- Fälligkeitserinnerungen als Home-Assistant-Benachrichtigung
- Stündliche Aktualisierung oder täglich um 23:00 Uhr
- Frei auswählbare Standorte, die bei Verfügbarkeiten ignoriert werden

## Installation über HACS

1. Öffne HACS und wähle **Integrationen**.
2. Öffne das Menü und wähle **Benutzerdefinierte Repositories**.
3. Trage die URL dieses Repositorys ein und wähle die Kategorie **Integration**.
4. Installiere **Stadtbibliothek Mönchengladbach**.
5. Starte Home Assistant neu.
6. Öffne **Einstellungen > Geräte & Dienste > Integration hinzufügen**.
7. Suche nach **Stadtbibliothek Mönchengladbach** und melde dich mit
   Ausweisnummer und Passwort oder PIN an.

## Datenschutz

Ausweisnummer und Passwort werden ausschließlich im Home-Assistant-
Konfigurationseintrag gespeichert und direkt für die Anmeldung am offiziellen
Axiell-Arena-Katalog verwendet. Im Quellcode und in Protokollmeldungen werden
keine Zugangsdaten hinterlegt.

## Hinweise

Diese Integration ist weder von der Stadtbibliothek Mönchengladbach noch von
Axiell entwickelt oder unterstützt. Änderungen am Webportal können einzelne
Funktionen beeinträchtigen. Verlängerungen werden nur durch einen manuellen
Knopfdruck ausgelöst.

## KI-Nutzung und Haftungsausschluss

Der Quellcode dieser Integration wurde ausschließlich mithilfe künstlicher
Intelligenz erstellt und nicht professionell geprüft oder offiziell
zertifiziert. Die Nutzung erfolgt vollständig auf eigene Gefahr.

Der Anbieter dieses Repositorys übernimmt, soweit gesetzlich zulässig, keine
Haftung für direkte oder indirekte Schäden. Das gilt insbesondere für:

- Sperrung oder Einschränkung eines Bibliothekskontos
- Fehlgeschlagene, verspätete oder unbeabsichtigte Verlängerungen
- Verspätungsgebühren oder andere Kosten
- Falsche, unvollständige oder verspätete Angaben in Home Assistant
- Verlust von Daten oder Zugang zum Bibliothekskonto
- Ausfälle oder Änderungen des Axiell-Arena-Portals

Vor der Nutzung sind die Bedingungen der Stadtbibliothek und des
Axiell-Arena-Portals zu beachten. Fälligkeiten, Gebühren und erfolgreiche
Verlängerungen sollten immer zusätzlich im offiziellen Bibliothekskonto
kontrolliert werden. Zugangsdaten sollten bei einem Verdacht auf Missbrauch
unverzüglich geändert werden.

## Bekannte Einschränkungen

Der Axiell-Merkzettel wird aus dem Webportal ausgelesen. Wenn Axiell für ein
Medium keinen maschinenlesbaren Bestandsstatus bereitstellt, zeigt dessen
Entität `unbekannt` an und es wird keine Verfügbarkeitsmeldung ausgelöst.

Änderungen sind im [Changelog](CHANGELOG.md) dokumentiert.
