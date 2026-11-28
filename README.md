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
- [Aktionen](#aktionen)
- [Datenaktualisierung](#datenaktualisierung)
- [Anwendungsbeispiele](#anwendungsbeispiele)
- [Zählerstand automatisch melden](#zählerstand-automatisch-melden)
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
- **Zählerstände (auch ohne Smart Meter):** letzter bei Octopus bekannter Zählerstand je
  Zählwerk sowie die Aktion **„Zählerstand melden“**, mit der du Zählerstände aus Home Assistant
  heraus an Octopus übermittelst.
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
| Letzter Zählerstand | kWh bzw. m³ | Neuester bei Octopus gespeicherter Zählerstand (gemeldet, abgelesen oder geschätzt). | je Zähler und Zählwerk, für das die API Zählerstände liefert – auch ohne Smart Meter |
| Datum letzter Zählerstand | Zeitstempel | Wann der neueste Zählerstand abgelesen wurde (für Dashboard-Karten). | wie „Letzter Zählerstand“ |

Hat eine Marktlokation mehrere Zählwerke (z. B. HT/NT), heißt der Sensor
„Letzter Zählerstand 1.8.1 (HT)“, „Letzter Zählerstand 1.8.2 (NT)“ usw.; bei nur einem Zählwerk
einfach „Letzter Zählerstand“. Die Sensoren werden für die beim Einrichten bzw. Neuladen
bekannten Zählwerke angelegt. Strom wird in kWh angezeigt, Gas in m³ (Zählerstand am Gaszähler).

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
| Letzter Zählerstand | `read_at` (Zeitpunkt der Ablesung), `type_of_read` (Art der Ablesung), `origin` (Herkunft, z. B. Kundenportal), `obis_code` (Zählwerk, z. B. `1-0:1.8.0`), `register_type`, `meter_number`. |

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

## Aktionen

### `octopus_energy_de.submit_meter_reading` – Zählerstand melden

Übermittelt einen Zählerstand an Octopus Energy. **Gemeldete Zählerstände werden für die
Abrechnung verwendet** – prüfe den Wert vor dem Melden.

| Feld | Pflicht | Beschreibung |
| --- | --- | --- |
| `device_id` | ja | Gerät der Marktlokation („Octopus Strom …“ bzw. „Octopus Gas …“). Die Auswahl zeigt nur diese Geräte, nicht das Konto. Zähler und Zählwerk werden automatisch gewählt, wenn es nur einen bzw. eines gibt. |
| `value` | ja | Zählerstand wie am Zähler angezeigt (Strom in kWh, Gas in m³), größer als 0. |
| `register` | nein (unter „Erweitert“) | OBIS-Kennzahl des Zählwerks, z. B. `1-0:1.8.0`. Standard: das einzige bekannte Zählwerk des Zählers; sind noch keine Zählerstände bekannt, bei Strom `1-0:1.8.0`. Bei mehreren Zählwerken (HT/NT) oder Gas ohne bekannte Zählerstände erforderlich. |
| `reading_date` | nein | Ablesedatum (nicht in der Zukunft). Standard: heute. |
| `meter_id` | nein (unter „Erweitert“) | Zähler-ID oder Zählernummer; nur nötig, wenn die Marktlokation mehrere Zähler hat. |

Vor dem Senden wird geprüft, dass der Wert nicht kleiner ist als der letzte bekannte Zählerstand
desselben Zählwerks (außer bei einem Ablesedatum vor diesem Zählerstand). Fehler der API (z. B.
`KT-DE-6414` ungültige Daten) werden mit Fehlercode als Meldung angezeigt. Nach erfolgreicher
Meldung werden die Kontodaten neu geladen, damit „Letzter Zählerstand“ aktualisiert wird
(Octopus übernimmt den Wert ggf. erst zeitversetzt). Erhält Home Assistant keine Antwort
(Zeitüberschreitung), wird **nicht** automatisch erneut gesendet – prüfe dann in der Octopus-App,
ob der Zählerstand angekommen ist.

Die Aktion liefert auf Wunsch eine Antwort (`response_variable`):

```yaml
reading_date: "2026-12-01"
number_of_readings_created: 1
meter_number: "1EMH0012345678"
register: "1-0:1.8.0"
```

Beispiel (Entwicklerwerkzeuge → Aktionen, YAML-Modus):

```yaml
action: octopus_energy_de.submit_meter_reading
data:
  device_id: 0123456789abcdef0123456789abcdef  # Gerät „Octopus Strom …“
  value: 12456.3
```

## Datenaktualisierung

Die Integration fragt die Octopus-API regelmäßig ab (Cloud-Polling):

| Daten | Intervall |
| --- | --- |
| Konto, Tarif, Preise, Abschlag, Rechnungen, Zählerstände | alle 30 Minuten (und nach dem Melden eines Zählerstands) |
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

## Zählerstand automatisch melden

Ohne Smart Meter erhält Octopus keine Messwerte; du meldest Zählerstände selbst. Mit einem
Strommessgerät mit Stromzangen (CT-Klemmen) im Zählerschrank, z. B. einem **Anker SOLIX Smart
Meter**, lässt sich der Zählerstand näherungsweise berechnen und regelmäßig melden:

**berechneter Zählerstand = letzter echter Zählerstand + seitdem vom Messgerät gemessener Netzbezug**

> **Wichtig:**
> - Stromzangen-Messgeräte sind **nicht geeicht** und weichen vom echten Zähler ab; die
>   Abweichung summiert sich mit der Zeit (Drift). Lies den **echten Zähler regelmäßig ab**
>   (z. B. alle paar Monate und unbedingt zur Jahresabrechnung), melde diesen Wert und setze die
>   Hilfswerte neu.
> - Gemeldete Zählerstände werden **Teil deiner Abrechnung**. Zu hoch gemeldete Werte lassen sich
>   nur über den Octopus-Kundenservice korrigieren. Melde im Zweifel lieber einen echten
>   abgelesenen Wert.
> - Verwende die Gesamt-**Netzbezug**sentität des Messgeräts (Energie aus dem Netz, steigend),
>   nicht den Hausverbrauch – bei einer PV-Anlage zählt der Zähler (1.8.0) nur den Bezug.

**1. Zwei Helfer anlegen** (Einstellungen → Geräte & Dienste → Helfer → Zahlenwert, Modus
Eingabefeld, Schrittweite 0,1, Maximum z. B. 999999):

- `input_number.zaehlerstand_abgelesen` – der zuletzt **am Zähler abgelesene** Stand (kWh),
- `input_number.messgeraet_bei_ablesung` – der Netzbezug-Gesamtwert des Messgeräts **zum
  Zeitpunkt dieser Ablesung** (kWh).

Beide Werte trägst du nach jeder echten Ablesung von Hand ein.

**2. Template-Sensor** (in `configuration.yaml`; Entitäts-ID des Messgeräts anpassen):

```yaml
template:
  - sensor:
      - name: "Zählerstand berechnet"
        unique_id: zaehlerstand_berechnet
        unit_of_measurement: kWh
        device_class: energy
        state_class: total_increasing
        availability: >
          {{ has_value('sensor.anker_solix_smart_meter_netzbezug_gesamt')
             and states('input_number.zaehlerstand_abgelesen') | float(0) > 0 }}
        state: >
          {{ (states('input_number.zaehlerstand_abgelesen') | float
              + states('sensor.anker_solix_smart_meter_netzbezug_gesamt') | float
              - states('input_number.messgeraet_bei_ablesung') | float) | round(1) }}
```

**3. Monatliche Automation** (Geräte-ID der Marktlokation „Octopus Strom …“ eintragen, z. B. über
den visuellen Editor auswählen):

```yaml
automation:
  - alias: "Octopus: Zählerstand monatlich melden"
    triggers:
      - trigger: time
        at: "08:00:00"
    conditions:
      - condition: template
        value_template: >
          {{ now().day == 1 and has_value('sensor.zaehlerstand_berechnet') }}
    actions:
      - action: octopus_energy_de.submit_meter_reading
        data:
          device_id: 0123456789abcdef0123456789abcdef
          value: "{{ states('sensor.zaehlerstand_berechnet') | float }}"
        response_variable: meldung
      - action: notify.notify
        data:
          message: >
            Zählerstand {{ states('sensor.zaehlerstand_berechnet') }} kWh
            (Zählwerk {{ meldung.register }}) für den {{ meldung.reading_date }} gemeldet.
```

Schlägt die Meldung fehl (z. B. weil der Wert kleiner als der letzte bei Octopus bekannte
Zählerstand ist), bricht die Automation ab; die Ursache steht im Automationsverlauf (Trace).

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
- Bis auf das Melden von Zählerständen werden ausschließlich Daten gelesen; Tarif, Abschlag o. Ä.
  lassen sich nicht ändern.
- Die Abfrage der Zählerstände und die Meldung sind nach dem Vorbild einer anderen Integration
  umgesetzt, aber noch nicht mit allen Zählertypen verifiziert. Liefert die API keine
  Zählerstände, entsteht kein Sensor „Letzter Zählerstand“; die Aktion funktioniert trotzdem.
  Die Einheit der Gas-Zählerstände (m³) liefert die API nicht mit; sie wird angenommen.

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

„Octopus Energy“, „Kraken“ und das Octopus-Maskottchen sind Marken ihrer jeweiligen Inhaber.
Dieses Projekt steht in keiner Verbindung zu ihnen. Das Integrations-Symbol stammt aus dem
[Home-Assistant-Brands-Repository](https://github.com/home-assistant/brands) und wird nur zur
Kennzeichnung des Dienstes verwendet; auf Wunsch des Markeninhabers wird es entfernt.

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

**Meter readings (also without a smart meter):** sensors "Latest meter reading" and "Latest meter reading date" (timestamp) per meter
register (kWh; gas in m³, assumed) with attributes `read_at`, `type_of_read`, `origin`,
`obis_code`, `register_type`, `meter_number`; named "Latest meter reading 1.8.1 (HT)" etc. when a
supply point has several registers.

**Action `octopus_energy_de.submit_meter_reading`:** submits a meter reading. Fields: `device_id`
(required, the electricity/gas supply point device), `value` (required, > 0, kWh or m³),
`register` (OBIS code; defaults to the only known register, or `1-0:1.8.0` for electricity
without known readings), `reading_date` (default today, not in the future), `meter_id` (only if
the supply point has several meters). Readings lower than the latest known reading of the
register are rejected. Optional response: `reading_date`, `number_of_readings_created`,
`meter_number`, `register`. Submitted readings are used for billing; a request without answer
(timeout) is never re-sent automatically. See the German section "Zählerstand automatisch
melden" for a template sensor + monthly automation that computes the reading from a CT-clamp
meter (e.g. Anker SOLIX Smart Meter): official reading + grid import measured since then. CT-clamp
meters are not calibrated and drift – read the real meter regularly and reset the helpers.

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
