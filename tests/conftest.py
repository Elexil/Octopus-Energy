"""Shared fixtures for Octopus Energy Deutschland tests."""

from __future__ import annotations

from collections.abc import Generator
import json
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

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
