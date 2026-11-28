"""Tests for the response models (parsing and unit conversion)."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Any

import pytest

from custom_components.octopus_energy_de.api import (
    Account,
    Agreement,
    Bill,
    Ledger,
    MarketLocation,
    Measurement,
    Meter,
    MeterReading,
    MeterReadingSubmission,
    PaymentSchedule,
    Property,
    TimeOfUseRate,
    Utility,
)
from custom_components.octopus_energy_de.api.models import (
    cents_to_eur,
    latest_readings,
    parse_date,
    parse_datetime,
    parse_measurements,
    parse_meter_readings,
    parse_time,
    to_decimal,
)

from .conftest import ACCOUNT_NUMBER, build_account, load_fixture

CET = timezone(timedelta(hours=1))


def _account_raw() -> dict[str, Any]:
    return load_fixture("account.json")["data"]["account"]


def _agreement(**overrides: Any) -> Agreement:
    base = Agreement.from_api({"id": 1, "product": {"code": "X"}})
    for key, value in overrides.items():
        setattr(base, key, value)
    return base


# --------------------------------------------------------------- primitives


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("28.50", Decimal("28.50")),
        (12345, Decimal(12345)),
        (1.5, Decimal("1.5")),
        (None, None),
        ("", None),
        ("abc", None),
    ],
)
def test_to_decimal(value: Any, expected: Decimal | None) -> None:
    assert to_decimal(value) == expected


def test_cents_to_eur() -> None:
    assert cents_to_eur(12345) == Decimal("123.45")
    assert cents_to_eur("-2500") == Decimal("-25")
    assert cents_to_eur("28.50") == Decimal("0.285")
    assert cents_to_eur(None) is None
    assert cents_to_eur("x") is None


def test_parse_helpers() -> None:
    assert parse_datetime("2025-01-01T00:00:00+01:00") == datetime(2025, 1, 1, tzinfo=CET)
    assert parse_datetime("2026-11-27T00:00:00Z") == datetime(2026, 11, 27, tzinfo=UTC)
    assert parse_datetime(None) is None
    assert parse_datetime("garbage") is None
    assert parse_date("2026-01-10") == date(2026, 1, 10)
    assert parse_date("2026-01-10T12:00:00+01:00") == date(2026, 1, 10)
    assert parse_date("") is None
    assert parse_date("10.01.2026") is None
    assert parse_time("06:00:00") == time(6)
    assert parse_time("22:30") == time(22, 30)
    assert parse_time(None) is None
    assert parse_time("25:99") is None


# ------------------------------------------------------------------ account


def test_account_parsing_full() -> None:
    account = build_account()
    assert account.number == ACCOUNT_NUMBER
    assert account.ledgers == [
        Ledger("L-1", "ELECTRICITY_LEDGER", Decimal("123.45")),
        Ledger("L-2", "GAS_LEDGER", Decimal("-25")),
    ]
    assert account.balance_eur == Decimal("98.45")

    assert len(account.properties) == 1
    prop = account.properties[0]
    assert prop.id == "98765"
    assert prop.address == "Musterstraße 1, 12345 Musterstadt"

    electricity, gas = account.market_locations
    assert electricity.utility is Utility.ELECTRICITY
    assert electricity.malo_number == "51234567890"
    assert electricity.property_id == "98765"
    assert electricity.reference_consumption == Decimal(2500)
    assert electricity.has_smart_meter is True
    assert electricity.meters == [
        Meter("m1", "1EMH0012345678", "SMART", "DE0001234567890000000000000000001", True)
    ]
    agreement = electricity.agreements[0]
    assert agreement.id == "1001"
    assert agreement.valid_from == datetime(2025, 1, 1, tzinfo=CET)
    assert agreement.valid_to is None
    assert agreement.is_active is True
    assert agreement.product_code == "OE-DYN-25"
    assert agreement.product_name == "Octopus Dynamic"
    assert agreement.is_time_of_use is False
    assert agreement.gross_eur_per_kwh == Decimal("0.285")
    assert agreement.net_eur_per_kwh == Decimal("0.2395")
    assert agreement.standing_charge_net_eur_month == Decimal("10.08")
    # standing charge given as a list of VAT periods
    assert agreement.standing_charge_gross_eur_month == Decimal("12.00")
    assert agreement.tou_rates == []
    assert agreement.forecast == []

    assert gas.utility is Utility.GAS
    assert gas.has_smart_meter is False
    gas_agreement = gas.agreements[0]
    assert gas_agreement.gross_eur_per_kwh == Decimal("0.098")
    # standing charge given as a single object
    assert gas_agreement.standing_charge_gross_eur_month == Decimal("13.09")

    assert [s.id for s in account.payment_schedules] == ["ps1", "ps2"]
    schedule = account.payment_schedules[1]
    assert schedule == PaymentSchedule(
        id="ps2",
        valid_from=date(2026, 1, 1),
        valid_to=None,
        amount_eur=Decimal(95),
        payment_day=15,
        frequency="Monthly",
        frequency_multiplier=1,
        is_variable=False,
        is_payment_holiday=False,
    )
    assert account.bills[0] == Bill(
        id="b1",
        bill_type="STATEMENT",
        type_name="StatementType",
        from_date=date(2025, 1, 1),
        to_date=date(2025, 12, 31),
        issued_date=date(2026, 1, 10),
        payment_due_date=date(2026, 1, 24),
        total_gross_eur=Decimal(1100),
        closing_balance_eur=Decimal(-15),
    )


def test_bill_amounts_for_all_bill_types() -> None:
    account = Account(number="A-1")
    account.apply_bills(load_fixture("bills_mixed.json")["data"]["account"])
    by_id = {bill.id: bill for bill in account.bills}

    invoice = by_id["inv1"]
    assert invoice.type_name == "InvoiceType"
    assert invoice.total_gross_eur == Decimal("85.50")
    assert invoice.closing_balance_eur is None

    period = by_id["pbd1"]
    assert period.type_name == "PeriodBasedDocumentType"
    assert period.total_gross_eur == Decimal("1234.56")
    assert period.closing_balance_eur == Decimal("-23.45")

    assert by_id["pk1"].total_gross_eur == Decimal(999)
    collective = by_id["cb1"]
    assert collective.type_name == "CollectiveBillType"
    assert collective.total_gross_eur is None
    assert account.latest_bill is period


def test_bill_prefers_total_charges_and_tolerates_missing_type() -> None:
    bill = Bill.from_api(
        {"id": 1, "grossAmount": 500, "totalCharges": {"grossTotal": 700}, "issuedDate": None}
    )
    assert bill.total_gross_eur == Decimal(7)
    assert bill.type_name is None
    fallback = Bill.from_api({"grossAmount": 500, "totalCharges": {"grossTotal": None}})
    assert fallback.total_gross_eur == Decimal(5)
    malformed = Bill.from_api({"totalCharges": "x"})
    assert malformed.total_gross_eur is None


def test_account_empty_and_malformed() -> None:
    account = Account.from_api(
        "A-1",
        {
            "ledgers": None,
            "allProperties": [
                {
                    "id": 5,
                    "electricityMalos": [{"maloNumber": None}, {"maloNumber": ""}],
                    "gasMalos": None,
                }
            ],
        },
    )
    assert account.ledgers == []
    assert account.balance_eur is None
    assert account.properties[0].id == "5"
    assert account.properties[0].address is None
    assert account.market_locations == []
    assert account.latest_bill is None
    assert account.current_payment_schedule(date(2026, 1, 1)) is None

    assert Account.from_api("A-2", {}).properties == []


def test_balance_ignores_ledgers_without_balance() -> None:
    account = Account(
        "A",
        ledgers=[Ledger("1", None, None), Ledger("2", None, Decimal("1.5"))],
    )
    assert account.balance_eur == Decimal("1.5")
    assert Account("A", ledgers=[Ledger("1", None, None)]).balance_eur is None


def test_current_payment_schedule() -> None:
    account = build_account()
    assert account.current_payment_schedule(date(2025, 6, 1)).id == "ps1"  # type: ignore[union-attr]
    # validTo is exclusive
    assert account.current_payment_schedule(date(2026, 1, 1)).id == "ps2"  # type: ignore[union-attr]
    assert account.current_payment_schedule(date(2026, 11, 28)).id == "ps2"  # type: ignore[union-attr]
    assert account.current_payment_schedule(date(2024, 12, 31)) is None


def test_current_payment_schedule_open_ended_overlap() -> None:
    account = Account("A")
    account.apply_payment_schedules(
        {
            "paymentSchedules": {
                "edges": [
                    {"node": {"id": "late", "validFrom": "2026-05-01"}},
                    {"node": {"id": "nostart"}},
                    {"node": {"id": "early", "validFrom": "2026-01-01"}},
                    "garbage",
                    {"node": None},
                ]
            }
        }
    )
    assert [s.id for s in account.payment_schedules] == ["late", "nostart", "early"]
    assert account.current_payment_schedule(date(2026, 6, 1)).id == "late"  # type: ignore[union-attr]
    assert account.current_payment_schedule(date(2025, 6, 1)).id == "nostart"  # type: ignore[union-attr]


@pytest.mark.parametrize(
    ("raw", "day", "mult"),
    [
        ({"paymentDay": "7", "paymentFrequencyMultiplier": "2"}, 7, None),
        ({"paymentDay": "x"}, None, None),
        ({"paymentDay": None, "paymentFrequencyMultiplier": 3}, None, 3),
        ({"paymentDay": 1.5}, None, None),
    ],
)
def test_payment_schedule_malformed(raw: dict[str, Any], day: int | None, mult: int | None) -> None:
    schedule = PaymentSchedule.from_api(raw)
    assert schedule.id is None
    assert schedule.payment_day == day
    assert schedule.frequency_multiplier == mult
    assert schedule.amount_eur is None
    assert schedule.is_valid_on(date(2000, 1, 1))


def test_latest_bill() -> None:
    account = build_account()
    assert account.latest_bill is not None
    assert account.latest_bill.id == "b1"
    account.apply_bills(
        {
            "bills": {
                "edges": [
                    {"node": {"id": "undated"}},
                    {"node": {"id": "old", "issuedDate": "2024-01-01"}},
                ]
            }
        }
    )
    assert account.latest_bill is not None
    assert account.latest_bill.id == "old"
    assert account.bills[0].total_gross_eur is None
    account.apply_bills({"bills": {"edges": [{"node": {"id": 3}}]}})
    assert account.bills[0].id == "3"
    assert account.latest_bill is None
    account.apply_bills({"bills": None})
    assert account.bills == []


# --------------------------------------------------------------- agreements


@pytest.mark.parametrize(
    ("info", "today", "expected"),
    [
        (
            [
                {"date": "2024-01-01", "grossRate": "11.00", "rateValidToDate": "2026-01-01"},
                {"date": "2026-01-01", "grossRate": "12.00", "rateValidToDate": None},
            ],
            date(2025, 6, 1),
            Decimal("11.00"),
        ),
        (
            [
                {"date": "2024-01-01", "grossRate": "11.00", "rateValidToDate": "2026-01-01"},
                {"date": "2026-01-01", "grossRate": "12.00", "rateValidToDate": None},
            ],
            date(2026, 1, 1),
            Decimal("12.00"),
        ),
        (
            [
                {"date": "2024-01-01", "grossRate": "11.00", "rateValidToDate": "2026-01-01"},
                {"date": "2026-01-01", "grossRate": "12.00", "rateValidToDate": None},
            ],
            None,
            Decimal("12.00"),
        ),
        (
            [{"date": "2027-01-01", "grossRate": "15.00"}],
            date(2026, 1, 1),
            None,
        ),
        ([{"date": None, "grossRate": None}], None, None),
        ({"grossRate": "9.99"}, date(2026, 1, 1), Decimal("9.99")),
        (None, date(2026, 1, 1), None),
        ("nonsense", None, None),
    ],
)
def test_standing_charge_vat_period(info: Any, today: date | None, expected: Any) -> None:
    agreement = Agreement.from_api({"standingChargeGrossRateInformation": info}, today)
    assert agreement.standing_charge_gross_eur_month == expected


def test_agreement_minimal() -> None:
    agreement = Agreement.from_api({})
    assert agreement.id is None
    assert agreement.is_active is True
    assert agreement.product_name is None
    assert agreement.is_time_of_use is False
    assert agreement.gross_eur_per_kwh is None
    assert agreement.current_unit_rate(datetime(2026, 1, 1, tzinfo=UTC)) is None
    assert agreement.current_timeslot(datetime(2026, 1, 1, tzinfo=UTC)) is None


def test_agreement_product_name_falls_back_to_description() -> None:
    agreement = Agreement.from_api({"product": {"fullName": "", "description": "Desc"}})
    assert agreement.product_name == "Desc"


def _tou_agreement() -> Agreement:
    raw = load_fixture("account_tou.json")["data"]["account"]["allProperties"][0]
    return Agreement.from_api(raw["electricityMalos"][0]["agreements"][0])


def test_tou_parsing() -> None:
    agreement = _tou_agreement()
    assert agreement.is_time_of_use is True
    assert agreement.gross_eur_per_kwh is None
    assert agreement.tou_rates == [
        TimeOfUseRate("HOCHTARIF", Decimal("0.3"), Decimal("0.2521"), [(time(6), time(22))]),
        TimeOfUseRate("NIEDERTARIF", Decimal("0.2"), Decimal("0.1681"), [(time(22), time(6))]),
    ]


@pytest.mark.parametrize(
    ("at", "rate", "slot"),
    [
        (time(6, 0), Decimal("0.3"), "HOCHTARIF"),
        (time(12, 0), Decimal("0.3"), "HOCHTARIF"),
        (time(21, 59, 59), Decimal("0.3"), "HOCHTARIF"),
        (time(22, 0), Decimal("0.2"), "NIEDERTARIF"),  # window crossing midnight
        (time(23, 30), Decimal("0.2"), "NIEDERTARIF"),
        (time(0, 0), Decimal("0.2"), "NIEDERTARIF"),
        (time(5, 59), Decimal("0.2"), "NIEDERTARIF"),
    ],
)
def test_tou_current_rate(at: time, rate: Decimal, slot: str) -> None:
    agreement = _tou_agreement()
    moment = datetime.combine(date(2026, 11, 28), at, tzinfo=CET)
    assert agreement.current_unit_rate(moment) == rate
    assert agreement.current_timeslot(moment) == slot


def test_tou_window_rules() -> None:
    always = TimeOfUseRate("ALL", Decimal(1), None, [(time(0), time(0))])
    assert always.is_active(time(13, 37))
    never = TimeOfUseRate("NONE", Decimal(1), None, [])
    assert not never.is_active(time(13, 37))
    gap = TimeOfUseRate("GAP", Decimal(1), None, [(time(8), time(10)), (time(14), time(16))])
    assert gap.is_active(time(9))
    assert not gap.is_active(time(12))
    assert gap.is_active(time(15))


@pytest.mark.parametrize(
    ("moment", "rate", "slot"),
    [
        # 05:30 UTC == 06:30 CET -> day rate, although 05:30 is in the night window
        (datetime(2026, 11, 28, 5, 30, tzinfo=UTC), Decimal("0.3"), "HOCHTARIF"),
        # 21:30 UTC == 22:30 CET -> night rate
        (datetime(2026, 11, 28, 21, 30, tzinfo=UTC), Decimal("0.2"), "NIEDERTARIF"),
        # summer time: 04:30 UTC == 06:30 CEST
        (datetime(2026, 7, 1, 4, 30, tzinfo=UTC), Decimal("0.3"), "HOCHTARIF"),
        # 22:30 in New York == 04:30 CET next day -> night rate
        (
            datetime(2026, 11, 27, 22, 30, tzinfo=timezone(timedelta(hours=-5))),
            Decimal("0.2"),
            "NIEDERTARIF",
        ),
        # naive datetimes are taken as tariff local time
        (datetime(2026, 11, 28, 6, 30), Decimal("0.3"), "HOCHTARIF"),
    ],
)
def test_tou_evaluated_in_tariff_timezone(moment: datetime, rate: Decimal, slot: str) -> None:
    agreement = _tou_agreement()
    assert agreement.current_unit_rate(moment) == rate
    assert agreement.current_timeslot(moment) == slot
    assert any(r.is_active(moment) for r in agreement.tou_rates if r.name == slot)


def test_tariff_timezone_constant() -> None:
    from custom_components.octopus_energy_de.api.models import TARIFF_TIMEZONE, tariff_local_time
    from custom_components.octopus_energy_de.const import TIMEZONE

    assert TARIFF_TIMEZONE == TIMEZONE == "Europe/Berlin"
    assert tariff_local_time(datetime(2026, 11, 28, 5, 30, tzinfo=UTC)) == time(6, 30)


def test_tou_fallback_to_flat_rate_outside_windows() -> None:
    agreement = _agreement(
        gross_eur_per_kwh=Decimal("0.25"),
        tou_rates=[TimeOfUseRate("DAY", Decimal("0.3"), None, [(time(8), time(10))])],
    )
    noon = datetime(2026, 1, 1, 12, tzinfo=CET)
    assert agreement.current_unit_rate(noon) == Decimal("0.25")
    assert agreement.current_timeslot(noon) is None


def test_tou_invalid_rules_dropped() -> None:
    agreement = Agreement.from_api(
        {
            "unitRateInformation": {
                "rates": [
                    {
                        "timeslotName": "X",
                        "latestGrossUnitRateCentsPerKwh": "10",
                        "timeslotActivationRules": [
                            {"activeFromTime": "bad", "activeToTime": "06:00"},
                            {"activeFromTime": "06:00", "activeToTime": None},
                            {"activeFromTime": "01:00", "activeToTime": "02:00"},
                        ],
                    }
                ]
            }
        }
    )
    assert agreement.is_time_of_use is True
    assert agreement.tou_rates[0].windows == [(time(1), time(2))]


def test_forecast_applied_and_used() -> None:
    account = build_account()
    account.apply_forecast(load_fixture("forecast.json")["data"]["account"])
    agreement = account.market_locations[0].agreements[0]
    assert len(agreement.forecast) == 48
    assert agreement.forecast[0].start == datetime(2026, 11, 28, tzinfo=CET)
    assert [s.start for s in agreement.forecast] == sorted(s.start for s in agreement.forecast)
    assert agreement.current_unit_rate(datetime(2026, 11, 28, 10, 30, tzinfo=CET)) == Decimal(
        "0.20"
    )
    assert agreement.current_unit_rate(datetime(2026, 11, 28, 9, 59, tzinfo=CET)) == Decimal("0.29")
    # same instant expressed in UTC
    assert agreement.current_unit_rate(datetime(2026, 11, 28, 8, 0, tzinfo=UTC)) == Decimal("0.29")
    # outside the forecast -> flat rate
    assert agreement.current_unit_rate(datetime(2026, 12, 5, tzinfo=CET)) == Decimal("0.285")
    # gas agreements untouched
    assert account.market_locations[1].agreements[0].forecast == []


def test_forecast_tolerates_bad_data() -> None:
    account = build_account()
    account.apply_forecast(
        {
            "allProperties": [
                {
                    "electricityMalos": [
                        {
                            "maloNumber": "51234567890",
                            "agreements": [
                                {"id": "9999", "unitRateForecast": []},  # unknown agreement
                                {
                                    "id": "1001",
                                    "unitRateForecast": [
                                        {"validFrom": None, "validTo": "2026-11-28T01:00:00Z"},
                                        {
                                            "validFrom": "2026-11-28T00:00:00Z",
                                            "validTo": "2026-11-28T01:00:00Z",
                                            "unitRateInformation": None,
                                        },
                                        {
                                            "validFrom": "2026-11-28T02:00:00Z",
                                            "validTo": "2026-11-28T03:00:00Z",
                                            "unitRateInformation": {
                                                "latestGrossUnitRateCentsPerKwh": "-1.5"
                                            },
                                        },
                                    ],
                                },
                            ],
                        },
                        {"maloNumber": "unknown", "agreements": [{"id": "1001"}]},
                    ]
                },
                {"electricityMalos": None},
            ]
        }
    )
    forecast = account.market_locations[0].agreements[0].forecast
    assert len(forecast) == 1
    assert forecast[0].gross_eur_per_kwh == Decimal("-0.015")  # negative prices are kept


def test_forecast_wins_over_tou() -> None:
    agreement = _tou_agreement()
    account = Account(
        "A",
        properties=[
            Property(
                "p",
                None,
                [MarketLocation("M", Utility.ELECTRICITY, "p", None, agreements=[agreement])],
            )
        ],
    )
    account.apply_forecast(
        {
            "allProperties": [
                {
                    "electricityMalos": [
                        {
                            "maloNumber": "M",
                            "agreements": [
                                {
                                    "id": "1001",
                                    "unitRateForecast": [
                                        {
                                            "validFrom": "2026-11-28T10:00:00+01:00",
                                            "validTo": "2026-11-28T11:00:00+01:00",
                                            "unitRateInformation": {
                                                "latestGrossUnitRateCentsPerKwh": "5"
                                            },
                                        }
                                    ],
                                }
                            ],
                        }
                    ]
                }
            ]
        }
    )
    assert agreement.current_unit_rate(datetime(2026, 11, 28, 10, 30, tzinfo=CET)) == Decimal(
        "0.05"
    )
    assert agreement.current_unit_rate(datetime(2026, 11, 28, 11, 30, tzinfo=CET)) == Decimal("0.3")


# ------------------------------------------------------------- market location


def test_active_agreement_selection() -> None:
    old = _agreement(
        id="old",
        valid_from=datetime(2024, 1, 1, tzinfo=CET),
        valid_to=datetime(2025, 1, 1, tzinfo=CET),
        is_active=False,
    )
    current = _agreement(id="cur", valid_from=datetime(2025, 1, 1, tzinfo=CET), valid_to=None)
    malo = MarketLocation("M", Utility.ELECTRICITY, "p", None, agreements=[old, current])
    assert malo.active_agreement(datetime(2024, 6, 1, tzinfo=CET)) is old  # inactive fallback
    assert malo.active_agreement(datetime(2025, 1, 1, tzinfo=CET)) is current  # validTo exclusive
    assert malo.active_agreement(datetime(2026, 11, 28, tzinfo=CET)) is current
    assert malo.active_agreement(datetime(2023, 1, 1, tzinfo=CET)) is None
    assert MarketLocation("M", Utility.GAS, "p", None).active_agreement(datetime.now(UTC)) is None


def test_active_agreement_prefers_active_flag() -> None:
    inactive = _agreement(id="a", valid_from=None, is_active=False)
    active = _agreement(id="b", valid_from=None, is_active=True)
    malo = MarketLocation("M", Utility.ELECTRICITY, "p", None, agreements=[active, inactive])
    assert malo.active_agreement(datetime.now(UTC)) is active


def test_market_location_without_meters() -> None:
    malo = MarketLocation("M", Utility.ELECTRICITY, "p", None)
    assert malo.has_smart_meter is False


def test_meter_minimal() -> None:
    meter = Meter.from_api({"id": 7})
    assert meter == Meter("7", None, None, None, False)


def test_property_parsing_skips_invalid_malos() -> None:
    prop = Property.from_api(
        {"id": "1", "electricityMalos": [{"maloNumber": 42, "agreements": None, "meters": None}]}
    )
    assert prop.market_locations[0].malo_number == "42"
    assert prop.market_locations[0].agreements == []
    assert prop.market_locations[0].reference_consumption is None


# --------------------------------------------------------------- measurements


def test_parse_measurements_pages() -> None:
    items, cursor = parse_measurements(load_fixture("measurements_page1.json")["data"])
    assert cursor == "c1"
    assert len(items) == 4
    assert items[0] == Measurement(
        datetime(2026, 11, 26, 23, tzinfo=UTC),
        datetime(2026, 11, 26, 23, 15, tzinfo=UTC),
        Decimal("0.125"),
        "kWh",
    )
    _, cursor = parse_measurements(load_fixture("measurements_page2.json")["data"])
    assert cursor is None  # hasNextPage false


def test_parse_measurements_malformed() -> None:
    assert parse_measurements({}) == ([], None)
    assert parse_measurements({"property": None}) == ([], None)
    data = {
        "property": {
            "measurements": {
                "edges": [
                    {"node": {"value": "1", "startAt": None, "endAt": "2026-01-01T00:00:00Z"}},
                    {"node": {"value": None, "startAt": "2026-01-01T00:00:00Z", "endAt": "x"}},
                    {
                        "node": {
                            "value": "x",
                            "startAt": "2026-01-01T00:00:00Z",
                            "endAt": "2026-01-01T01:00:00Z",
                        }
                    },
                    {
                        "node": {
                            "value": "2",
                            "startAt": "2026-01-01T00:00:00Z",
                            "endAt": "2026-01-01T01:00:00Z",
                        }
                    },
                    {"node": "x"},
                    None,
                ],
                "pageInfo": None,
            }
        }
    }
    items, cursor = parse_measurements(data)
    assert cursor is None
    assert len(items) == 1
    assert items[0].value == Decimal(2)
    assert items[0].unit is None


# ------------------------------------------------------------- meter readings


def _reading(value: str, read_at: str | None, obis: str = "1-0:1.8.0") -> MeterReading:
    reading = MeterReading.from_api(
        {"value": value, "readAt": read_at, "registerObisCode": obis}, Utility.ELECTRICITY
    )
    assert reading is not None
    return reading


def test_meter_reading_from_api() -> None:
    reading = MeterReading.from_api(
        {
            "value": "12345.6",
            "readAt": "2026-11-01T00:00:00+01:00",
            "registerObisCode": "1-0:1.8.0",
            "typeOfRead": "CUSTOMER",
            "origin": "",
            "registerType": "CONSUMPTION",
        },
        Utility.ELECTRICITY,
    )
    assert reading == MeterReading(
        value=Decimal("12345.6"),
        unit="kWh",
        read_at=datetime(2026, 11, 1, tzinfo=CET),
        obis_code="1-0:1.8.0",
        type_of_read="CUSTOMER",
        origin=None,
        register_type="CONSUMPTION",
    )
    assert reading.read_on == date(2026, 11, 1)


def test_meter_reading_gas_unit_and_naive_timestamp() -> None:
    reading = MeterReading.from_api(
        {"value": 10, "readAt": "2026-07-01T00:00:00", "registerObisCode": "7-0:3.0.0"},
        Utility.GAS,
    )
    assert reading is not None
    assert reading.unit == "m³"
    # naive timestamps are German local time (CEST in July)
    assert reading.read_at == datetime(2026, 6, 30, 22, tzinfo=UTC)
    assert reading.read_on == date(2026, 7, 1)


@pytest.mark.parametrize(
    "node",
    [
        {"value": None, "registerObisCode": "1.8.0"},
        {"value": "abc", "registerObisCode": "1.8.0"},
        {"value": "1", "registerObisCode": ""},
        {"value": "1"},
    ],
)
def test_meter_reading_invalid(node: dict[str, Any]) -> None:
    assert MeterReading.from_api(node, Utility.ELECTRICITY) is None


def test_meter_reading_without_date() -> None:
    reading = _reading("5", None)
    assert reading.read_at is None
    assert reading.read_on is None


def test_latest_readings_per_register_order_independent() -> None:
    old = _reading("100", "2026-01-01T00:00:00+01:00")
    new = _reading("200", "2026-06-01T00:00:00+02:00")
    undated = _reading("300", None)
    nt_old = _reading("50", "2026-01-01T00:00:00+01:00", "1-0:1.8.2")
    nt_new = _reading("60", "2026-02-01T00:00:00+01:00", "1-0:1.8.2")
    same_time_lower = _reading("150", "2026-06-01T00:00:00+02:00")
    for order in (
        [old, new, undated, nt_new, nt_old, same_time_lower],
        [same_time_lower, nt_old, undated, new, old, nt_new],
    ):
        assert latest_readings(order) == [new, nt_new]
    assert latest_readings([undated]) == [undated]
    assert latest_readings([]) == []


def test_parse_meter_readings() -> None:
    data = load_fixture("meter_readings_electricity.json")["data"]
    (reading,) = parse_meter_readings(data, Utility.ELECTRICITY)
    assert reading.value == Decimal("12345.6")
    gas = load_fixture("meter_readings_gas.json")["data"]
    (gas_reading,) = parse_meter_readings(gas, Utility.GAS)
    assert gas_reading.obis_code == "7-0:3.0.0"
    # wrong root / broken nodes are tolerated
    assert parse_meter_readings(data, Utility.GAS) == []
    broken = {"electricityMeterReadings": {"edges": [None, {"node": {"value": None}}]}}
    assert parse_meter_readings(broken, Utility.ELECTRICITY) == []


def test_meter_reading_lookup_and_id() -> None:
    meter = Meter.from_api({"id": "m1"})
    assert meter.has_id
    assert meter.readings == []
    assert meter.reading("1-0:1.8.0") is None
    meter.readings = [_reading("1", None)]
    assert meter.reading("1-0:1.8.0") is meter.readings[0]
    assert not Meter.from_api({}).has_id


def test_meter_reading_submission() -> None:
    assert MeterReadingSubmission.from_api(
        {"readingDate": "2026-11-28", "numberOfReadingsCreated": 2}
    ) == MeterReadingSubmission(date(2026, 11, 28), 2)
    assert MeterReadingSubmission.from_api(
        {"numberOfReadingsCreated": "2"}
    ) == MeterReadingSubmission(None, None)
