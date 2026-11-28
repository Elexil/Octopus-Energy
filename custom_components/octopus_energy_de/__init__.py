"""The Octopus Energy Deutschland integration."""

from __future__ import annotations

from homeassistant.const import CONF_EMAIL, CONF_PASSWORD, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import OctopusGermanyClient
from .coordinator import (
    OctopusAccountCoordinator,
    OctopusConfigEntry,
    OctopusConsumptionCoordinator,
    OctopusRuntimeData,
)

PLATFORMS: list[Platform] = [Platform.SENSOR]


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
