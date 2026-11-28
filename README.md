# Octopus Energy Deutschland für Home Assistant

[![Öffne deine Home-Assistant-Instanz und füge dieses Repository in HACS hinzu.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=elexil&repository=Octopus-Energy&category=integration)

Benutzerdefinierte Integration (Custom Integration) für [Home Assistant](https://www.home-assistant.io/),
die sich mit deinem **Octopus-Energy-Deutschland**-Kundenkonto verbindet und Kontostand, Abschlag,
Rechnungen, Tarif und Preise sowie – bei vorhandenem Smart Meter – deinen Strom- und Gasverbrauch
in Home Assistant bereitstellt. Der stündliche Verbrauch und die daraus berechneten Kosten werden
als Langzeitstatistik importiert und können direkt im **Energie-Dashboard** verwendet werden.

> [!IMPORTANT]
> Dies ist **kein offizielles Produkt von Octopus Energy**. Das Projekt wird weder von der Octopus
> Energy Germany GmbH noch von Kraken Technologies unterstützt oder geprüft. Die Integration nutzt
> die GraphQL-API, die auch das Kundenportal verwendet; diese API ist für Drittanbieter nicht
> offiziell dokumentiert und kann sich jederzeit ändern.

## Inhalt

- [Funktionen](#funktionen)
- [Voraussetzungen](#voraussetzungen)
- [Installation](#installation)
- [Einrichtung](#einrichtung)
- [Geräte und Entitäten](#geräte-und-entitäten)
- [Attribute](#attribute)
- [Energie-Dashboard](#energie-dashboard)
- [Datenaktualisierung](#datenaktualisierung)
- [Anwendungsbeispiele](#anwendungsbeispiele)
- [Bekannte Einschränkungen](#bekannte-einschränkungen)
- [Fehlerbehebung](#fehlerbehebung)
- [Entfernen](#entfernen)
- [Entwicklung](#entwicklung)
- [Lizenz und Hinweise](#lizenz-und-hinweise)
- [English](#english)

## Funktionen

- Anmeldung mit E-Mail-Adresse und Passwort deines Octopus-Kontos, alle Kundenkonten des Logins
  werden automatisch erkannt.
- **Konto:** Kontostand, aktueller Abschlag, Betrag und Datum der letzten Rechnung.
- **Je Marktlokation (Strom/Gas):** aktueller Arbeitspreis (inkl. dynamischer Tarife und
  zeitvariabler Tarife mit Zeitfenstern), Grundpreis, Tarifname, geschätzter Jahresverbrauch,
  Zählernummer.
- **Smart Meter:** Verbrauch heute/gestern, Zeitpunkt der letzten Zählerdaten sowie stündliche
  Verbrauchs- und Kostenstatistiken für das Energie-Dashboard (Nachimport bis zu 30 Tage).
- Diagnosedaten-Download (mit geschwärzten persönlichen Daten), erneute Authentifizierung und
  Neukonfiguration über die Oberfläche.

## Voraussetzungen

- Home Assistant **2026.10** oder neuer.
- Ein Kundenkonto bei **Octopus Energy Deutschland** mit Anmeldung per E-Mail-Adresse und Passwort
  (wie auf [octopusenergy.de](https://octopusenergy.de)).
- Für Verbrauchsdaten (Sensoren „Verbrauch heute/gestern“ und Energie-Dashboard) ist ein
  **Smart Meter** (intelligentes Messsystem) nötig, dessen Daten an Octopus übermittelt werden.
  Die Verbrauchssensoren werden angelegt, wenn die API für die Marktlokation einen Smart Meter
  meldet oder gar keinen Zähler liefert (Zählertyp unbekannt); ist nur ein konventioneller Zähler
  hinterlegt, stehen nur Konto-, Tarif- und Preisdaten zur Verfügung.
- Der Recorder (Standard in Home Assistant) muss aktiv sein.

## Installation

### Über HACS (empfohlen)

Die Integration ist (noch) nicht im HACS-Standardkatalog und wird als **benutzerdefiniertes
Repository** hinzugefügt:

1. Klicke auf den Button oben **oder**: HACS öffnen → Menü (⋮) oben rechts →
   **Benutzerdefinierte Repositories**.
2. Repository `https://github.com/elexil/Octopus-Energy` mit dem Typ **Integration** hinzufügen.
3. In HACS nach **Octopus Energy Deutschland** suchen und **Herunterladen** wählen.
4. Home Assistant **neu starten**.

### Manuell

1. Die neueste Version von
   [GitHub](https://github.com/elexil/Octopus-Energy) herunterladen.
2. Den Ordner `custom_components/octopus_energy_de` in das Verzeichnis
   `<config>/custom_components/` deiner Home-Assistant-Installation kopieren
   (Ergebnis: `<config>/custom_components/octopus_energy_de/manifest.json`).
3. Home Assistant **neu starten**.

## Einrichtung

1. **Einstellungen → Geräte & Dienste → Integration hinzufügen** → nach
   **Octopus Energy Deutschland** suchen.
2. Zugangsdaten eingeben:

   | Feld | Beschreibung |
   | --- | --- |
   | E-Mail | Die E-Mail-Adresse, mit der du dich auf octopusenergy.de anmeldest. |
   | Passwort | Das Passwort deines Octopus-Energy-Kontos. |

3. Die Anmeldung wird sofort geprüft. Mögliche Fehlermeldungen: ungültige Anmeldedaten,
   Verbindung fehlgeschlagen, zu viele Anfragen (einige Minuten warten) oder „kein Kundenkonto
   gefunden“.
4. Nach erfolgreicher Anmeldung werden alle Kundenkonten und Marktlokationen des Logins als Geräte
   angelegt. Jeder Login (E-Mail-Adresse) kann nur einmal eingerichtet werden.

Es gibt keine weiteren Optionen. Zugangsdaten lassen sich später über
**Einstellungen → Geräte & Dienste → Octopus Energy Deutschland → ⋮ → Neu konfigurieren** ändern
(nur für dieselbe E-Mail-Adresse). Ist das gespeicherte Passwort nicht mehr gültig, fordert Home
Assistant automatisch zur **erneuten Authentifizierung** auf.

## Geräte und Entitäten

Pro Kundenkonto wird ein Gerät **„Octopus Konto &lt;Kontonummer&gt;“** angelegt, pro Strom- bzw.
Gas-Marktlokation (MaLo) ein Gerät **„Octopus Strom &lt;MaLo&gt;“** bzw.
**„Octopus Gas &lt;MaLo&gt;“**. Die Gerätenamen werden in der Sprache von Home Assistant angezeigt
(auf Englisch z. B. „Octopus account …“, „Octopus electricity …“, „Octopus gas …“); davon hängen
auch die beim ersten Einrichten erzeugten Entitäts-IDs ab. Alle Entitäten sind Sensoren.

### Gerät „Octopus Konto“

| Entität | Einheit | Beschreibung |
| --- | --- | --- |
| Kontostand | € | Summe der Kontostände aller Ledger des Kontos (positiv = Guthaben). |
| Abschlag | € | Betrag des heute gültigen Abschlagsplans. |
| Letzte Rechnung | € | Bruttobetrag der zuletzt ausgestellten Rechnung. |
| Datum der letzten Rechnung | Datum | Ausstellungsdatum der letzten Rechnung. |

### Geräte „Octopus Strom“ / „Octopus Gas“ (Marktlokation)

| Entität | Einheit | Beschreibung | Hinweis |
| --- | --- | --- | --- |
| Arbeitspreis | €/kWh | Aktuell gültiger Bruttopreis je kWh (bei dynamischen Tarifen der Preis des aktuellen Zeitslots, bei zeitvariablen Tarifen der des aktiven Zeitfensters). | |
| Grundpreis | €/Monat | Monatlicher Grundpreis (brutto, sonst netto). | |
| Tarif | – | Name des aktiven Tarifs (Produkt). | |
| Geschätzter Jahresverbrauch | kWh | Prognostizierter Jahresverbrauch der Marktlokation. | Diagnose |
| Zählernummer | – | Nummer des Zählers der Marktlokation. | Diagnose, standardmäßig deaktiviert |
| Verbrauch heute | kWh bzw. m³ | Summe der heute bereits übermittelten Smart-Meter-Werte. | bei Smart Meter oder unbekanntem Zählertyp |
| Verbrauch gestern | kWh bzw. m³ | Summe der gestrigen Smart-Meter-Werte. | bei Smart Meter oder unbekanntem Zählertyp |
| Letzte Zählerdaten | Zeitstempel | Ende des letzten übermittelten Messintervalls. | Diagnose, bei Smart Meter oder unbekanntem Zählertyp |

Die Einheit der Verbrauchssensoren richtet sich nach den Daten des Zählers (Strom: kWh; Gas: kWh
oder m³). Die Verbrauchssensoren dienen der Anzeige; für das Energie-Dashboard werden die
[externen Statistiken](#energie-dashboard) verwendet.

Deaktivierte Entitäten aktivierst du über **Einstellungen → Geräte & Dienste → Entitäten**,
Entität auswählen → **Einstellungen** → **Aktiviert**.

## Attribute

| Entität | Attribute |
| --- | --- |
| Kontostand | `ledgers`: Kontostand je Ledger (z. B. Strom- und Gas-Ledger) in €. |
| Abschlag | `payment_day` (Abbuchungstag), `frequency`, `frequency_multiplier`, `valid_from`, `valid_to`, `is_variable`, `is_payment_holiday`. |
| Letzte Rechnung | `bill_type`, `issued_date`, `from_date`, `to_date` (Abrechnungszeitraum), `payment_due_date`, `closing_balance` (€). |
| Arbeitspreis | `net_rate` (Nettopreis €/kWh), `timeslot` (aktives Zeitfenster), bei zeitvariablen Tarifen `timeslots` (Liste mit `name`, `rate`, `windows` wie `"22:00-06:00"`), bei dynamischen Tarifen `forecast` (Liste kommender Preis-Slots mit `start`, `end`, `rate` in €/kWh). |
| Grundpreis | `net`: Nettogrundpreis €/Monat; `price_type`: `gross` (Zustand ist brutto) oder `net` (kein Bruttopreis verfügbar, Zustand ist netto). |
| Tarif | `product_code`, `valid_from`, `valid_to`, `is_time_of_use`. |
| Zählernummer | `melo` (Messlokation), `smart_meter` (true/false). |

Die Preisvorschau (`forecast`) gibt es nur für Strom-Marktlokationen mit dynamischem Tarif und
nur, soweit die API sie liefert.

## Energie-Dashboard

Smart-Meter-Daten kommen mit Verzögerung (Stunden bis Tage) an. Deshalb importiert die
Integration den stündlichen Verbrauch mit den korrekten historischen Zeitstempeln als **externe
Statistiken** – statt sie aus einem Sensorzustand abzuleiten. Je Marktlokation entstehen:

| Statistik-ID | Name | Einheit |
| --- | --- | --- |
| `octopus_energy_de:electricity_<malo>_consumption` | Octopus Strom &lt;MaLo&gt; Verbrauch | kWh |
| `octopus_energy_de:electricity_<malo>_cost` | Octopus Strom &lt;MaLo&gt; Kosten | EUR |
| `octopus_energy_de:gas_<malo>_consumption` | Octopus Gas &lt;MaLo&gt; Verbrauch | kWh oder m³ |
| `octopus_energy_de:gas_<malo>_cost` | Octopus Gas &lt;MaLo&gt; Kosten | EUR (nur bei kWh) |

`<malo>` ist die MaLo-Nummer in Kleinbuchstaben.

Einrichtung:

1. **Einstellungen → Dashboards → Energie** öffnen.
2. **Stromnetz → Verbrauch hinzufügen** und die Statistik **„Octopus Strom &lt;MaLo&gt;
   Verbrauch“** auswählen.
3. Bei den Kosten **„Eine Entität verwenden, die die Gesamtkosten verfolgt“** wählen und
   **„Octopus Strom &lt;MaLo&gt; Kosten“** auswählen.
4. Für Gas entsprechend unter **Gasverbrauch** die Statistik „Octopus Gas &lt;MaLo&gt; Verbrauch“
   (und, falls vorhanden, „… Kosten“) hinzufügen.

Nach der Einrichtung werden bis zu 30 Tage rückwirkend importiert. Die Daten erscheinen erst,
nachdem Octopus sie vom Smart Meter erhalten hat.

> [!NOTE]
> Die Kosten werden aus dem Verbrauch und dem **aktuell bekannten Arbeitspreis** des Tarifs
> berechnet (bei zeitvariablen Tarifen je Zeitfenster, bei dynamischen Tarifen je Preis-Slot,
> soweit dieser noch bekannt ist). Für zurückliegende Stunden, in denen ein anderer Preis galt, ist
> der Wert daher nur eine **Näherung**. Grundpreis, Rabatte und Boni sind nicht enthalten – die
> Rechnung von Octopus ist maßgeblich.
>
> Liefert der Gaszähler Werte in **m³**, wird **keine** Kostenstatistik erzeugt, weil die Preise je
> kWh gelten und Brennwert/Zustandszahl nicht bekannt sind. Im Energie-Dashboard kannst du dann
> alternativ einen festen Preis je m³ hinterlegen.

## Datenaktualisierung

Die Integration fragt die Octopus-API regelmäßig ab (Cloud-Polling):

| Daten | Intervall |
| --- | --- |
| Konto, Tarif, Preise, Abschlag, Rechnungen | alle 30 Minuten |
| Smart-Meter-Verbrauch und Statistiken | jede Stunde (jeweils die letzten 3 Tage, beim ersten Lauf bzw. nach Lücken bis zu 30 Tage) |

Wird das Anfragelimit der API erreicht, wartet die Integration 15 Minuten bis zum nächsten
Versuch. Der Arbeitspreis-Sensor zeigt den zum Zeitpunkt der letzten Aktualisierung gültigen
Preis.

## Anwendungsbeispiele

- Kosten und Verbrauch im Energie-Dashboard mit stündlicher Auflösung.
- Bei dynamischen oder zeitvariablen Tarifen Verbraucher (Wallbox, Wärmepumpe, Spülmaschine)
  abhängig vom Sensor „Arbeitspreis“ bzw. dem Attribut `forecast` steuern.
- Benachrichtigung bei neuer Rechnung oder geändertem Abschlag.

Beispiel-Automation: Benachrichtigung bei neuer Rechnung (Entitäts-ID ggf. anpassen):

```yaml
automation:
  - alias: "Octopus: neue Rechnung"
    triggers:
      - trigger: state
        entity_id: sensor.octopus_konto_a_12345678_datum_der_letzten_rechnung
    conditions:
      - condition: template
        value_template: "{{ trigger.from_state.state not in ['unknown', 'unavailable'] }}"
    actions:
      - action: notify.notify
        data:
          message: >
            Neue Octopus-Rechnung über
            {{ states('sensor.octopus_konto_a_12345678_letzte_rechnung') }} €.
```

## Bekannte Einschränkungen

- Die Kraken-GraphQL-API ist für Drittanbieter **nicht offiziell dokumentiert**. Änderungen durch
  Octopus können die Integration jederzeit beeinträchtigen.
- Die Abfragen für **Abschlagspläne** und **Rechnungen** sind noch nicht mit allen Kontotypen
  verifiziert. Werden sie von der API nicht unterstützt, werden sie **stillschweigend
  übersprungen** – die Sensoren „Abschlag“, „Letzte Rechnung“ und „Datum der letzten Rechnung“
  bleiben dann ohne Wert. Dasselbe gilt für die Preisvorschau dynamischer Tarife.
- **Neue Kundenkonten oder Marktlokationen** (z. B. nach Umzug oder neuem Gasvertrag) werden erst
  nach einem **Neuladen** der Integration erkannt (**Einstellungen → Geräte & Dienste → Octopus
  Energy Deutschland → ⋮ → Neu laden**). Weggefallene Marktlokationen werden nicht automatisch
  entfernt und müssen ggf. manuell gelöscht werden.
- Smart-Meter-Werte werden vom Messstellenbetreiber **mit Verzögerung** übermittelt (oft am
  Folgetag). „Verbrauch heute“ ist deshalb meist unvollständig, und die Statistiken im
  Energie-Dashboard füllen sich zeitversetzt.
- Der Rückimport ist auf **30 Tage** begrenzt; ältere Verbrauchsdaten werden nicht importiert.
- Kosten in den Statistiken sind eine Näherung (siehe [Energie-Dashboard](#energie-dashboard));
  für Gas in m³ werden keine Kosten berechnet.
- Es werden ausschließlich Daten gelesen; Tarif, Abschlag o. Ä. lassen sich nicht ändern.

## Fehlerbehebung

### Debug-Protokollierung

Über die Oberfläche: **Einstellungen → Geräte & Dienste → Octopus Energy Deutschland →
Debug-Protokollierung aktivieren**, Problem nachstellen, dann deaktivieren – das Protokoll wird
heruntergeladen. Alternativ dauerhaft in `configuration.yaml`:

```yaml
logger:
  default: warning
  logs:
    custom_components.octopus_energy_de: debug
```

Fehlgeschlagene optionale Abfragen (Abschläge, Rechnungen, Preisvorschau) werden nur auf
Debug-Ebene protokolliert. Fehlende Verbrauchsdaten werden je Marktlokation einmalig auf
INFO-Ebene gemeldet (nur die letzten vier Stellen der MaLo), danach auf Debug-Ebene.

### Diagnosedaten

**Einstellungen → Geräte & Dienste → Octopus Energy Deutschland → ⋮ → Diagnosedaten
herunterladen.** E-Mail-Adresse, Passwort, Kontonummern, MaLo-/MeLo-/Zählernummern und Adressen
werden dabei geschwärzt. Bitte die Datei trotzdem vor dem Teilen prüfen und einem
[Issue](https://github.com/elexil/Octopus-Energy/issues) beifügen.

Fehlt der Verbrauch, zeigt der Abschnitt `consumption_status` je Marktlokation (`malo_0`,
`malo_1`, …) das Ergebnis des letzten Abrufs:

| `state` | Bedeutung |
| --- | --- |
| `ok` | Messwerte empfangen und importiert. |
| `no_data` | Abfrage erfolgreich, aber die API lieferte für den Zeitraum (`fetched_from`–`fetched_to`) keine Messwerte. |
| `error` | Abfrage fehlgeschlagen; `error` enthält die Meldung inkl. Kraken-Fehlercode. |
| `skipped_no_smart_meter` | Nicht abgefragt, weil die API nur konventionelle Zähler meldet (`meters`). |

### Häufige Probleme

| Problem | Lösung |
| --- | --- |
| „Ungültige Anmeldedaten“ | Zugangsdaten auf octopusenergy.de prüfen. Hast du das Passwort geändert, erscheint in Home Assistant eine Aufforderung zur erneuten Authentifizierung – dort das neue Passwort eingeben. |
| „Zu viele Anfragen“ / Anfragelimit | Einige Minuten warten; die Integration versucht es automatisch erneut. |
| Keine Verbrauchssensoren | Meldet die API für die Marktlokation nur konventionelle Zähler (kein Smart Meter), werden keine Verbrauchssensoren angelegt. Prüfe im Kundenportal, ob Smart-Meter-Daten angezeigt werden. |
| Verbrauch „Nicht verfügbar“ / Statistik leer | Es sind noch keine Messwerte vorhanden; nach dem ersten Start kann der Import einige Minuten dauern, neue Werte kommen verzögert an. Den Grund zeigt `consumption_status` in den [Diagnosedaten](#diagnosedaten). |
| Abschlag oder Rechnung ohne Wert | Siehe [Bekannte Einschränkungen](#bekannte-einschränkungen); Details im Debug-Protokoll. |
| Neue Marktlokation fehlt | Integration neu laden. |

## Entfernen

1. **Einstellungen → Geräte & Dienste → Octopus Energy Deutschland** öffnen, beim Eintrag
   **⋮ → Löschen** wählen.
2. Bei Installation über HACS: in HACS die Integration öffnen → **⋮ → Entfernen**; bei manueller
   Installation den Ordner `<config>/custom_components/octopus_energy_de` löschen.
3. Home Assistant neu starten.

Die importierten Langzeitstatistiken bleiben erhalten. Sie lassen sich unter
**Entwicklerwerkzeuge → Statistiken** (nach `octopus_energy_de` filtern) löschen; vorher die
Einträge aus dem Energie-Dashboard entfernen.

## Entwicklung

```bash
uv venv --python 3.14 .venv
uv sync                                   # Dev-Abhängigkeiten aus pyproject.toml
# alternativ ohne uv: python3.14 -m venv .venv && .venv/bin/pip install --group dev  (pip >= 25.1)

.venv/bin/pytest -q                       # Tests inkl. Coverage-Grenze (95 %)
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/mypy custom_components/octopus_energy_de
python3 scripts/check_translations.py     # strings.json / en.json / de.json gleiche Schlüssel
```

- `scripts/fetch_sources.sh` lädt Referenzmaterial (HA-Entwicklerdoku, HACS-Doku,
  Referenzintegrationen) nach `.sources/` (git-ignoriert).
- `scripts/schema_explorer.py` durchsucht offline den Kraken-Schema-Snapshot
  (`tests/fixtures/kraken_schema.json`, nur Namen und Beschreibungen), z. B.
  `python scripts/schema_explorer.py search paymentSchedule` oder
  `python scripts/schema_explorer.py type AccountType`.
- `scripts/probe_api.py` führt mit deinem eigenen Login alle GraphQL-Abfragen der Integration
  aus und speichert anonymisierte Antworten in `probe_output/` (git-ignoriert). Benötigt nur
  Python >= 3.11 und `aiohttp`, kein Home Assistant:
  `python scripts/probe_api.py` (fragt E-Mail und Passwort ab; `--introspect` versucht zusätzlich,
  das vollständige Schema zu laden). Die Dateien vor dem Weitergeben bitte prüfen – damit lassen
  sich z. B. die noch unbestätigten Abfragen für Abschläge, Rechnungen und Gas-Messwerte
  verifizieren.
- Aufbau: `custom_components/octopus_energy_de/api/` ist ein reiner Python-Async-Client ohne
  Home-Assistant-Importe; Koordinatoren in `coordinator.py`, Statistik-Import in `statistics.py`.
- Projekt-Agents für Claude Code liegen in `.claude/agents/` (`ha-developer`, `ha-tester`,
  `ha-bugfixer`, `ha-docs-writer`); Konventionen stehen in `CLAUDE.md`.

Änderungen werden in der [CHANGELOG.md](CHANGELOG.md) dokumentiert.

## Lizenz und Hinweise

Lizenziert unter der [MIT-Lizenz](LICENSE).

### NOTICE

Die GraphQL-Abfragen orientieren sich an der Integration
[thecem/octopus_germany](https://github.com/thecem/octopus_germany)
(MIT-Lizenz, Copyright (c) 2025 thecem), die als Referenz diente. Vielen Dank!

„Octopus Energy“ und „Kraken“ sind Marken ihrer jeweiligen Inhaber. Dieses Projekt steht in keiner
Verbindung zu ihnen.

---

## English

**Octopus Energy Deutschland** is a Home Assistant custom integration for customers of
**Octopus Energy Germany**. It is **not an official Octopus Energy product** and uses the Kraken
GraphQL API, which is not officially documented for third parties.

**Features:** account balance, payment amount (Abschlag), latest bill; per electricity/gas market
location (MaLo) the current unit rate (incl. dynamic and time-of-use tariffs with `forecast` /
`timeslots` attributes), standing charge, tariff name, estimated annual consumption and meter
number (diagnostic, disabled by default). With a smart meter (or when the API reports no meter
for the MaLo, i.e. the meter type is unknown): consumption today/yesterday, last
meter data timestamp, and hourly **external statistics**
(`octopus_energy_de:<utility>_<malo>_consumption` and `_cost`) for the Energy dashboard.
Devices are named in Home Assistant's language ("Octopus account <number>", "Octopus electricity
<MaLo>", "Octopus gas <MaLo>" in English). The standing charge sensor has a `price_type` attribute
(`gross`, or `net` when no gross price is available).

**Requirements:** Home Assistant 2026.10+, an Octopus Energy Germany account with e-mail/password
login, a smart meter for consumption data (consumption sensors are created when the API reports a
smart meter or no meter at all for a MaLo; with only a conventional meter they are omitted).

**Installation:** HACS → ⋮ → Custom repositories → add `https://github.com/elexil/Octopus-Energy`
(type *Integration*), download, restart (or use the badge at the top). Manual: copy
`custom_components/octopus_energy_de` into `<config>/custom_components/` and restart. Then
*Settings → Devices & services → Add integration → Octopus Energy Deutschland* and enter your
e-mail and password.

**Updates:** account/tariff data every 30 minutes, smart meter data every hour (backfill up to
30 days).

**Limitations:** costs are calculated from the currently known unit rate (an approximation for past
hours when prices changed; no cost statistic for gas metered in m³); payment schedule and bill
queries are unverified and silently skipped if unsupported; new accounts or market locations
require reloading the integration; smart meter data arrives with a delay.

**Troubleshooting:** enable debug logging for `custom_components.octopus_energy_de`, download
diagnostics (personal data redacted; `consumption_status` explains missing consumption per
market location: `ok`, `no_data`, `error`, `skipped_no_smart_meter`) and open an issue at
<https://github.com/elexil/Octopus-Energy/issues>.

**Removal:** delete the integration entry, remove it in HACS (or delete the folder), restart.
Imported statistics can be deleted in *Developer tools → Statistics*.

Licensed under MIT. GraphQL queries were based on
[thecem/octopus_germany](https://github.com/thecem/octopus_germany) (MIT).
