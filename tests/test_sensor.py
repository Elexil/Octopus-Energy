"""Tests for the sensor platform."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import copy
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock

from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.const import (
    ATTR_DEVICE_CLASS,
    ATTR_UNIT_OF_MEASUREMENT,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    EntityCategory,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.octopus_energy_de.api import Account, Measurement
from custom_components.octopus_energy_de.const import DOMAIN

from .conftest import (
    ACCOUNT_NUMBER,
    ELEC_MALO,
    GAS_MALO,
    NOW,
    build_measurements,
    entity_id,
    load_fixture,
    setup_integration,
)

pytestmark = pytest.mark.usefixtures("berlin")


def make_account(
    fixture: str = "account.json",
    modify: Callable[[dict[str, Any]], None] | None = None,
    *,
    schedules: bool = True,
    bills: bool = True,
    forecast: bool = False,
) -> Callable[..., Account]:
    """Return a side effect for ``async_get_account`` building a fresh account."""
    raw = load_fixture(fixture)["data"]["account"]
    if modify:
        modify(raw)

    def _build(number: str, today: Any = None) -> Account:
        account = Account.from_api(number, copy.deepcopy(raw), today)
        if forecast:
            account.apply_forecast(load_fixture("forecast.json")["data"]["account"])
        if schedules:
            account.apply_payment_schedules(
                load_fixture("payment_schedules.json")["data"]["account"]
            )
        if bills:
            account.apply_bills(load_fixture("bills.json")["data"]["account"])
        return account

    return _build


async def _setup(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    at: str = NOW,
) -> None:
    freezer.move_to(at)
    await setup_integration(hass, entry)


async def _refresh_account(
    hass: HomeAssistant, entry: MockConfigEntry, freezer: FrozenDateTimeFactory, at: str
) -> None:
    freezer.move_to(at)
    await entry.runtime_data.account.async_refresh()
    await hass.async_block_till_done()


# ------------------------------------------------------------------- account


async def test_account_sensors(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await _setup(hass, mock_config_entry, freezer)

    balance = hass.states.get(entity_id(hass, "balance"))
    assert balance.entity_id == "sensor.octopus_account_a_1234abcd_account_balance"
    assert float(balance.state) == 98.45
    assert balance.attributes[ATTR_UNIT_OF_MEASUREMENT] == "€"
    assert balance.attributes[ATTR_DEVICE_CLASS] == SensorDeviceClass.MONETARY
    assert balance.attributes["ledgers"] == {"ELECTRICITY_LEDGER": 123.45, "GAS_LEDGER": -25.0}

    payment = hass.states.get(entity_id(hass, "payment_amount"))
    assert float(payment.state) == 95.0
    assert payment.attributes[ATTR_UNIT_OF_MEASUREMENT] == "€"
    assert payment.attributes[ATTR_DEVICE_CLASS] == SensorDeviceClass.MONETARY
    for key, value in {
        "payment_day": 15,
        "frequency": "Monthly",
        "frequency_multiplier": 1,
        "valid_from": "2026-01-01",
        "valid_to": None,
        "is_variable": False,
        "is_payment_holiday": False,
    }.items():
        assert payment.attributes[key] == value

    bill = hass.states.get(entity_id(hass, "latest_bill_amount"))
    assert float(bill.state) == 1100.0
    for key, value in {
        "bill_type": "STATEMENT",
        "document_type": "StatementType",
        "issued_date": "2026-01-10",
        "from_date": "2025-01-01",
        "to_date": "2025-12-31",
        "payment_due_date": "2026-01-24",
        "closing_balance": -15.0,
    }.items():
        assert bill.attributes[key] == value

    bill_date = hass.states.get(entity_id(hass, "latest_bill_date"))
    assert bill_date.state == "2026-01-10"
    assert bill_date.attributes[ATTR_DEVICE_CLASS] == SensorDeviceClass.DATE


async def test_payment_schedule_follows_date(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await _setup(hass, mock_config_entry, freezer, "2025-06-01T10:00:00+00:00")
    payment = hass.states.get(entity_id(hass, "payment_amount"))
    assert float(payment.state) == 80.0
    assert payment.attributes["valid_to"] == "2026-01-01"


async def test_account_sensors_without_optional_data(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    def no_balance(raw: dict[str, Any]) -> None:
        raw["ledgers"] = [{"number": "L-9", "ledgerType": None, "balance": None}]

    mock_client.async_get_account.side_effect = make_account(
        modify=no_balance, schedules=False, bills=False
    )
    await _setup(hass, mock_config_entry, freezer)

    balance = hass.states.get(entity_id(hass, "balance"))
    assert balance.state == STATE_UNKNOWN
    assert balance.attributes["ledgers"] == {}
    for key, attr in (
        ("payment_amount", "payment_day"),
        ("latest_bill_amount", "bill_type"),
        ("latest_bill_date", "issued_date"),
    ):
        state = hass.states.get(entity_id(hass, key))
        assert state.state == STATE_UNKNOWN
        assert attr not in state.attributes


async def test_ledger_name_fallback(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    def ledgers(raw: dict[str, Any]) -> None:
        raw["ledgers"] = [{"number": "L-9", "ledgerType": None, "balance": 100}]

    mock_client.async_get_account.side_effect = make_account(modify=ledgers)
    await _setup(hass, mock_config_entry, freezer)
    balance = hass.states.get(entity_id(hass, "balance"))
    assert float(balance.state) == 1.0
    assert balance.attributes["ledgers"] == {"L-9": 1.0}


# -------------------------------------------------------------------- tariff


async def test_electricity_tariff_sensors(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await _setup(hass, mock_config_entry, freezer)

    rate = hass.states.get(entity_id(hass, "unit_rate", ELEC_MALO))
    assert rate.entity_id == "sensor.octopus_electricity_51234567890_unit_rate"
    assert float(rate.state) == 0.285
    assert rate.attributes[ATTR_UNIT_OF_MEASUREMENT] == "€/kWh"
    assert rate.attributes["net_rate"] == 0.2395
    assert rate.attributes["timeslot"] is None
    assert "timeslots" not in rate.attributes
    assert "forecast" not in rate.attributes

    standing = hass.states.get(entity_id(hass, "standing_charge", ELEC_MALO))
    assert float(standing.state) == 12.0
    assert standing.attributes[ATTR_UNIT_OF_MEASUREMENT] == "€/Monat"
    assert standing.attributes["net"] == 10.08
    assert standing.attributes["price_type"] == "gross"

    tariff = hass.states.get(entity_id(hass, "tariff", ELEC_MALO))
    assert tariff.state == "Octopus Dynamic"
    assert tariff.attributes["product_code"] == "OE-DYN-25"
    assert tariff.attributes["valid_from"] == "2025-01-01T00:00:00+01:00"
    assert tariff.attributes["valid_to"] is None
    assert tariff.attributes["is_time_of_use"] is False

    reference = hass.states.get(entity_id(hass, "reference_consumption", ELEC_MALO))
    assert float(reference.state) == 2500
    assert reference.attributes[ATTR_UNIT_OF_MEASUREMENT] == "kWh"
    assert reference.attributes[ATTR_DEVICE_CLASS] == SensorDeviceClass.ENERGY
    registry = er.async_get(hass)
    assert registry.async_get(reference.entity_id).entity_category is EntityCategory.DIAGNOSTIC


async def test_gas_tariff_sensors(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await _setup(hass, mock_config_entry, freezer)
    rate = hass.states.get(entity_id(hass, "unit_rate", GAS_MALO))
    assert rate.entity_id == "sensor.octopus_gas_59876543210_unit_rate"
    assert float(rate.state) == 0.098
    assert rate.attributes["net_rate"] == 0.0824
    assert float(hass.states.get(entity_id(hass, "standing_charge", GAS_MALO)).state) == 13.09
    assert hass.states.get(entity_id(hass, "tariff", GAS_MALO)).state == "Octopus Gas"
    assert float(hass.states.get(entity_id(hass, "reference_consumption", GAS_MALO)).state) == 12000
    # conventional gas meter -> no interval consumption sensors
    registry = er.async_get(hass)
    for key in ("consumption_today", "consumption_yesterday", "last_reading"):
        assert (
            registry.async_get_entity_id("sensor", DOMAIN, f"{ACCOUNT_NUMBER}_{GAS_MALO}_{key}")
            is None
        )


async def test_meter_number_sensor_disabled_by_default(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await _setup(hass, mock_config_entry, freezer)
    registry = er.async_get(hass)
    meter_id = entity_id(hass, "meter_number", ELEC_MALO)
    entry = registry.async_get(meter_id)
    assert entry.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    assert entry.entity_category is EntityCategory.DIAGNOSTIC
    assert hass.states.get(meter_id) is None

    registry.async_update_entity(meter_id, disabled_by=None)
    registry.async_update_entity(entity_id(hass, "meter_number", GAS_MALO), disabled_by=None)
    await hass.config_entries.async_reload(mock_config_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    meter = hass.states.get(meter_id)
    assert meter.state == "1EMH0012345678"
    assert meter.attributes["melo"] == "DE0001234567890000000000000000001"
    assert meter.attributes["smart_meter"] is True
    gas_meter = hass.states.get(entity_id(hass, "meter_number", GAS_MALO))
    assert gas_meter.state == "GAS-778899"
    assert gas_meter.attributes["smart_meter"] is False


async def test_standing_charge_falls_back_to_net(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    def no_gross(raw: dict[str, Any]) -> None:
        agreement = raw["allProperties"][0]["electricityMalos"][0]["agreements"][0]
        agreement["standingChargeGrossRateInformation"] = None

    mock_client.async_get_account.side_effect = make_account(modify=no_gross)
    await _setup(hass, mock_config_entry, freezer)
    standing = hass.states.get(entity_id(hass, "standing_charge", ELEC_MALO))
    assert float(standing.state) == 10.08
    assert standing.attributes["price_type"] == "net"


async def test_standing_charge_price_type_unknown(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    def no_price(raw: dict[str, Any]) -> None:
        agreement = raw["allProperties"][0]["electricityMalos"][0]["agreements"][0]
        agreement["standingChargeGrossRateInformation"] = None
        agreement["netMonthlyStandingCharge"] = None

    mock_client.async_get_account.side_effect = make_account(modify=no_price)
    await _setup(hass, mock_config_entry, freezer)
    standing = hass.states.get(entity_id(hass, "standing_charge", ELEC_MALO))
    assert standing.state == "unknown"
    assert standing.attributes["net"] is None
    assert standing.attributes["price_type"] is None


async def test_tariff_sensors_without_agreement(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    def future_only(raw: dict[str, Any]) -> None:
        agreement = raw["allProperties"][0]["electricityMalos"][0]["agreements"][0]
        agreement["validFrom"] = "2030-01-01T00:00:00+01:00"
        raw["allProperties"][0]["electricityMalos"][0]["meters"] = []

    mock_client.async_get_account.side_effect = make_account(modify=future_only)
    await _setup(hass, mock_config_entry, freezer)
    for key in ("unit_rate", "standing_charge", "tariff"):
        state = hass.states.get(entity_id(hass, key, ELEC_MALO))
        assert state.state == STATE_UNKNOWN
        assert "net_rate" not in state.attributes
        assert "net" not in state.attributes
        assert "product_code" not in state.attributes
    # without meters there is no meter number / MeLo
    registry = er.async_get(hass)
    meter_id = entity_id(hass, "meter_number", ELEC_MALO)
    registry.async_update_entity(meter_id, disabled_by=None)
    await hass.config_entries.async_reload(mock_config_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    meter = hass.states.get(meter_id)
    assert meter.state == STATE_UNKNOWN
    assert meter.attributes["melo"] is None
    assert meter.attributes["smart_meter"] is False


async def test_time_of_use_tariff(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    mock_client.async_get_account.side_effect = make_account("account_tou.json")
    await _setup(hass, mock_config_entry, freezer)  # 10:30 local

    rate_id = entity_id(hass, "unit_rate", ELEC_MALO)
    rate = hass.states.get(rate_id)
    assert float(rate.state) == 0.30
    assert rate.attributes["timeslot"] == "HOCHTARIF"
    assert rate.attributes["net_rate"] is None
    assert rate.attributes["timeslots"] == [
        {"name": "HOCHTARIF", "rate": 0.3, "windows": ["06:00-22:00"]},
        {"name": "NIEDERTARIF", "rate": 0.2, "windows": ["22:00-06:00"]},
    ]
    tariff = hass.states.get(entity_id(hass, "tariff", ELEC_MALO))
    assert tariff.state == "Octopus Heat"
    assert tariff.attributes["is_time_of_use"] is True
    assert hass.states.get(entity_id(hass, "reference_consumption", ELEC_MALO)).state == (
        STATE_UNKNOWN
    )

    # 23:30 local -> night slot (window crosses midnight)
    await _refresh_account(hass, mock_config_entry, freezer, "2026-11-28T22:30:00+00:00")
    rate = hass.states.get(rate_id)
    assert float(rate.state) == 0.20
    assert rate.attributes["timeslot"] == "NIEDERTARIF"

    # 05:59 local next day -> still night slot
    await _refresh_account(hass, mock_config_entry, freezer, "2026-11-29T04:59:00+00:00")
    assert float(hass.states.get(rate_id).state) == 0.20
    # 06:00 local -> day slot
    await _refresh_account(hass, mock_config_entry, freezer, "2026-11-29T05:00:00+00:00")
    assert float(hass.states.get(rate_id).state) == 0.30


async def test_time_of_use_tariff_independent_of_ha_timezone(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await hass.config.async_set_time_zone("UTC")
    mock_client.async_get_account.side_effect = make_account("account_tou.json")
    # 05:30 UTC == 06:30 in Germany -> HOCHTARIF applies
    await _setup(hass, mock_config_entry, freezer, "2026-11-28T05:30:00+00:00")
    rate = hass.states.get(entity_id(hass, "unit_rate", ELEC_MALO))
    assert rate.attributes["timeslot"] == "HOCHTARIF"
    assert float(rate.state) == 0.30


async def test_dynamic_tariff_forecast(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    mock_client.async_get_account.side_effect = make_account(forecast=True)
    await _setup(hass, mock_config_entry, freezer)  # 10:30 local

    rate_id = entity_id(hass, "unit_rate", ELEC_MALO)
    rate = hass.states.get(rate_id)
    assert float(rate.state) == 0.20  # slot 10:00-11:00
    forecast = rate.attributes["forecast"]
    assert len(forecast) == 38  # past slots are dropped
    assert forecast[0] == {
        "start": "2026-11-28T10:00:00+01:00",
        "end": "2026-11-28T11:00:00+01:00",
        "rate": 0.2,
    }
    assert forecast[-1]["end"] == "2026-11-30T00:00:00+01:00"
    assert forecast[-1]["rate"] == 0.27

    await _refresh_account(hass, mock_config_entry, freezer, "2026-11-28T18:15:00+00:00")
    rate = hass.states.get(rate_id)
    assert float(rate.state) == 0.29  # slot 19:00-20:00 local
    assert len(rate.attributes["forecast"]) == 29

    # beyond the forecast -> flat unit rate, empty forecast list
    await _refresh_account(hass, mock_config_entry, freezer, "2026-12-01T10:00:00+00:00")
    rate = hass.states.get(rate_id)
    assert float(rate.state) == 0.285
    assert rate.attributes["forecast"] == []


async def test_removed_market_location_becomes_unavailable(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await _setup(hass, mock_config_entry, freezer)
    gas_rate = entity_id(hass, "unit_rate", GAS_MALO)
    assert hass.states.get(gas_rate).state != STATE_UNAVAILABLE

    def no_gas(raw: dict[str, Any]) -> None:
        raw["allProperties"][0]["gasMalos"] = []

    mock_client.async_get_account.side_effect = make_account(modify=no_gas)
    await _refresh_account(hass, mock_config_entry, freezer, NOW)
    assert hass.states.get(gas_rate).state == STATE_UNAVAILABLE
    assert hass.states.get(entity_id(hass, "unit_rate", ELEC_MALO)).state != STATE_UNAVAILABLE


async def test_devices(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await _setup(hass, mock_config_entry, freezer)
    registry = dr.async_get(hass)
    account = registry.async_get_device_by_identifier(
        (DOMAIN, ACCOUNT_NUMBER), mock_config_entry.entry_id
    )
    assert account.name == "Octopus account A-1234ABCD"
    assert account.model == "Customer account"
    assert account.entry_type is dr.DeviceEntryType.SERVICE
    elec = registry.async_get_device_by_identifier(
        (DOMAIN, f"{ACCOUNT_NUMBER}_{ELEC_MALO}"), mock_config_entry.entry_id
    )
    assert elec.name == f"Octopus electricity {ELEC_MALO}"
    assert elec.model == "Electricity supply point (MaLo)"
    assert elec.serial_number == "1EMH0012345678"
    gas = registry.async_get_device_by_identifier(
        (DOMAIN, f"{ACCOUNT_NUMBER}_{GAS_MALO}"), mock_config_entry.entry_id
    )
    assert gas.name == f"Octopus gas {GAS_MALO}"
    assert gas.model == "Gas supply point (MaLo)"
    assert gas.serial_number == "GAS-778899"


async def test_device_names_translated_german(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    hass.config.language = "de"
    await _setup(hass, mock_config_entry, freezer)
    registry = dr.async_get(hass)
    names = {
        ident: device.name
        for ident in (
            ACCOUNT_NUMBER,
            f"{ACCOUNT_NUMBER}_{ELEC_MALO}",
            f"{ACCOUNT_NUMBER}_{GAS_MALO}",
        )
        if (
            device := registry.async_get_device_by_identifier(
                (DOMAIN, ident), mock_config_entry.entry_id
            )
        )
    }
    assert names == {
        ACCOUNT_NUMBER: "Octopus Konto A-1234ABCD",
        f"{ACCOUNT_NUMBER}_{ELEC_MALO}": f"Octopus Strom {ELEC_MALO}",
        f"{ACCOUNT_NUMBER}_{GAS_MALO}": f"Octopus Gas {GAS_MALO}",
    }
    # unique ids are independent of the device name / language
    balance = hass.states.get(entity_id(hass, "balance"))
    assert balance.entity_id == "sensor.octopus_konto_a_1234abcd_kontostand"


# --------------------------------------------------------------- consumption


async def test_electricity_consumption_sensors(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await _setup(hass, mock_config_entry, freezer)

    today = hass.states.get(entity_id(hass, "consumption_today", ELEC_MALO))
    assert today.state == STATE_UNKNOWN  # measurements only cover yesterday (local time)
    assert today.attributes[ATTR_UNIT_OF_MEASUREMENT] == "kWh"
    assert today.attributes[ATTR_DEVICE_CLASS] == SensorDeviceClass.ENERGY

    yesterday = hass.states.get(entity_id(hass, "consumption_yesterday", ELEC_MALO))
    assert float(yesterday.state) == 1.0
    assert yesterday.attributes[ATTR_UNIT_OF_MEASUREMENT] == "kWh"
    assert yesterday.attributes[ATTR_DEVICE_CLASS] == SensorDeviceClass.ENERGY

    last_id = entity_id(hass, "last_reading", ELEC_MALO)
    last = hass.states.get(last_id)
    assert datetime.fromisoformat(last.state) == datetime(2026, 11, 27, 1, tzinfo=UTC)
    assert last.attributes[ATTR_DEVICE_CLASS] == SensorDeviceClass.TIMESTAMP
    assert ATTR_UNIT_OF_MEASUREMENT not in last.attributes
    assert er.async_get(hass).async_get(last_id).entity_category is EntityCategory.DIAGNOSTIC


async def test_consumption_today(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    # the fixture's hours (00:00-02:00 local on the 27th) are "today" on the 27th
    await _setup(hass, mock_config_entry, freezer, "2026-11-27T05:00:00+00:00")
    today = hass.states.get(entity_id(hass, "consumption_today", ELEC_MALO))
    assert float(today.state) == 1.0
    assert (
        hass.states.get(entity_id(hass, "consumption_yesterday", ELEC_MALO)).state == STATE_UNKNOWN
    )


async def test_consumption_unavailable_until_data(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    freezer.move_to(NOW)
    # Hold the background consumption refresh until the test releases it, so the
    # "unavailable" state can be asserted deterministically (no race with the task).
    release = asyncio.Event()
    measurements = mock_client.async_get_measurements.return_value

    async def _blocked(*_a: Any, **_k: Any) -> list[Measurement]:
        await release.wait()
        return measurements

    mock_client.async_get_measurements.side_effect = _blocked
    mock_config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    state = hass.states.get(entity_id(hass, "consumption_today", ELEC_MALO))
    assert state.state == STATE_UNAVAILABLE
    release.set()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert (
        hass.states.get(entity_id(hass, "consumption_yesterday", ELEC_MALO)).state
        != STATE_UNAVAILABLE
    )


def _gas_smart(raw: dict[str, Any]) -> None:
    raw["allProperties"][0]["gasMalos"][0]["meters"][0]["shouldReceiveSmartMeterData"] = True


def _measurements_by_malo(unit: str) -> Callable[..., list[Measurement]]:
    def _get(_prop: str, malo: str, *_a: Any, **_k: Any) -> list[Measurement]:
        items = build_measurements()
        if malo == GAS_MALO:
            for item in items:
                item.unit = unit
                item.value = Decimal("0.25")
        return items

    return _get


@pytest.mark.parametrize("unit", ["m³", "m3", "CUBIC_METRES"])
async def test_gas_consumption_in_cubic_meters(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    unit: str,
) -> None:
    mock_client.async_get_account.side_effect = make_account(modify=_gas_smart)
    mock_client.async_get_measurements.side_effect = _measurements_by_malo(unit)
    await _setup(hass, mock_config_entry, freezer)

    yesterday = hass.states.get(entity_id(hass, "consumption_yesterday", GAS_MALO))
    assert float(yesterday.state) == 2.0
    assert yesterday.attributes[ATTR_UNIT_OF_MEASUREMENT] == "m³"
    assert yesterday.attributes[ATTR_DEVICE_CLASS] == SensorDeviceClass.GAS
    # electricity stays in kWh
    elec = hass.states.get(entity_id(hass, "consumption_yesterday", ELEC_MALO))
    assert elec.attributes[ATTR_UNIT_OF_MEASUREMENT] == "kWh"
    assert elec.attributes[ATTR_DEVICE_CLASS] == SensorDeviceClass.ENERGY


async def test_gas_consumption_in_kwh(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    mock_client.async_get_account.side_effect = make_account(modify=_gas_smart)
    mock_client.async_get_measurements.side_effect = _measurements_by_malo("kWh")
    await _setup(hass, mock_config_entry, freezer)
    yesterday = hass.states.get(entity_id(hass, "consumption_yesterday", GAS_MALO))
    assert yesterday.attributes[ATTR_UNIT_OF_MEASUREMENT] == "kWh"
    assert yesterday.attributes[ATTR_DEVICE_CLASS] == SensorDeviceClass.ENERGY
