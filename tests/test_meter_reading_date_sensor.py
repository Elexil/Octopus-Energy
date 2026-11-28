"""Tests for the "Latest meter reading date" sensors and the action's device filter."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock

from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.sensor import ATTR_STATE_CLASS, SensorDeviceClass
from homeassistant.const import ATTR_DEVICE_CLASS, ATTR_UNIT_OF_MEASUREMENT, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.util.yaml import load_yaml_dict
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.octopus_energy_de.api import Account
from custom_components.octopus_energy_de.const import DOMAIN

from .conftest import ACCOUNT_NUMBER, ELEC_MALO, GAS_MALO, NOW, entity_id, setup_integration
from .test_meter_reading_sensor import ELEC_KEY, GAS_KEY, _elec, _node, readings_account

pytestmark = pytest.mark.usefixtures("berlin")

SERVICES_YAML = (
    Path(__file__).parent.parent / "custom_components" / "octopus_energy_de" / "services.yaml"
)


async def _setup(
    hass: HomeAssistant, entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(NOW)
    await setup_integration(hass, entry)


async def test_date_sensor_single_register(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    mock_client.async_get_account.side_effect = readings_account()
    await _setup(hass, mock_config_entry, freezer)

    date_id = entity_id(hass, f"{ELEC_KEY}_date", ELEC_MALO)
    assert date_id == f"sensor.octopus_electricity_{ELEC_MALO}_latest_meter_reading_date"
    entry = er.async_get(hass).async_get(date_id)
    assert entry.unique_id == f"{ACCOUNT_NUMBER}_{ELEC_MALO}_{ELEC_KEY}_date"
    assert entry.translation_key == "meter_reading_single_date"

    state = hass.states.get(date_id)
    assert datetime.fromisoformat(state.state) == datetime(2026, 10, 31, 23, 0, tzinfo=UTC)
    assert state.attributes[ATTR_DEVICE_CLASS] == SensorDeviceClass.TIMESTAMP
    assert ATTR_UNIT_OF_MEASUREMENT not in state.attributes
    assert ATTR_STATE_CLASS not in state.attributes
    assert state.attributes["origin"] == "CUSTOMER_PORTAL"
    assert state.attributes["type_of_read"] == "CUSTOMER"
    assert state.attributes["obis_code"] == "1-0:1.8.0"

    gas = hass.states.get(entity_id(hass, f"{GAS_KEY}_date", GAS_MALO))
    assert gas.attributes[ATTR_DEVICE_CLASS] == SensorDeviceClass.TIMESTAMP
    assert ATTR_UNIT_OF_MEASUREMENT not in gas.attributes


async def test_date_sensor_german_name_and_registers(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    hass.config.language = "de"
    mock_client.async_get_account.side_effect = readings_account(
        electricity=_elec(
            _node("800.5", "1-0:1.8.2", "2026-11-02T00:00:00+01:00"),
            _node("2000.25", "1-0:1.8.1"),
        )
    )
    await _setup(hass, mock_config_entry, freezer)
    prefix = f"Octopus Strom {ELEC_MALO}"
    nt = hass.states.get(entity_id(hass, "m1_1_0_1_8_2_reading_date", ELEC_MALO))
    assert nt.attributes["friendly_name"] == f"{prefix} Datum letzter Zählerstand 1.8.2 (NT)"
    assert datetime.fromisoformat(nt.state) == datetime(2026, 11, 1, 23, 0, tzinfo=UTC)
    gas = hass.states.get(entity_id(hass, f"{GAS_KEY}_date", GAS_MALO))
    assert gas.attributes["friendly_name"] == f"Octopus Gas {GAS_MALO} Datum letzter Zählerstand"


async def test_date_sensor_unavailable_without_reading(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    mock_client.async_get_account.side_effect = readings_account()
    await _setup(hass, mock_config_entry, freezer)
    date_id = entity_id(hass, f"{ELEC_KEY}_date", ELEC_MALO)

    def drop(account: Account) -> None:
        account.market_locations[0].meters[0].readings = []

    mock_client.async_get_account.side_effect = readings_account(modify=drop)
    await mock_config_entry.runtime_data.account.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(date_id).state == STATE_UNAVAILABLE
    entity = hass.data["entity_components"]["sensor"].get_entity(date_id)
    assert entity.native_value is None
    assert entity.extra_state_attributes is None


async def test_action_device_filter_matches_supply_point_devices(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """The action's device picker offers exactly the MaLo devices, not the account."""
    await _setup(hass, mock_config_entry, freezer)
    filters = load_yaml_dict(str(SERVICES_YAML))["submit_meter_reading"]["fields"]["device_id"][
        "selector"
    ]["device"]["filter"]
    assert all(f["integration"] == DOMAIN for f in filters)
    allowed = {f["model"] for f in filters}

    devices = dr.async_entries_for_config_entry(dr.async_get(hass), mock_config_entry.entry_id)
    offered = {d.model for d in devices if d.model in allowed}
    supply_points = {d.model for d in devices if (DOMAIN, ACCOUNT_NUMBER) not in d.identifiers}
    assert offered == supply_points == allowed
    account = next(d for d in devices if (DOMAIN, ACCOUNT_NUMBER) in d.identifiers)
    assert account.model not in allowed
