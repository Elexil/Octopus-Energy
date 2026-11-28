# Changelog

Alle nennenswerten Änderungen an diesem Projekt werden in dieser Datei dokumentiert.

Das Format basiert auf [Keep a Changelog](https://keepachangelog.com/de/1.1.0/),
und das Projekt verwendet [Semantic Versioning](https://semver.org/lang/de/).

## [Unreleased]

## [0.2.2] - 2026-11-28

### Changed

- Integrations-Symbol: Octopus-Energy-Maskottchen statt des neutralen Blitz-Symbols
  (Bilddateien aus dem Home-Assistant-Brands-Repository).
- Aktion „Zählerstand melden“ vereinfacht: Sichtbar sind nur Marktlokation, Zählerstand und
  Ablesedatum. Zählwerk und Zähler-ID stehen in einem eingeklappten Abschnitt „Erweitert“; alle
  Feldbeschreibungen nennen klar „Pflichtfeld“ bzw. „Optional“.

## [0.2.1] - 2026-11-28

### Added

- Sensor **„Datum letzter Zählerstand“** (Zeitstempel) je Zähler und Zählwerk, damit das
  Ablesedatum direkt auf Dashboard-Karten angezeigt werden kann.

### Changed

- Aktion „Zählerstand melden“: Die Geräteauswahl zeigt nur noch Strom- und Gas-Marktlokationen,
  nicht mehr das Kundenkonto.

## [0.2.0] - 2026-11-28

### Added

- Sensor **„Letzter Zählerstand“** je Zähler und Zählwerk (OBIS-Kennzahl), auch ohne Smart
  Meter: neuester bei Octopus gespeicherter Zählerstand (Strom kWh, Gas m³) mit den Attributen
  `read_at`, `type_of_read`, `origin`, `obis_code`, `register_type`, `meter_number`. Bei mehreren
  Zählwerken trägt der Name das Zählwerk, z. B. „Letzter Zählerstand 1.8.1 (HT)“. Die Abfrage ist
  optional – schlägt sie fehl, werden die übrigen Kontodaten trotzdem aktualisiert.
- Aktion **`octopus_energy_de.submit_meter_reading`** („Zählerstand melden“) mit den Feldern
  `device_id`, `value`, `register`, `reading_date`, `meter_id` und optionaler Antwort
  (`reading_date`, `number_of_readings_created`, `meter_number`, `register`). Prüft vor dem Senden
  u. a., dass der Wert nicht kleiner als der letzte bekannte Zählerstand ist; API-Fehler werden
  mit Kraken-Fehlercode übersetzt angezeigt. Die Meldung wird nie blind wiederholt (nur nach
  abgelaufenem Token, wenn nichts gespeichert wurde). Danach werden die Kontodaten neu geladen.
- README: Abschnitt „Zählerstand automatisch melden“ mit Beispiel für ein Stromzangen-Messgerät
  (z. B. Anker SOLIX Smart Meter).
- Diagnosedaten: neuer Abschnitt `consumption_status` mit dem Ergebnis des letzten
  Verbrauchsabrufs je Marktlokation (`ok`, `no_data`, `error` inkl. Kraken-Fehlercode,
  `skipped_no_smart_meter`), Anzahl der Messwerte und Abrufzeitraum – ohne MaLo-Nummern.
  Fehlende Verbrauchsdaten werden pro Marktlokation einmalig auf INFO-Ebene protokolliert
  (nur die letzten vier Stellen der MaLo).

### Fixed

- Zeitvariable Tarife (HT/NT): Die Zeitfenster werden jetzt immer in deutscher Ortszeit
  (Europe/Berlin) ausgewertet, unabhängig von der in Home Assistant eingestellten Zeitzone.
  Betrifft den Sensor „Arbeitspreis“ (Zustand und Attribut `timeslot`) und die Kostenstatistik.
- Verbrauchsdaten: Liefert die API beim Blättern dieselbe Seite erneut (Cursor wiederholt sich),
  werden die Messwerte nicht mehr doppelt übernommen; zusätzlich wird je Messintervall nur ein
  Wert verwendet. Zuvor konnten Verbrauch und Statistiken verdoppelt werden.
- Rechnungen: „Letzter Rechnungsbetrag“ wird jetzt auch für Rechnungen (`InvoiceType`) und
  periodenbezogene Abrechnungsdokumente (`PeriodBasedDocumentType`, inkl. Schlusssaldo) sowie
  Altrechnungen (`PreKrakenBillType`) gefüllt, nicht mehr nur für Kontoauszüge (`StatementType`).
  Neues Attribut `document_type`. Lehnt die API die erweiterte Abfrage ab, wird ohne Beträge
  erneut abgefragt, damit „Letztes Rechnungsdatum“ weiter funktioniert.

### Changed

- Gerätenamen werden übersetzt und in der Sprache von Home Assistant angezeigt (Deutsch
  unverändert „Octopus Konto/Strom/Gas …“, Englisch „Octopus account/electricity/gas …“).
  Das Gerätemodell ist jetzt sprachneutral („Customer account“, „Electricity supply point (MaLo)“,
  „Gas supply point (MaLo)“). Unique IDs und Gerätekennungen bleiben unverändert.
- Grundpreis: neues Attribut `price_type` (`gross`/`net`) zeigt, ob der Zustand der Brutto- oder
  (mangels Bruttopreis) der Nettopreis ist.
- Entwicklung: ungenutzte, mit der installierten aiohttp-Version inkompatible Abhängigkeit
  `aioresponses` aus der Dev-Gruppe entfernt (`uv.lock` aktualisiert).
- README: Verbrauchssensoren werden auch angelegt, wenn die API für eine Marktlokation keinen
  Zähler meldet.

## [0.1.0] - 2026-11-28

### Added

- Erste Version der Integration „Octopus Energy Deutschland“ (`octopus_energy_de`).
- Einrichtung über die Oberfläche mit E-Mail-Adresse und Passwort; erneute Authentifizierung
  und Neukonfiguration der Zugangsdaten.
- Automatische Erkennung aller Kundenkonten und Strom-/Gas-Marktlokationen eines Logins,
  je ein Gerät pro Konto und pro Marktlokation.
- Kontosensoren: Kontostand (mit Ledger-Details), Abschlag (mit Details zum Abschlagsplan),
  Betrag und Datum der letzten Rechnung.
- Tarifsensoren je Marktlokation: Arbeitspreis (inkl. zeitvariabler Tarife mit Zeitfenstern
  und dynamischer Tarife mit Preisvorschau), Grundpreis, Tarif, geschätzter Jahresverbrauch
  (Diagnose) und Zählernummer (Diagnose, standardmäßig deaktiviert).
- Smart-Meter-Sensoren: Verbrauch heute, Verbrauch gestern, letzte Zählerdaten (Diagnose).
- Stündliche externe Statistiken für Verbrauch und Kosten
  (`octopus_energy_de:<utility>_<malo>_consumption` / `_cost`) für das Energie-Dashboard,
  mit Nachimport von bis zu 30 Tagen.
- Diagnosedaten-Download mit geschwärzten persönlichen Daten.
- Deutsche und englische Übersetzungen.

[Unreleased]: https://github.com/Elexil/Octopus-Energy/compare/v0.2.2...HEAD
[0.2.2]: https://github.com/Elexil/Octopus-Energy/compare/v0.2.1...v0.2.2
[0.2.1]: https://github.com/Elexil/Octopus-Energy/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/Elexil/Octopus-Energy/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/Elexil/Octopus-Energy/releases/tag/v0.1.0
