# Stadtbibliothek Mönchengladbach für Home Assistant

Inoffizielle Home-Assistant-Integration für das Benutzerkonto und den Katalog der
Stadtbibliothek Mönchengladbach (Axiell Arena).

[![Repository in HACS hinzufügen](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Eibelucas&repository=stadtbibliothek-moenchengladbach-ha&category=integration)

## Funktionen

- **Dashboard-Karte (`custom:stadtbibliothek-moenchengladbach-card`)** wird automatisch
  mit der Integration geladen:
  - Katalogsuche mit Live-Verfügbarkeit, Filialen und exakten Regalstandorten
  - Direktes Hinzufügen zum Merkzettel (synchronisiert mit der HA-To-Do-Liste)
  - Vorbestellen mit Auswahl der Abholfiliale und verbindlichem Bestätigungsdialog
  - Ausleihen, offene Gebühren, Reservierungen und Merkzettel auf einen Blick
- **Konto & Sensoren:** Ausleihen, nächste Fälligkeit, Tage bis Fälligkeit, offene
  Gebühren (mit Einzelposten), Reservierungen, abholbereite Medien, Ausleihhistorie,
  Ausweis-Gültigkeit, Such-Watchlists und Diagnose-Sensor
- **Kalender (`calendar`):** Alle Rückgabe- und Abholfristen direkt im HA-Kalender
- **Merkzettel als To-Do-Liste (`todo`):** Gemerkte Medien als HA-To-Do-Einträge –
  neu eingetragene Titel werden automatisch im Bibliothekskatalog gesucht
- **Binary-Sensoren:** Überfällig, bald fällig, abholbereit, offene Gebühren, Merkzettel verfügbar
- **Verlängern:** Einzelbuttons, Sammel-Button „Alle verlängern“, HA-Aktionen sowie
  optionales Auto-Verlängern (standardmäßig deaktiviert)
- **Benachrichtigungen & Events:** Fälligkeit, Merkzettel verfügbar, abholbereite
  Reservierungen, Gebührenanstieg und neue Watchlist-Treffer als HA-Benachrichtigung,
  optionaler `notify.*`-Dienst und HA-Event
- **Flexible Optionen:** Stündlich, alle X Stunden oder täglich zur Wunsch-Uhrzeit,
  ausgeschlossene Filialen, Standard-Abholfiliale, Such-Watchlists und Reconfigure-Flow

## Dashboard-Karte hinzufügen

Nach Installation und Home-Assistant-Neustart steht die Karte automatisch im
Dashboard-Editor unter **Karte hinzufügen → Stadtbibliothek Mönchengladbach** bereit
(oder per YAML):

```yaml
type: custom:stadtbibliothek-moenchengladbach-card
title: Stadtbibliothek Mönchengladbach
show_search: true
show_fees: true
show_reservations: true
show_wishlist: true
search_limit: 8
```

## Installation über HACS / Marketplace

1. Öffne HACS / Marketplace und füge dieses Repository als benutzerdefiniertes
   Repository (Kategorie **Integration**) hinzu.
2. Installiere **Stadtbibliothek Mönchengladbach**.
3. Starte Home Assistant neu.
4. Öffne **Einstellungen → Geräte & Dienste → Integration hinzufügen** und melde dich
   mit deiner Ausweisnummer und deinem Passwort oder PIN an.

## Datenschutz

Ausweisnummer und Passwort werden ausschließlich im Home-Assistant-Konfigurationseintrag
gespeichert und direkt für die Anmeldung am offiziellen Axiell-Arena-Katalog verwendet.
Im Quellcode, in Diagnosedaten und in Protokollmeldungen werden keine Zugangsdaten
hinterlegt.

## Hinweise

Diese Integration ist weder von der Stadtbibliothek Mönchengladbach noch von Axiell
entwickelt oder unterstützt. Änderungen am Webportal können einzelne Funktionen
beeinträchtigen. Vorbestellungen erfordern immer eine explizite Bestätigung; bitte
beachte mögliche Vormerkgebühren der Stadtbibliothek.

## KI-Nutzung und Haftungsausschluss

Der Quellcode dieser Integration wurde ausschließlich mithilfe künstlicher Intelligenz
erstellt und nicht professionell geprüft oder offiziell zertifiziert. Die Nutzung
erfolgt vollständig auf eigene Gefahr.

Der Anbieter dieses Repositorys übernimmt, soweit gesetzlich zulässig, keine Haftung
für direkte oder indirekte Schäden. Das gilt insbesondere für:

- Sperrung oder Einschränkung eines Bibliothekskontos
- Fehlgeschlagene, verspätete oder unbeabsichtigte Verlängerungen oder Vorbestellungen
- Verspätungs- oder Vormerkgebühren sowie andere Kosten
- Falsche, unvollständige oder verspätete Angaben in Home Assistant
- Verlust von Daten oder Zugang zum Bibliothekskonto
- Ausfälle oder Änderungen des Axiell-Arena-Portals

Vor der Nutzung sind die Bedingungen der Stadtbibliothek und des Axiell-Arena-Portals
zu beachten. Fälligkeiten, Gebühren, Vorbestellungen und Verlängerungen sollten immer
zusätzlich im offiziellen Bibliothekskonto kontrolliert werden.

Änderungen sind im [Changelog](CHANGELOG.md) dokumentiert.
