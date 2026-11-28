"""Service actions of Octopus Energy Deutschland."""

from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Final

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import ATTR_DEVICE_ID
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv, device_registry as dr
from homeassistant.util import dt as dt_util
import probatio as vol

from .api import (
    MarketLocation,
    Meter,
    OctopusApiError,
    OctopusAuthError,
    OctopusConnectionError,
    OctopusRateLimitError,
    Utility,
)
from .const import DOMAIN
from .coordinator import OctopusConfigEntry, redact_digits

SERVICE_SUBMIT_METER_READING: Final = "submit_meter_reading"
ATTR_VALUE: Final = "value"
ATTR_REGISTER: Final = "register"
ATTR_READING_DATE: Final = "reading_date"
ATTR_METER_ID: Final = "meter_id"

# Register used when nothing is known about the meter yet (single-rate electricity meter).
# UNVERIFIED: the API may expect "1-0:1.8.0" for some meters.
DEFAULT_ELECTRICITY_REGISTER: Final = "1-1:1.8.0"

# Documented errors of create{Electricity,Gas}MeterReadings -> translation keys.
SUBMIT_ERRORS: Final = {
    "KT-DE-6411": "submit_meter_without_malo",
    "KT-DE-6412": "submit_rejected",
    "KT-DE-6413": "submit_internal_error",
    "KT-DE-6414": "submit_invalid_data",
}


def _decimal(value: Any) -> Decimal:
    try:
        result = Decimal(str(value))
    except InvalidOperation as err:
        raise vol.Invalid("expected a number") from err
    if not result.is_finite():
        raise vol.Invalid("expected a finite number")
    return result


SUBMIT_METER_READING_SCHEMA: Final = vol.Schema(
    {
        vol.Required(ATTR_DEVICE_ID): cv.string,
        vol.Required(ATTR_VALUE): _decimal,
        vol.Optional(ATTR_REGISTER): vol.All(cv.string, vol.Strip, vol.Length(min=1)),
        vol.Optional(ATTR_READING_DATE): cv.date,
        vol.Optional(ATTR_METER_ID): vol.All(cv.string, vol.Strip, vol.Length(min=1)),
    }
)


def _invalid(key: str, **placeholders: str) -> ServiceValidationError:
    return ServiceValidationError(
        translation_domain=DOMAIN,
        translation_key=key,
        translation_placeholders=placeholders or None,
    )


def _failed(key: str, **placeholders: str) -> HomeAssistantError:
    return HomeAssistantError(
        translation_domain=DOMAIN,
        translation_key=key,
        translation_placeholders=placeholders or None,
    )


def _resolve_target(
    hass: HomeAssistant, device_id: str
) -> tuple[OctopusConfigEntry, str, MarketLocation]:
    """Return config entry, account number and market location of a MaLo device."""
    device = dr.async_get(hass).async_get(device_id)
    if device is None:
        raise _invalid("device_not_found")
    entries: list[OctopusConfigEntry] = [
        config_entry
        for entry_id in device.config_entries
        if (config_entry := hass.config_entries.async_get_entry(entry_id)) is not None
        and config_entry.domain == DOMAIN
    ]
    if not entries:
        raise _invalid("device_not_found")
    entry = entries[0]
    if entry.state is not ConfigEntryState.LOADED:
        raise _invalid("entry_not_loaded")
    identifiers = {ident for domain, ident in device.identifiers if domain == DOMAIN}
    for number, account in (entry.runtime_data.account.data or {}).items():
        for malo in account.market_locations:
            if f"{number}_{malo.malo_number}" in identifiers:
                return entry, number, malo
    raise _invalid("device_not_supply_point")


def _select_meter(malo: MarketLocation, meter_id: str | None) -> Meter:
    meters = [meter for meter in malo.meters if meter.has_id]
    if meter_id is not None:
        for meter in meters:
            if meter_id in (meter.id, meter.number):
                return meter
        raise _invalid("meter_not_found", meter_id=meter_id)
    if not meters:
        raise _invalid("no_meter")
    if len(meters) > 1:
        raise _invalid("meter_required", meters=", ".join(str(m.number or m.id) for m in meters))
    return meters[0]


def _select_register(utility: Utility, meter: Meter, register: str | None) -> str:
    if register is not None:
        return register
    known = [reading.obis_code for reading in meter.readings]
    if len(known) == 1:
        return known[0]
    if not known and utility is Utility.ELECTRICITY:
        return DEFAULT_ELECTRICITY_REGISTER
    raise _invalid("register_required", registers=", ".join(known) or "-")


def _validate_value(
    meter: Meter, register: str, value: Decimal, reading_date: date, today: date
) -> None:
    if value <= 0:
        raise _invalid("value_not_positive")
    if reading_date > today:
        raise _invalid("reading_date_in_future", reading_date=reading_date.isoformat())
    previous = meter.reading(register)
    if previous is None or value >= previous.value:
        return
    previous_date = previous.read_on
    if previous_date is None or reading_date >= previous_date:
        raise _invalid(
            "reading_lower_than_previous",
            value=format(value, "f"),
            previous=format(previous.value, "f"),
            previous_date=previous_date.isoformat() if previous_date else "-",
            register=register,
        )


async def async_submit_meter_reading(call: ServiceCall) -> ServiceResponse:
    """Submit a meter reading for the meter of a market location."""
    hass = call.hass
    entry, account_number, malo = _resolve_target(hass, call.data[ATTR_DEVICE_ID])
    meter = _select_meter(malo, call.data.get(ATTR_METER_ID))
    register = _select_register(malo.utility, meter, call.data.get(ATTR_REGISTER))
    value: Decimal = call.data[ATTR_VALUE]
    today = dt_util.now().date()
    reading_date: date = call.data.get(ATTR_READING_DATE) or today
    _validate_value(meter, register, value, reading_date, today)

    try:
        result = await entry.runtime_data.client.async_submit_meter_reading(
            account_number, meter.id, malo.utility, reading_date, [(register, value)]
        )
    except OctopusAuthError as err:
        raise _failed("submit_auth_failed") from err
    except OctopusRateLimitError as err:
        raise _failed("submit_rate_limited") from err
    except OctopusConnectionError as err:
        raise _failed("submit_connection_error", error=redact_digits(str(err))) from err
    except OctopusApiError as err:
        code = err.code or "-"
        raise _failed(
            SUBMIT_ERRORS.get(code, "submit_failed"),
            code=code,
            error=redact_digits(str(err).removeprefix(f"{code}: ")),
        ) from err

    await entry.runtime_data.account.async_request_refresh()
    return {
        "reading_date": (result.reading_date or reading_date).isoformat(),
        "number_of_readings_created": result.number_of_readings_created,
        "meter_number": meter.number,
        "register": register,
    }


def async_setup_services(hass: HomeAssistant) -> None:
    """Register the integration's service actions."""
    hass.services.async_register(
        DOMAIN,
        SERVICE_SUBMIT_METER_READING,
        async_submit_meter_reading,
        schema=SUBMIT_METER_READING_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
