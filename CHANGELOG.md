# Changelog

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
