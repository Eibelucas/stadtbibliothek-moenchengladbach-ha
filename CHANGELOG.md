# Changelog

## 0.4.5 - 2026-12-13

### Geändert

- Ausgeschlossene Standorte werden in der Dashboard-Karte (Suchtreffer,
  Merkzettel und Abholfilial-Auswahl beim Vorbestellen) nun standardmäßig
  vollständig ausgeblendet statt gedimmt angezeigt.

## 0.4.4 - 2026-12-13

### Behoben

- Löschen von Einträgen aus dem Online-Merkzettel (Axiell Arena) um Unterstützung
  für Checkbox-Auswahl + Toolbar-Formular (`mediaListLink-toolbar-remove`,
  `wicketSubmitFormById`, `wicketAjaxPost`), direkte `a.arena-delete`-Buttons
  sowie Bestätigungsdialoge erweitert.
- Meldet nun ehrlich einen Fehler in Karte/To-Do-Liste, falls Axiell einen
  Eintrag nicht entfernt, statt fälschlich Erfolg anzuzeigen.

## 0.4.3 - 2026-12-13

### Entfernt

- Temporären Offline-Demo-Modus (Schalter, Option und Demo-Button in der
  Dashboard-Karte) wieder entfernt; ein zuvor angelegter `Demo-Modus`-Schalter
  wird beim Start automatisch aus der Entity Registry aufgeräumt. Der
  Offline-Cache und ausfallsichere Start bei Wartungsfenstern bleiben erhalten.

## 0.4.2 - 2026-12-13

### Hinzugefügt

- **Offline-Cache & ausfallsicherer Start:** Speichert den letzten erfolgreichen
  Kontostand lokal. Selbst wenn der Login-Server der Stadtbibliothek nachts ein
  `504 Gateway Timeout` liefert, startet die Integration vollständig (inkl.
  Dashboard-Karte & öffentlicher Katalogsuche) und synchronisiert alle 10 Minuten
  automatisch nach.
- **Interaktiver Offline-Demo-Modus:** Per 1-Klick-Button direkt in der
  Dashboard-Karte, über den neuen Schalter `Demo-Modus` (`switch`) oder in den
  Integrationsoptionen aktivierbar. Alle Funktionen (Ausleihen, Verlängern,
  Gebühren, Reservierungen, Merkzettel/To-Do-Liste, Vorbestellen mit
  Bestätigungsdialog) lassen sich gefahrlos testen, während die Katalogsuche
  echte Live-Daten aus Mönchengladbach nutzt.

### Behoben

- Dashboard-Karte (`custom:stadtbibliothek-moenchengladbach-card`) wird nun
  sauber in Home Assistants Lovelace-Ressourcen (Storage-Modus, inkl.
  Lazy-Load-Schutz) eingetragen, sodass sie zuverlässig im Dialog
  **Karte hinzufügen** erscheint.

## 0.4.1 - 2026-12-13

### Behoben

- HTTP-Timeout für langsame Axiell-Anmeldungen und Formular-POSTs von 15 s auf
  60 s (bzw. 45 s für GET/AJAX) erhöht, damit das Laden der Kontoübersicht nach
  der Anmeldung nicht mehr in einen `TimeoutError` (`setup_retry`) läuft.

## 0.4.0 - 2026-12-13

### Hinzugefügt

- **Dashboard-Karte (`custom:stadtbibliothek-moenchengladbach-card`)**, automatisch
  von der Integration ausgeliefert und registriert:
  - Katalogsuche oben mit Cover, Live-Verfügbarkeit und genauen Filial-/Regalstandorten.
  - Direktes Hinzufügen zum Merkzettel (inkl. Synchronisierung mit der HA-To-Do-Liste).
  - Vorbestellen-Funktion mit Abholfilial-Auswahl und verbindlichem Bestätigungsdialog.
  - Kompakte Konto-Übersicht für Ausleihen (inkl. Einzel- & Sammel-Verlängerung),
    offene Gebühren, Reservierungen und Merkzettel.
- **To-Do-Liste (`todo`)** für den Merkzettel: neue Einträge werden automatisch im
  Katalog nachgeschlagen, verfolgt und können abgehakt oder entfernt werden.
- **Kalender (`calendar`)** für Rückgabefristen der Ausleihen und Abholfristen von
  Reservierungen.
- **Binary-Sensoren (`binary_sensor`)** für Überfällig, Bald fällig, Abholbereit,
  offene Gebühren und verfügbare Merkzettel-Medien.
- **Sensoren & Buttons:** `Tage bis nächste Fälligkeit`, `Such-Watchlist Treffer`,
  strukturierte Listen-Attribute auf Summen-Sensoren sowie Button
  `Alle verlängerbaren Medien verlängern`.
- **Services & Events:** `search_catalog`, `get_item_holdings`, `renew_loan`,
  `renew_all`, `add_to_wishlist`, `remove_from_wishlist` und `reserve_item`
  (mit Pflicht-Bestätigung) sowie Home-Assistant-Events und optionaler
  Push-Benachrichtigungsdienst (`notify.*`).
- **Optionen & Komfort:** Frei wählbare tägliche Uhrzeit oder Stunden-Intervall,
  Standard-Abholfiliale, Such-Watchlists für neue Katalogtitel, optionales
  Auto-Verlängern (standardmäßig aus), Reconfigure-Flow und Diagnostics-Export.

### Behoben

- Wicket-AJAX-Bestandsabfrage (`holdingsPanel`) auf Axiell-Detailseiten implementiert,
  sodass Merkzettel-Verfügbarkeit, Filiale und Regalstandort zuverlässig erkannt werden.
- `brand/icon.png` auf 256×256 skaliert (`brand/icon@2x.png` in 512×512 ergänzt),
  `categories` im Manifest hinterlegt und `Letzter erfolgreicher Abruf` als
  Diagnose-Entität markiert.

## 0.3.4 - 2026-12-13

### Behoben

- Tägliche Aktualisierung um 23:00 Uhr läuft nun asynchron im Event-Loop statt
  in einem Worker-Thread (behebt `RuntimeError` bei `hass.async_create_task` in
  aktuellen Home-Assistant-Versionen).
- Event-Loop-Callbacks in Integration, Sensoren, Buttons und Config-Flow sauber
  mit `@callback` markiert und unerwartete Anmeldefehler im Protokoll erfasst.

## 0.3.3 - 2026-08-09

### Hinzugefügt

- Diagnosesensor `Letzter erfolgreicher Abruf` mit den erkannten Datensätzen.
- Tests für die Axiell-Cookie-Challenge und das sichere Ablösen der Websession.

### Behoben

- Entfernte Ausleihen, Reservierungen und Merkzettelmedien hinterlassen keine
  veralteten Sensoren oder Verlängerungsbuttons mehr.
- Dedizierte Websessions werden beim Entladen korrekt vom Home-Assistant-
  Connector getrennt.

## 0.3.2 - 2026-08-09

### Behoben

- Erneute Anmeldung nach einer Passwortänderung ergänzt.
- Eigene Websession pro Bibliothekskonto verhindert geteilte Anmeldecookies.
- Merkzettel-Detailabrufe auf fünf pro Aktualisierung begrenzt und rotiert.
- Gemischte Verfügbarkeitsangaben und weitere Gebührenformate korrigiert.
- Benachrichtigungszustände bleiben nach Home-Assistant-Neustarts erhalten.

## 0.3.1 - 2026-08-07

### Hinzugefügt

- Mehrfachauswahl `Ausgeschlossene Standorte` in den Integrationsoptionen.
- Verfügbarkeitsmeldungen berücksichtigen nur nicht ausgeschlossene Standorte.
- Direkter My-Home-Assistant-Button zum Hinzufügen des Repositorys in HACS.

Standardmäßig ist kein Standort ausgeschlossen.

## 0.3.0 - 2026-08-07

### Hinzugefügt

- Axiell-Merkzettel wird automatisch aus dem angemeldeten Konto gelesen.
- Sensoren für die Anzahl gemerkter und verfügbarer Medien.
- Eigene Verfügbarkeitsentität je gemerktem Medium.
- Home-Assistant-Benachrichtigung, wenn ein Medium verfügbar wird.
- Button `Daten aktualisieren` für einen sofortigen manuellen Abruf.
- Behandlung der Axiell-Cookie-Challenge auf Detailseiten.
- Brand-Icon für die HACS-Validierung.

### Bekannte Einschränkungen

- Ein Medium zeigt `unbekannt`, wenn Axiell keinen maschinenlesbaren
  Verfügbarkeitsstatus liefert.
- Ausweis-Gültigkeit und historische Datumsangaben sind nicht bei jedem Konto
  im HTML enthalten.

## 0.2.1 - 2026-08-07

- KI-Nutzung und Haftungsausschluss im README ergänzt.

## 0.2.0 - 2026-08-07

- Erste öffentliche HACS-Version.
- Ausleihen, Fälligkeiten, Gebühren, Reservierungen und Ausleihhistorie.
- Dynamische Medienentitäten und manuelle Verlängerungsbuttons.
- Einstellbare Aktualisierung und Fälligkeitserinnerungen.
