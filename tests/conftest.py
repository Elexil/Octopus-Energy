"""Shared fixtures for Octopus Energy Deutschland tests."""

from __future__ import annotations

from collections.abc import Generator
import json
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.octopus_energy_de.api import Account
from custom_components.octopus_energy_de.api.models import Measurement, parse_measurements
from custom_components.octopus_energy_de.const import DOMAIN

FIXTURES = Path(__file__).parent / "fixtures"
EMAIL = "kunde@example.com"
PASSWORD = "geheim"
ACCOUNT_NUMBER = "A-1234ABCD"


def load_fixture(name: str) -> dict[str, Any]:
    """Load a JSON fixture."""
    return json.loads((FIXTURES / name).read_text())


def build_account() -> Account:
    """Account model as the client would return it."""
    account = Account.from_api(ACCOUNT_NUMBER, load_fixture("account.json")["data"]["account"])
    account.apply_payment_schedules(load_fixture("payment_schedules.json")["data"]["account"])
    account.apply_bills(load_fixture("bills.json")["data"]["account"])
    return account


def build_measurements() -> list[Measurement]:
    """Interval measurements from both fixture pages."""
    first, _ = parse_measurements(load_fixture("measurements_page1.json")["data"])
    second, _ = parse_measurements(load_fixture("measurements_page2.json")["data"])
    return first + second


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(
    recorder_mock: object, enable_custom_integrations: None
) -> None:
    """Enable custom integrations; recorder must start before ``hass`` (manifest dependency)."""


@pytest.fixture
def mock_config_entry() -> MockConfigEntry:
    """A config entry for the integration."""
    return MockConfigEntry(
        domain=DOMAIN,
        title=EMAIL,
        unique_id=EMAIL,
        data={"email": EMAIL, "password": PASSWORD},
    )


@pytest.fixture
def mock_client() -> Generator[AsyncMock]:
    """Patch the API client used by the integration and the config flow."""
    with (
        patch(
            "custom_components.octopus_energy_de.OctopusGermanyClient", autospec=True
        ) as client_cls,
        patch(
            "custom_components.octopus_energy_de.config_flow.OctopusGermanyClient",
            new=client_cls,
        ),
    ):
        client = client_cls.return_value
        client.async_login.return_value = None
        client.async_get_account_numbers.return_value = [ACCOUNT_NUMBER]
        client.async_get_account.side_effect = lambda *_a, **_k: build_account()
        client.async_get_measurements.return_value = build_measurements()
        yield client


NOW = "2026-11-28T09:30:00+00:00"  # 10:30 in Europe/Berlin


@pytest.fixture
async def berlin(hass: HomeAssistant) -> None:
    """Run Home Assistant in the German time zone."""
    await hass.config.async_set_time_zone("Europe/Berlin")


async def setup_integration(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Add and set up the config entry, including the background consumption refresh."""
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


ELEC_MALO = "51234567890"
GAS_MALO = "59876543210"


def entity_id(hass: HomeAssistant, key: str, malo: str | None = None) -> str:
    """Look up a sensor entity id by its unique id."""
    scope = f"{ACCOUNT_NUMBER}_{malo}" if malo else ACCOUNT_NUMBER
    found = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"{scope}_{key}")
    assert found is not None, f"no entity for {scope}_{key}"
    return found
