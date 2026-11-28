"""Diagnostics support for Octopus Energy Deutschland."""

from __future__ import annotations

from dataclasses import asdict
from datetime import date, datetime, time
from decimal import Decimal
from enum import Enum
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import HomeAssistant

from .coordinator import OctopusConfigEntry

TO_REDACT = {
    CONF_EMAIL,
    CONF_PASSWORD,
    "address",
    "number",
    "malo_number",
    "melo_number",
    "property_id",
    "id",
    "title",
    "unique_id",
}


def _jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_jsonable(v) for v in value]
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime | date | time):
        return value.isoformat()
    if isinstance(value, Enum):
        return value.value
    return value


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: OctopusConfigEntry
) -> dict[str, Any]:
    """Return redacted diagnostics for a config entry."""
    data = entry.runtime_data
    accounts = [_jsonable(asdict(account)) for account in (data.account.data or {}).values()]
    consumption = {
        f"malo_{index}": {
            "unit": summary.unit,
            "today": _jsonable(summary.today),
            "yesterday": _jsonable(summary.yesterday),
            "last_interval_end": _jsonable(summary.last_interval_end),
            "hourly_values": len(summary.hourly),
        }
        for index, summary in enumerate((data.consumption.data or {}).values())
    }
    return {
        "entry": async_redact_data(entry.as_dict(), TO_REDACT),
        "accounts": async_redact_data(accounts, TO_REDACT),
        "consumption": consumption,
        "last_update_success": {
            "account": data.account.last_update_success,
            "consumption": data.consumption.last_update_success,
        },
    }
