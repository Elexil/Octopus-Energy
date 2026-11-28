"""Tests for the "Latest meter reading" sensors."""

from __future__ import annotations

from collections.abc import Callable
import copy
from typing import Any
from unittest.mock import AsyncMock

from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.sensor import (
    ATTR_STATE_CLASS,
    SensorDeviceClass,
    SensorStateClass,
)
from homeassistant.const import ATTR_DEVICE_CLASS, ATTR_UNIT_OF_MEASUREMENT, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.octopus_energy_de.api import Account, Utility
from custom_components.octopus_energy_de.api.models import parse_meter_readings
from custom_components.octopus_energy_de.const import DOMAIN
from custom_components.octopus_energy_de.sensor import register_label, sanitize_obis

from .conftest import (
    ACCOUNT_NUMBER,
    ELEC_MALO,
    GAS_MALO,
    NOW,
    build_account,
    entity_id,
    load_fixture,
    setup_integration,
)

pytestmark = pytest.mark.usefixtures("berlin")

ELEC_KEY = "m1_1_0_1_8_0_reading"
GAS_KEY = "m2_7_0_3_0_0_reading"


def _node(value: str, obis: str, read_at: str = "2026-11-01T00:00:00+01:00") -> dict[str, Any]:
    return {
        "node": {
            "value": value,
            "readAt": read_at,
            "registerObisCode": obis,
            "typeOfRead": "CUSTOMER",
            "origin": "CUSTOMER_PORTAL",
            "registerType": "CONSUMPTION",
        }
    }


def readings_account(
    electricity: dict[str, Any] | None = None,
    gas: dict[str, Any] | None = None,
    modify: Callable[[Account], None] | None = None,
) -> Callable[..., Account]:
    """Side effect for ``async_get_account`` adding meter readings."""
    elec = electricity or load_fixture("meter_readings_electricity.json")["data"]
    gas_data = gas or load_fixture("meter_readings_gas.json")["data"]

    def _build(*_a: Any, **_k: Any) -> Account:
        account = build_account()
        for malo in account.market_locations:
            data = elec if malo.utility is Utility.ELECTRICITY else gas_data
            for meter in malo.meters:
                meter.readings = parse_meter_readings(copy.deepcopy(data), malo.utility)
        if modify:
            modify(account)
        return account

    return _build


def _elec(*nodes: dict[str, Any]) -> dict[str, Any]:
    return {"electricityMeterReadings": {"edges": list(nodes)}}


async def _setup(
    hass: HomeAssistant, entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(NOW)
    await setup_integration(hass, entry)


async def test_single_register_sensors(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    mock_client.async_get_account.side_effect = readings_account()
    await _setup(hass, mock_config_entry, freezer)

    registry = er.async_get(hass)
    elec_id = entity_id(hass, ELEC_KEY, ELEC_MALO)
    assert elec_id == f"sensor.octopus_electricity_{ELEC_MALO}_latest_meter_reading"
    entry = registry.async_get(elec_id)
    assert entry.unique_id == f"{ACCOUNT_NUMBER}_{ELEC_MALO}_m1_1_0_1_8_0_reading"
    assert entry.translation_key == "meter_reading_single"
    assert entry.options["sensor"] == {"suggested_display_precision": 1}

    state = hass.states.get(elec_id)
    assert float(state.state) == 12345.6
    assert state.attributes[ATTR_UNIT_OF_MEASUREMENT] == "kWh"
    assert state.attributes[ATTR_DEVICE_CLASS] == SensorDeviceClass.ENERGY
    assert state.attributes[ATTR_STATE_CLASS] == SensorStateClass.TOTAL_INCREASING
    assert state.attributes["read_at"] == "2026-11-01T00:00:00+01:00"
    assert state.attributes["type_of_read"] == "CUSTOMER"
    assert state.attributes["origin"] == "CUSTOMER_PORTAL"
    assert state.attributes["obis_code"] == "1-0:1.8.0"
    assert state.attributes["register_type"] == "CONSUMPTION"
    assert state.attributes["meter_number"] == "1EMH0012345678"

    gas = hass.states.get(entity_id(hass, GAS_KEY, GAS_MALO))
    assert gas.entity_id == f"sensor.octopus_gas_{GAS_MALO}_latest_meter_reading"
    assert float(gas.state) == 4321.123
    assert gas.attributes[ATTR_UNIT_OF_MEASUREMENT] == "m³"
    assert gas.attributes[ATTR_DEVICE_CLASS] == SensorDeviceClass.GAS
    assert gas.attributes["register_type"] is None


async def test_single_register_name_german(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    hass.config.language = "de"
    mock_client.async_get_account.side_effect = readings_account()
    await _setup(hass, mock_config_entry, freezer)
    state = hass.states.get(entity_id(hass, ELEC_KEY, ELEC_MALO))
    assert state.attributes["friendly_name"] == f"Octopus Strom {ELEC_MALO} Letzter Zählerstand"


async def test_time_of_use_registers(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    hass.config.language = "de"
    mock_client.async_get_account.side_effect = readings_account(
        electricity=_elec(_node("800.5", "1-0:1.8.2"), _node("2000.25", "1-0:1.8.1"))
    )
    await _setup(hass, mock_config_entry, freezer)

    ht = hass.states.get(entity_id(hass, "m1_1_0_1_8_1_reading", ELEC_MALO))
    nt = hass.states.get(entity_id(hass, "m1_1_0_1_8_2_reading", ELEC_MALO))
    assert float(ht.state) == 2000.25
    assert float(nt.state) == 800.5
    prefix = f"Octopus Strom {ELEC_MALO}"
    assert ht.attributes["friendly_name"] == f"{prefix} Letzter Zählerstand 1.8.1 (HT)"
    assert nt.attributes["friendly_name"] == f"{prefix} Letzter Zählerstand 1.8.2 (NT)"
    assert er.async_get(hass).async_get(ht.entity_id).translation_key == "meter_reading"


async def test_several_meters_name_includes_meter(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    def second_meter(account: Account) -> None:
        malo = account.market_locations[0]
        meter = copy.deepcopy(malo.meters[0])
        meter.id = "m9"
        meter.number = "1EMH0099999999"
        malo.meters.append(meter)

    mock_client.async_get_account.side_effect = readings_account(modify=second_meter)
    await _setup(hass, mock_config_entry, freezer)

    first = hass.states.get(entity_id(hass, ELEC_KEY, ELEC_MALO))
    second = hass.states.get(entity_id(hass, "m9_1_0_1_8_0_reading", ELEC_MALO))
    assert first.attributes["friendly_name"].endswith("Latest meter reading 1.8.0 1EMH0012345678")
    assert second.attributes["friendly_name"].endswith("Latest meter reading 1.8.0 1EMH0099999999")


async def test_no_readings_no_entities(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await _setup(hass, mock_config_entry, freezer)
    registry = er.async_get(hass)
    assert not [
        e
        for e in er.async_entries_for_config_entry(registry, mock_config_entry.entry_id)
        if e.unique_id.endswith("_reading") and "m1_" in e.unique_id
    ]
    assert (
        registry.async_get_entity_id("sensor", DOMAIN, f"{ACCOUNT_NUMBER}_{ELEC_MALO}_{ELEC_KEY}")
        is None
    )


async def test_unavailable_when_reading_or_malo_disappears(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    mock_client.async_get_account.side_effect = readings_account()
    await _setup(hass, mock_config_entry, freezer)
    elec_id = entity_id(hass, ELEC_KEY, ELEC_MALO)
    gas_id = entity_id(hass, GAS_KEY, GAS_MALO)

    def drop(account: Account) -> None:
        account.market_locations[0].meters[0].readings = []
        account.properties[0].market_locations.pop(1)  # gas MaLo removed

    mock_client.async_get_account.side_effect = readings_account(modify=drop)
    await mock_config_entry.runtime_data.account.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(elec_id).state == STATE_UNAVAILABLE
    assert hass.states.get(elec_id).attributes.get("read_at") is None
    assert hass.states.get(gas_id).state == STATE_UNAVAILABLE

    def drop_meter(account: Account) -> None:
        account.market_locations[0].meters.clear()

    mock_client.async_get_account.side_effect = readings_account(modify=drop_meter)
    await mock_config_entry.runtime_data.account.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(elec_id).state == STATE_UNAVAILABLE

    mock_client.async_get_account.side_effect = readings_account()
    await mock_config_entry.runtime_data.account.async_refresh()
    await hass.async_block_till_done()
    assert float(hass.states.get(elec_id).state) == 12345.6


async def test_unavailable_when_account_disappears(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    mock_client.async_get_account.side_effect = readings_account()
    await _setup(hass, mock_config_entry, freezer)
    elec_id = entity_id(hass, ELEC_KEY, ELEC_MALO)
    coordinator = mock_config_entry.runtime_data.account
    coordinator.async_set_updated_data({})
    await hass.async_block_till_done()
    assert hass.states.get(elec_id).state == STATE_UNAVAILABLE
    entity = hass.data["entity_components"]["sensor"].get_entity(elec_id)
    assert entity.native_value is None
    assert entity.extra_state_attributes is None


@pytest.mark.parametrize(
    ("obis", "label", "sanitized"),
    [
        ("1-0:1.8.0", "1.8.0", "1_0_1_8_0"),
        ("1-0:1.8.1", "1.8.1 (HT)", "1_0_1_8_1"),
        ("1-0:1.8.2*255", "1.8.2 (NT)", "1_0_1_8_2_255"),
        ("1-0:2.8.0", "2.8.0", "1_0_2_8_0"),
        ("7-0:3.0.0", "3.0.0", "7_0_3_0_0"),
        ("HT", "HT", "HT"),
        ("1-0:", "1-0:", "1_0_"),
    ],
)
def test_register_label(obis: str, label: str, sanitized: str) -> None:
    assert register_label(obis) == label
    assert sanitize_obis(obis) == sanitized
