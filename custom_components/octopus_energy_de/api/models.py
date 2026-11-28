"""Typed models parsed from Kraken GraphQL responses.

All monetary values are converted to EUR and all unit rates to EUR/kWh here, so the
rest of the integration never deals with cents.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Any, Final
from zoneinfo import ZoneInfo

CENT = Decimal(100)
# Time-of-use windows are defined in German local time, independent of the HA time zone.
TARIFF_TIMEZONE: Final = "Europe/Berlin"
_TARIFF_TZ: Final = ZoneInfo(TARIFF_TIMEZONE)


def tariff_local_time(at: datetime) -> time:
    """Return the wall-clock time of ``at`` in the tariff time zone (Europe/Berlin).

    Naive datetimes are assumed to already be in tariff local time.
    """
    if at.tzinfo is None:
        return at.time()
    return at.astimezone(_TARIFF_TZ).time()


class Utility(StrEnum):
    """Supply type of a market location."""

    ELECTRICITY = "electricity"
    GAS = "gas"


def to_decimal(value: Any) -> Decimal | None:
    """Convert API numbers (str/int/float) to Decimal; None for missing/invalid."""
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None


def cents_to_eur(value: Any) -> Decimal | None:
    """Convert a value in cents (minor units) to EUR."""
    dec = to_decimal(value)
    return None if dec is None else dec / CENT


def parse_datetime(value: Any) -> datetime | None:
    """Parse an ISO 8601 datetime string."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        return None


def parse_date(value: Any) -> date | None:
    """Parse an ISO date (also accepts full datetimes)."""
    if not value:
        return None
    text = str(value)
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def parse_time(value: Any) -> time | None:
    """Parse a HH:MM[:SS] time string."""
    if not value:
        return None
    try:
        return time.fromisoformat(str(value))
    except ValueError:
        return None


def _edges(connection: Any) -> list[dict[str, Any]]:
    """Return the nodes of a Relay connection (tolerates None)."""
    if not isinstance(connection, dict):
        return []
    return [
        edge["node"]
        for edge in connection.get("edges") or []
        if isinstance(edge, dict) and isinstance(edge.get("node"), dict)
    ]


@dataclass(slots=True)
class Ledger:
    """An account ledger (e.g. electricity or gas ledger)."""

    number: str | None
    ledger_type: str | None
    balance: Decimal | None  # EUR, positive = credit in favour of the customer

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Ledger:
        """Build from a ``LedgerType`` node."""
        return cls(
            number=data.get("number"),
            ledger_type=data.get("ledgerType"),
            balance=cents_to_eur(data.get("balance")),
        )


@dataclass(slots=True)
class TimeOfUseRate:
    """One timeslot of a time-of-use tariff."""

    name: str | None
    gross_eur_per_kwh: Decimal | None
    net_eur_per_kwh: Decimal | None
    windows: list[tuple[time, time]] = field(default_factory=list)

    def is_active(self, at: time | datetime) -> bool:
        """Return True if ``at`` lies in one of the activation windows.

        A ``datetime`` is converted to tariff local time first; a bare ``time`` is taken
        as tariff local time.
        """
        if isinstance(at, datetime):
            at = tariff_local_time(at)
        for start, end in self.windows:
            if start == end:
                return True
            if start < end and start <= at < end:
                return True
            if start > end and (at >= start or at < end):  # crosses midnight
                return True
        return False


@dataclass(slots=True)
class RateForecastSlot:
    """A (quarter-)hourly price of a dynamic tariff."""

    start: datetime
    end: datetime
    gross_eur_per_kwh: Decimal


@dataclass(slots=True)
class Agreement:
    """A supply agreement (tariff) for a market location."""

    id: str | None
    valid_from: datetime | None
    valid_to: datetime | None
    is_active: bool
    product_code: str | None
    product_name: str | None
    is_time_of_use: bool
    gross_eur_per_kwh: Decimal | None
    net_eur_per_kwh: Decimal | None
    standing_charge_net_eur_month: Decimal | None
    standing_charge_gross_eur_month: Decimal | None
    tou_rates: list[TimeOfUseRate] = field(default_factory=list)
    forecast: list[RateForecastSlot] = field(default_factory=list)

    @classmethod
    def from_api(cls, data: dict[str, Any], today: date | None = None) -> Agreement:
        """Build from an ``Agreement`` node."""
        product = data.get("product") or {}
        rate_info = data.get("unitRateInformation") or {}
        tou_rates = [
            TimeOfUseRate(
                name=rate.get("timeslotName"),
                gross_eur_per_kwh=cents_to_eur(rate.get("latestGrossUnitRateCentsPerKwh")),
                net_eur_per_kwh=cents_to_eur(rate.get("netUnitRateCentsPerKwh")),
                windows=[
                    (start, end)
                    for rule in rate.get("timeslotActivationRules") or []
                    if (start := parse_time(rule.get("activeFromTime"))) is not None
                    and (end := parse_time(rule.get("activeToTime"))) is not None
                ],
            )
            for rate in rate_info.get("rates") or []
        ]
        return cls(
            id=str(data["id"]) if data.get("id") is not None else None,
            valid_from=parse_datetime(data.get("validFrom")),
            valid_to=parse_datetime(data.get("validTo")),
            is_active=bool(data.get("isActive", True)),
            product_code=product.get("code"),
            product_name=product.get("fullName") or product.get("description"),
            is_time_of_use=bool(product.get("isTimeOfUse")) or bool(tou_rates),
            gross_eur_per_kwh=cents_to_eur(rate_info.get("latestGrossUnitRateCentsPerKwh")),
            net_eur_per_kwh=cents_to_eur(rate_info.get("netUnitRateCentsPerKwh")),
            standing_charge_net_eur_month=to_decimal(data.get("netMonthlyStandingCharge")),
            standing_charge_gross_eur_month=_current_gross_rate(
                data.get("standingChargeGrossRateInformation"), today
            ),
            tou_rates=tou_rates,
        )

    def current_unit_rate(self, at: datetime) -> Decimal | None:
        """Return the gross EUR/kWh price valid at ``at``."""
        for slot in self.forecast:
            if slot.start <= at < slot.end:
                return slot.gross_eur_per_kwh
        if self.tou_rates:
            local = tariff_local_time(at)
            for rate in self.tou_rates:
                if rate.is_active(local):
                    return rate.gross_eur_per_kwh
        return self.gross_eur_per_kwh

    def current_timeslot(self, at: datetime) -> str | None:
        """Return the active time-of-use timeslot name, if any."""
        local = tariff_local_time(at)
        for rate in self.tou_rates:
            if rate.is_active(local):
                return rate.name
        return None


def _current_gross_rate(info: Any, today: date | None) -> Decimal | None:
    """Pick the VAT period valid today from ``GrossRateInformation`` (list or object)."""
    entries = info if isinstance(info, list) else [info] if isinstance(info, dict) else []
    best: Decimal | None = None
    for entry in entries:
        start = parse_date(entry.get("date"))
        end = parse_date(entry.get("rateValidToDate"))
        rate = to_decimal(entry.get("grossRate"))
        if rate is None:
            continue
        if today is None or ((start is None or start <= today) and (end is None or today < end)):
            best = rate
    return best


# Unit of a register reading. Electricity registers count kWh. Gas meters in Germany show
# the volume in m³ and customers read that number off the display (UNVERIFIED: the API
# does not state the unit of ``gasMeterReadings.value``).
READING_UNITS: Final = {Utility.ELECTRICITY: "kWh", Utility.GAS: "m³"}


def _aware(value: datetime) -> datetime:
    """Return ``value`` with a time zone (naive values are tariff local time)."""
    return value if value.tzinfo is not None else value.replace(tzinfo=_TARIFF_TZ)


@dataclass(slots=True)
class MeterReading:
    """A register reading (Zählerstand) of a meter."""

    value: Decimal
    unit: str
    read_at: datetime | None
    obis_code: str
    type_of_read: str | None
    origin: str | None
    register_type: str | None

    @classmethod
    def from_api(cls, data: dict[str, Any], utility: Utility) -> MeterReading | None:
        """Build from an ``ElectricityRegisterReadingType``/``GasRegisterReadingType`` node."""
        value = to_decimal(data.get("value"))
        obis = data.get("registerObisCode")
        if value is None or not obis:
            return None
        read_at = parse_datetime(data.get("readAt"))
        return cls(
            value=value,
            unit=READING_UNITS[utility],
            read_at=_aware(read_at) if read_at is not None else None,
            obis_code=str(obis),
            type_of_read=_optional_str(data.get("typeOfRead")),
            origin=_optional_str(data.get("origin")),
            register_type=_optional_str(data.get("registerType")),
        )

    @property
    def read_on(self) -> date | None:
        """Return the reading date in tariff local time."""
        return self.read_at.astimezone(_TARIFF_TZ).date() if self.read_at else None


def _optional_str(value: Any) -> str | None:
    return str(value) if value not in (None, "") else None


def latest_readings(readings: list[MeterReading]) -> list[MeterReading]:
    """Return the newest reading per OBIS code (the API order is not relied upon)."""
    latest: dict[str, MeterReading] = {}
    for reading in readings:
        current = latest.get(reading.obis_code)
        if current is None or _reading_key(reading) > _reading_key(current):
            latest[reading.obis_code] = reading
    return [latest[code] for code in sorted(latest)]


_OLDEST: Final = datetime.min.replace(tzinfo=_TARIFF_TZ)


def _reading_key(reading: MeterReading) -> tuple[datetime, Decimal]:
    # Same timestamp (or none): the larger value wins - a counter only increases.
    return (reading.read_at or _OLDEST, reading.value)


def parse_meter_readings(data: dict[str, Any], utility: Utility) -> list[MeterReading]:
    """Parse ``METER_READINGS_QUERIES[utility]``; return the newest reading per register."""
    key = "electricityMeterReadings" if utility is Utility.ELECTRICITY else "gasMeterReadings"
    readings = [
        reading
        for node in _edges(data.get(key))
        if (reading := MeterReading.from_api(node, utility)) is not None
    ]
    return latest_readings(readings)


@dataclass(slots=True)
class Meter:
    """A physical meter at a market location."""

    id: str
    number: str | None
    meter_type: str | None
    melo_number: str | None
    is_smart: bool
    # Newest reading per register (from the optional meter readings query).
    readings: list[MeterReading] = field(default_factory=list)

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Meter:
        """Build from a meter node."""
        return cls(
            id=str(data.get("id")),
            number=data.get("number"),
            meter_type=data.get("meterType"),
            melo_number=data.get("meloNumber"),
            is_smart=bool(data.get("shouldReceiveSmartMeterData")),
        )

    @property
    def has_id(self) -> bool:
        """Return True if the API returned a meter id (needed for readings)."""
        return self.id not in ("", "None")

    def reading(self, obis_code: str) -> MeterReading | None:
        """Return the newest known reading of a register."""
        return next((r for r in self.readings if r.obis_code == obis_code), None)


@dataclass(slots=True)
class MeterReadingSubmission:
    """Result of ``createElectricityMeterReadings`` / ``createGasMeterReadings``."""

    reading_date: date | None
    number_of_readings_created: int | None

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> MeterReadingSubmission:
        """Build from the mutation payload."""
        count = data.get("numberOfReadingsCreated")
        return cls(
            reading_date=parse_date(data.get("readingDate")),
            number_of_readings_created=count if isinstance(count, int) else None,
        )


@dataclass(slots=True)
class MarketLocation:
    """A Marktlokation (MaLo): one supply point for electricity or gas."""

    malo_number: str
    utility: Utility
    property_id: str
    reference_consumption: Decimal | None
    meters: list[Meter] = field(default_factory=list)
    agreements: list[Agreement] = field(default_factory=list)

    @property
    def has_smart_meter(self) -> bool:
        """Return True if interval data can be expected."""
        return any(meter.is_smart for meter in self.meters)

    def active_agreement(self, at: datetime) -> Agreement | None:
        """Return the agreement that is valid at ``at``."""
        candidates = [
            agreement
            for agreement in self.agreements
            if (agreement.valid_from is None or agreement.valid_from <= at)
            and (agreement.valid_to is None or at < agreement.valid_to)
        ]
        active = [agreement for agreement in candidates if agreement.is_active]
        pool = active or candidates
        return pool[-1] if pool else None


@dataclass(slots=True)
class Property:
    """A property (address) with its market locations."""

    id: str
    address: str | None
    market_locations: list[MarketLocation] = field(default_factory=list)

    @classmethod
    def from_api(cls, data: dict[str, Any], today: date | None = None) -> Property:
        """Build from a ``PropertyType`` node."""
        prop_id = str(data.get("id"))
        malos: list[MarketLocation] = []
        for key, utility in (("electricityMalos", Utility.ELECTRICITY), ("gasMalos", Utility.GAS)):
            for malo in data.get(key) or []:
                if not malo.get("maloNumber"):
                    continue
                malos.append(
                    MarketLocation(
                        malo_number=str(malo["maloNumber"]),
                        utility=utility,
                        property_id=prop_id,
                        reference_consumption=to_decimal(malo.get("referenceConsumption")),
                        meters=[Meter.from_api(m) for m in malo.get("meters") or []],
                        agreements=[
                            Agreement.from_api(a, today) for a in malo.get("agreements") or []
                        ],
                    )
                )
        return cls(id=prop_id, address=data.get("address"), market_locations=malos)


@dataclass(slots=True)
class PaymentSchedule:
    """A payment schedule (Abschlag)."""

    id: str | None
    valid_from: date | None
    valid_to: date | None
    amount_eur: Decimal | None
    payment_day: int | None
    frequency: str | None
    frequency_multiplier: int | None
    is_variable: bool
    is_payment_holiday: bool

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> PaymentSchedule:
        """Build from a ``PaymentScheduleType`` node."""
        day = data.get("paymentDay")
        mult = data.get("paymentFrequencyMultiplier")
        return cls(
            id=str(data["id"]) if data.get("id") is not None else None,
            valid_from=parse_date(data.get("validFrom")),
            valid_to=parse_date(data.get("validTo")),
            amount_eur=cents_to_eur(data.get("paymentAmount")),
            payment_day=int(day) if isinstance(day, int | str) and str(day).isdigit() else None,
            frequency=data.get("paymentFrequency"),
            frequency_multiplier=int(mult) if isinstance(mult, int) else None,
            is_variable=bool(data.get("isVariablePaymentAmount")),
            is_payment_holiday=bool(data.get("isPaymentHoliday")),
        )

    def is_valid_on(self, day: date) -> bool:
        """Return True if the schedule applies on ``day``."""
        return (self.valid_from is None or self.valid_from <= day) and (
            self.valid_to is None or day < self.valid_to
        )


@dataclass(slots=True)
class Bill:
    """An issued bill (statement/invoice)."""

    id: str | None
    bill_type: str | None
    type_name: str | None  # GraphQL ``__typename`` (StatementType, InvoiceType, ...)
    from_date: date | None
    to_date: date | None
    issued_date: date | None
    payment_due_date: date | None
    total_gross_eur: Decimal | None
    closing_balance_eur: Decimal | None

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Bill:
        """Build from a ``BillInterface`` node."""
        gross = None
        for key in ("totalCharges", "periodTotalCharges"):
            totals = data.get(key)
            if isinstance(totals, dict) and totals.get("grossTotal") is not None:
                gross = totals["grossTotal"]
                break
        if gross is None:
            gross = next(
                (
                    data[key]
                    for key in ("invoiceGrossAmount", "preKrakenGrossAmount", "grossAmount")
                    if data.get(key) is not None
                ),
                None,
            )
        closing = data.get("closingBalance")
        if closing is None:
            closing = data.get("periodClosingBalance")
        return cls(
            id=str(data["id"]) if data.get("id") is not None else None,
            bill_type=data.get("billType"),
            type_name=data.get("__typename"),
            from_date=parse_date(data.get("fromDate")),
            to_date=parse_date(data.get("toDate")),
            issued_date=parse_date(data.get("issuedDate")),
            payment_due_date=parse_date(data.get("paymentDueDate")),
            total_gross_eur=cents_to_eur(gross),
            closing_balance_eur=cents_to_eur(closing),
        )


@dataclass(slots=True)
class Measurement:
    """One interval consumption value."""

    start: datetime
    end: datetime
    value: Decimal
    unit: str | None

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Measurement | None:
        """Build from a measurement node; None if it is not an interval value."""
        start = parse_datetime(data.get("startAt"))
        end = parse_datetime(data.get("endAt"))
        value = to_decimal(data.get("value"))
        if start is None or end is None or value is None:
            return None
        return cls(start=start, end=end, value=value, unit=data.get("unit"))


@dataclass(slots=True)
class Account:
    """Everything known about one customer account."""

    number: str
    ledgers: list[Ledger] = field(default_factory=list)
    properties: list[Property] = field(default_factory=list)
    payment_schedules: list[PaymentSchedule] = field(default_factory=list)
    bills: list[Bill] = field(default_factory=list)

    @property
    def market_locations(self) -> list[MarketLocation]:
        """Return all market locations across properties."""
        return [malo for prop in self.properties for malo in prop.market_locations]

    @property
    def balance_eur(self) -> Decimal | None:
        """Return the summed balance of all ledgers that have one."""
        values = [ledger.balance for ledger in self.ledgers if ledger.balance is not None]
        return sum(values, Decimal(0)) if values else None

    def current_payment_schedule(self, day: date) -> PaymentSchedule | None:
        """Return the payment schedule valid on ``day``."""
        valid = [s for s in self.payment_schedules if s.is_valid_on(day)]
        valid.sort(key=lambda s: s.valid_from or date.min)
        return valid[-1] if valid else None

    @property
    def latest_bill(self) -> Bill | None:
        """Return the most recently issued bill."""
        dated = [bill for bill in self.bills if bill.issued_date is not None]
        if not dated:
            return None
        return max(dated, key=lambda bill: bill.issued_date or date.min)

    @classmethod
    def from_api(cls, number: str, data: dict[str, Any], today: date | None = None) -> Account:
        """Build from the ``account`` object of ``ACCOUNT_QUERY``."""
        return cls(
            number=number,
            ledgers=[Ledger.from_api(item) for item in data.get("ledgers") or []],
            properties=[Property.from_api(p, today) for p in data.get("allProperties") or []],
        )

    def apply_forecast(self, data: dict[str, Any]) -> None:
        """Attach dynamic-tariff forecasts from ``RATE_FORECAST_QUERY``."""
        by_id = {
            (malo.malo_number, agreement.id): agreement
            for malo in self.market_locations
            for agreement in malo.agreements
        }
        for prop in data.get("allProperties") or []:
            for malo in prop.get("electricityMalos") or []:
                for raw in malo.get("agreements") or []:
                    agreement = by_id.get((str(malo.get("maloNumber")), str(raw.get("id"))))
                    if agreement is None:
                        continue
                    slots: list[RateForecastSlot] = []
                    for slot in raw.get("unitRateForecast") or []:
                        start = parse_datetime(slot.get("validFrom"))
                        end = parse_datetime(slot.get("validTo"))
                        info = slot.get("unitRateInformation") or {}
                        price = cents_to_eur(info.get("latestGrossUnitRateCentsPerKwh"))
                        if start and end and price is not None:
                            slots.append(RateForecastSlot(start, end, price))
                    agreement.forecast = sorted(slots, key=lambda s: s.start)

    def apply_payment_schedules(self, data: dict[str, Any]) -> None:
        """Attach payment schedules from ``PAYMENT_SCHEDULES_QUERY``."""
        self.payment_schedules = [
            PaymentSchedule.from_api(node) for node in _edges(data.get("paymentSchedules"))
        ]

    def apply_bills(self, data: dict[str, Any]) -> None:
        """Attach bills from ``BILLS_QUERY``."""
        self.bills = [Bill.from_api(node) for node in _edges(data.get("bills"))]


def parse_measurements(data: dict[str, Any]) -> tuple[list[Measurement], str | None]:
    """Parse one page of ``MEASUREMENTS_QUERY``; return values and next cursor."""
    connection = ((data.get("property") or {}).get("measurements")) or {}
    items = [m for node in _edges(connection) if (m := Measurement.from_api(node)) is not None]
    page = connection.get("pageInfo") or {}
    cursor = page.get("endCursor") if page.get("hasNextPage") else None
    return items, cursor
