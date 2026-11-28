"""Tests for the external (long-term) statistics import."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from functools import partial
from typing import Any
from unittest.mock import AsyncMock

from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.recorder.statistics import get_metadata, list_statistic_ids
from homeassistant.core import HomeAssistant
from homeassistant.helpers.recorder import get_instance
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
    statistics_during_period,
)

from custom_components.octopus_energy_de.api import MarketLocation, Measurement, Utility
from custom_components.octopus_energy_de.statistics import (
    async_import_consumption_statistics,
    normalize_unit,
    statistic_id,
)

from .conftest import ELEC_MALO, GAS_MALO, NOW, build_measurements, setup_integration
from .test_sensor import _gas_smart, _measurements_by_malo, make_account

pytestmark = pytest.mark.usefixtures("berlin")

ELEC_CONSUMPTION = f"octopus_energy_de:electricity_{ELEC_MALO}_consumption"
ELEC_COST = f"octopus_energy_de:electricity_{ELEC_MALO}_cost"
GAS_CONSUMPTION = f"octopus_energy_de:gas_{GAS_MALO}_consumption"
GAS_COST = f"octopus_energy_de:gas_{GAS_MALO}_cost"
SINCE = datetime(2026, 11, 20, tzinfo=UTC)


def _hours(start: str, *values: str, unit: str = "kWh") -> list[Measurement]:
    """Build hourly measurements starting at ``start`` (UTC ISO)."""
    first = datetime.fromisoformat(start)
    return [
        Measurement(
            first + timedelta(hours=i), first + timedelta(hours=i + 1), Decimal(value), unit
        )
        for i, value in enumerate(values)
    ]


async def _stats(hass: HomeAssistant, *ids: str) -> dict[str, list[tuple[datetime, float, float]]]:
    await async_wait_recording_done(hass)
    rows: dict[str, list[dict[str, Any]]] = await get_instance(hass).async_add_executor_job(
        statistics_during_period, hass, SINCE, None, set(ids), "hour", None, {"state", "sum"}
    )
    return {
        stat_id: [
            (datetime.fromtimestamp(row["start"], UTC), row["state"], row["sum"])
            for row in rows.get(stat_id, [])
        ]
        for stat_id in ids
    }


async def _refresh(
    hass: HomeAssistant, entry: MockConfigEntry, freezer: FrozenDateTimeFactory, at: str
) -> None:
    await async_wait_recording_done(hass)
    freezer.move_to(at)
    await entry.runtime_data.consumption.async_refresh()
    await hass.async_block_till_done()
    await async_wait_recording_done(hass)


def _approx(rows: list[tuple[datetime, float, float]]) -> list[tuple[datetime, Any, Any]]:
    return [(start, pytest.approx(state), pytest.approx(total)) for start, state, total in rows]


async def test_consumption_and_cost_imported(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    freezer.move_to(NOW)
    await setup_integration(hass, mock_config_entry)

    stats = await _stats(hass, ELEC_CONSUMPTION, ELEC_COST)
    h1 = datetime(2026, 11, 26, 23, tzinfo=UTC)
    h2 = datetime(2026, 11, 27, 0, tzinfo=UTC)
    assert stats[ELEC_CONSUMPTION] == _approx([(h1, 0.5, 0.5), (h2, 0.5, 1.0)])
    # flat rate 28.50 ct/kWh
    assert stats[ELEC_COST] == _approx([(h1, 0.1425, 0.1425), (h2, 0.1425, 0.285)])

    metadata = await get_instance(hass).async_add_executor_job(
        partial(get_metadata, hass, statistic_ids={ELEC_CONSUMPTION, ELEC_COST})
    )
    consumption_meta = metadata[ELEC_CONSUMPTION][1]
    assert consumption_meta["source"] == "octopus_energy_de"
    assert consumption_meta["unit_of_measurement"] == "kWh"
    assert consumption_meta["has_sum"] is True
    assert consumption_meta["name"] == f"Octopus Strom {ELEC_MALO} Verbrauch"
    cost_meta = metadata[ELEC_COST][1]
    assert cost_meta["unit_of_measurement"] == "EUR"
    assert cost_meta["name"] == f"Octopus Strom {ELEC_MALO} Kosten"
    assert cost_meta["has_sum"] is True


async def test_import_continues_from_last_sum(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    freezer.move_to(NOW)
    await setup_integration(hass, mock_config_entry)

    # the next fetch overlaps the stored hours and adds two new ones
    mock_client.async_get_measurements.return_value = [
        *build_measurements(),
        *_hours("2026-11-27T01:00:00+00:00", "1", "2"),
    ]
    await _refresh(hass, mock_config_entry, freezer, "2026-11-28T10:30:00+00:00")

    stats = await _stats(hass, ELEC_CONSUMPTION, ELEC_COST)
    h = [datetime(2026, 11, 26, 23, tzinfo=UTC) + timedelta(hours=i) for i in range(4)]
    assert stats[ELEC_CONSUMPTION] == _approx(
        [(h[0], 0.5, 0.5), (h[1], 0.5, 1.0), (h[2], 1.0, 2.0), (h[3], 2.0, 4.0)]
    )
    assert stats[ELEC_COST] == _approx(
        [
            (h[0], 0.1425, 0.1425),
            (h[1], 0.1425, 0.285),
            (h[2], 0.285, 0.57),
            (h[3], 0.57, 1.14),
        ]
    )

    # nothing new -> nothing changes
    await _refresh(hass, mock_config_entry, freezer, "2026-11-28T11:30:00+00:00")
    assert await _stats(hass, ELEC_CONSUMPTION, ELEC_COST) == stats


async def test_cost_uses_dynamic_forecast(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    mock_client.async_get_account.side_effect = make_account(forecast=True)
    # 00:00 and 01:00 local on the 28th -> forecast 20.00 and 21.00 ct/kWh,
    # the hour before is outside the forecast -> flat 28.50 ct/kWh
    mock_client.async_get_measurements.return_value = _hours(
        "2026-11-27T22:00:00+00:00", "1", "1", "2"
    )
    freezer.move_to(NOW)
    await setup_integration(hass, mock_config_entry)

    stats = await _stats(hass, ELEC_COST)
    assert [round(state, 6) for _, state, _ in stats[ELEC_COST]] == [0.285, 0.2, 0.42]
    assert stats[ELEC_COST][-1][2] == pytest.approx(0.905)


async def test_cost_uses_local_time_of_use(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    mock_client.async_get_account.side_effect = make_account("account_tou.json")
    # 04:00Z = 05:00 local (night), 05:00Z = 06:00 local (day)
    mock_client.async_get_measurements.return_value = _hours("2026-11-27T04:00:00+00:00", "1", "1")
    freezer.move_to(NOW)
    await setup_integration(hass, mock_config_entry)

    stats = await _stats(hass, ELEC_CONSUMPTION, ELEC_COST)
    assert [state for _, state, _ in stats[ELEC_CONSUMPTION]] == [1.0, 1.0]
    assert [round(state, 6) for _, state, _ in stats[ELEC_COST]] == [0.2, 0.3]


async def test_no_cost_without_rate(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    def no_rate(raw: dict[str, Any]) -> None:
        agreement = raw["allProperties"][0]["electricityMalos"][0]["agreements"][0]
        agreement["unitRateInformation"] = {}

    mock_client.async_get_account.side_effect = make_account(modify=no_rate)
    freezer.move_to(NOW)
    await setup_integration(hass, mock_config_entry)

    stats = await _stats(hass, ELEC_CONSUMPTION, ELEC_COST)
    assert len(stats[ELEC_CONSUMPTION]) == 2
    assert stats[ELEC_COST] == []


async def test_gas_cubic_meters_without_cost(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    mock_client.async_get_account.side_effect = make_account(modify=_gas_smart)
    mock_client.async_get_measurements.side_effect = _measurements_by_malo("m³")
    freezer.move_to(NOW)
    await setup_integration(hass, mock_config_entry)

    stats = await _stats(hass, GAS_CONSUMPTION, GAS_COST, ELEC_COST)
    assert stats[GAS_CONSUMPTION] == _approx(
        [
            (datetime(2026, 11, 26, 23, tzinfo=UTC), 1.0, 1.0),
            (datetime(2026, 11, 27, 0, tzinfo=UTC), 1.0, 2.0),
        ]
    )
    assert stats[GAS_COST] == []
    assert len(stats[ELEC_COST]) == 2

    ids = await get_instance(hass).async_add_executor_job(list_statistic_ids, hass)
    by_id = {item["statistic_id"]: item for item in ids}
    assert by_id[GAS_CONSUMPTION]["statistics_unit_of_measurement"] == "m³"
    assert by_id[GAS_CONSUMPTION]["name"] == f"Octopus Gas {GAS_MALO} Verbrauch"
    assert GAS_COST not in by_id


async def test_gas_in_kwh_has_cost(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    mock_client.async_get_account.side_effect = make_account(modify=_gas_smart)
    mock_client.async_get_measurements.side_effect = _measurements_by_malo("kWh")
    freezer.move_to(NOW)
    await setup_integration(hass, mock_config_entry)
    stats = await _stats(hass, GAS_COST)
    # 1 kWh per hour at 9.80 ct/kWh
    assert [round(state, 6) for _, state, _ in stats[GAS_COST]] == [0.098, 0.098]


async def test_import_nothing_new(hass: HomeAssistant) -> None:
    malo = MarketLocation(ELEC_MALO, Utility.ELECTRICITY, "p", None)
    hourly = _hours("2026-11-27T00:00:00+00:00", "1")
    await async_import_consumption_statistics(
        hass, malo, hourly, datetime(2026, 11, 27, 0, tzinfo=UTC)
    )
    assert (await _stats(hass, ELEC_CONSUMPTION))[ELEC_CONSUMPTION] == []


@pytest.mark.parametrize(
    ("unit", "expected"),
    [
        ("kWh", ("kWh", "energy")),
        (None, ("kWh", "energy")),
        ("m³", ("m³", "volume")),
        ("M3", ("m³", "volume")),
        ("cubic_meters", ("m³", "volume")),
        ("CUBIC_METRES", ("m³", "volume")),
    ],
)
def test_normalize_unit(unit: str | None, expected: tuple[str, str]) -> None:
    assert normalize_unit(unit, Utility.GAS) == expected


def test_statistic_id() -> None:
    malo = MarketLocation("ABC123", Utility.GAS, "p", None)
    assert statistic_id(malo, "consumption") == "octopus_energy_de:gas_abc123_consumption"
