"""Tests for diagnostics."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock

from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.diagnostics import REDACTED
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.diagnostics import (
    get_diagnostics_for_config_entry,
)
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from .conftest import ACCOUNT_NUMBER, EMAIL, NOW, PASSWORD, setup_integration

pytestmark = pytest.mark.usefixtures("berlin")

SECRETS = [
    EMAIL,
    PASSWORD,
    ACCOUNT_NUMBER,
    "Musterstra",  # address
    "12345 Musterstadt",
    "98765",  # property id
    "51234567890",  # electricity MaLo
    "59876543210",  # gas MaLo
    "1EMH0012345678",  # meter numbers
    "GAS-778899",
    "DE0001234567890000000000000000001",  # MeLo
    "DE0009876543210000000000000000002",
    "L-1",  # ledger numbers
    "L-2",
]


async def test_diagnostics_redacted(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    real_now = dt_util.utcnow()
    freezer.move_to(NOW)
    await setup_integration(hass, mock_config_entry)
    freezer.move_to(real_now)  # keep the test client's access token valid

    diag = await get_diagnostics_for_config_entry(hass, hass_client, mock_config_entry)
    dump = json.dumps(diag, ensure_ascii=False)
    for secret in SECRETS:
        assert secret.lower() not in dump.lower(), f"{secret!r} leaked into diagnostics"

    entry = diag["entry"]
    assert entry["data"] == {"email": REDACTED, "password": REDACTED}
    assert entry["title"] == REDACTED
    assert entry["unique_id"] == REDACTED
    assert entry["domain"] == "octopus_energy_de"

    (account,) = diag["accounts"]
    assert account["number"] == REDACTED
    assert account["ledgers"][0] == {
        "number": REDACTED,
        "ledger_type": "ELECTRICITY_LEDGER",
        "balance": 123.45,
    }
    prop = account["properties"][0]
    assert prop["id"] == REDACTED
    assert prop["address"] == REDACTED
    malo = prop["market_locations"][0]
    assert malo["malo_number"] == REDACTED
    assert malo["property_id"] == REDACTED
    assert malo["utility"] == "electricity"
    assert malo["meters"][0]["number"] == REDACTED
    assert malo["meters"][0]["melo_number"] == REDACTED
    assert malo["meters"][0]["is_smart"] is True
    agreement = malo["agreements"][0]
    assert agreement["gross_eur_per_kwh"] == 0.285
    assert agreement["valid_from"] == "2025-01-01T00:00:00+01:00"
    assert account["payment_schedules"][1]["amount_eur"] == 95.0
    assert account["bills"][0]["issued_date"] == "2026-01-10"

    assert diag["consumption"] == {
        "malo_0": {
            "unit": "kWh",
            "today": None,
            "yesterday": 1.0,
            "last_interval_end": "2026-11-27T01:00:00+00:00",
            "hourly_values": 2,
        }
    }
    status = diag["consumption_status"]
    assert status["malo_0"]["state"] == "ok"
    assert status["malo_0"]["utility"] == "electricity"
    assert status["malo_0"]["measurements"] == 8
    assert status["malo_0"]["error"] is None
    assert status["malo_0"]["fetched_to"] == "2026-11-28T10:30:00+01:00"
    assert status["malo_1"] == {
        "utility": "gas",
        "state": "skipped_no_smart_meter",
        "meters": [{"meter_type": "CONVENTIONAL", "should_receive_smart_meter_data": False}],
        "error": None,
    }
    assert diag["last_update_success"] == {"account": True, "consumption": True}


async def test_diagnostics_consumption_error_redacted(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    real_now = dt_util.utcnow()
    freezer.move_to(NOW)
    await setup_integration(hass, mock_config_entry)
    freezer.move_to(real_now)
    # A raw error (e.g. from an older status) must still be redacted on output.
    mock_config_entry.runtime_data.consumption.status["51234567890"].update(
        state="error", error="KT-CT-4301: no data for 51234567890 / A-1234ABCD"
    )

    diag = await get_diagnostics_for_config_entry(hass, hass_client, mock_config_entry)
    error = diag["consumption_status"]["malo_0"]["error"]
    assert error == "KT-CT-4301: no data for **REDACTED** / A-1234ABCD"
    assert "51234567890" not in json.dumps(diag)


async def test_diagnostics_tou_times_serialised(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    from .test_sensor import make_account

    real_now = dt_util.utcnow()
    freezer.move_to(NOW)
    mock_client.async_get_account.side_effect = make_account("account_tou.json")
    mock_client.async_get_measurements.return_value = []
    await setup_integration(hass, mock_config_entry)
    freezer.move_to(real_now)

    diag = await get_diagnostics_for_config_entry(hass, hass_client, mock_config_entry)
    rates = diag["accounts"][0]["properties"][0]["market_locations"][0]["agreements"][0][
        "tou_rates"
    ]
    assert rates[0]["windows"] == [["06:00:00", "22:00:00"]]
    assert diag["consumption"]["malo_0"]["unit"] is None
    assert diag["consumption"]["malo_0"]["hourly_values"] == 0
