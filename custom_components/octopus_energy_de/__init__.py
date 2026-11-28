"""The Octopus Energy Deutschland integration."""

from __future__ import annotations

from homeassistant.const import CONF_EMAIL, CONF_PASSWORD, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType

from .api import OctopusGermanyClient
from .const import DOMAIN
from .coordinator import (
    OctopusAccountCoordinator,
    OctopusConfigEntry,
    OctopusConsumptionCoordinator,
    OctopusRuntimeData,
)
from .services import async_setup_services

PLATFORMS: list[Platform] = [Platform.SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the service actions (available even while no entry is loaded)."""
    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: OctopusConfigEntry) -> bool:
    """Set up Octopus Energy Deutschland from a config entry."""
    client = OctopusGermanyClient(
        async_get_clientsession(hass), entry.data[CONF_EMAIL], entry.data[CONF_PASSWORD]
    )
    account = OctopusAccountCoordinator(hass, entry, client)
    await account.async_config_entry_first_refresh()

    consumption = OctopusConsumptionCoordinator(hass, entry, client, account)

    entry.runtime_data = OctopusRuntimeData(client=client, account=account, consumption=consumption)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # Backfilling interval data can take a while; never block startup on it.
    entry.async_create_background_task(
        hass, consumption.async_refresh(), f"{entry.entry_id}_consumption_first_refresh"
    )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: OctopusConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
