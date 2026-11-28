"""Tests for the ``submit_meter_reading`` service action."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.setup import async_setup_component
import probatio as vol
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.octopus_energy_de.api import (
    Account,
    MeterReadingSubmission,
    OctopusApiError,
    OctopusAuthError,
    OctopusConnectionError,
    OctopusRateLimitError,
    Utility,
)
from custom_components.octopus_energy_de.const import DOMAIN
from custom_components.octopus_energy_de.services import SERVICE_SUBMIT_METER_READING

from .conftest import ACCOUNT_NUMBER, ELEC_MALO, GAS_MALO, NOW, setup_integration
from .test_meter_reading_sensor import _elec, _node, readings_account

pytestmark = pytest.mark.usefixtures("berlin")


@pytest.fixture
async def loaded(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> AsyncMock:
    """Set up the integration with meter readings; return the mocked client."""
    freezer.move_to(NOW)  # 10:30 local on 2026-11-28
    mock_client.async_get_account.side_effect = readings_account()
    mock_client.async_submit_meter_reading.return_value = MeterReadingSubmission(
        date(2026, 11, 28), 1
    )
    await setup_integration(hass, mock_config_entry)
    return mock_client


def _device(hass: HomeAssistant, entry: MockConfigEntry, ident: str) -> str:
    device = dr.async_get(hass).async_get_device_by_identifier((DOMAIN, ident), entry.entry_id)
    assert device is not None
    return device.id


def _elec_device(hass: HomeAssistant, entry: MockConfigEntry) -> str:
    return _device(hass, entry, f"{ACCOUNT_NUMBER}_{ELEC_MALO}")


async def _call(hass: HomeAssistant, **data: Any) -> Any:
    return await hass.services.async_call(
        DOMAIN, SERVICE_SUBMIT_METER_READING, data, blocking=True, return_response=True
    )


async def _invalid(hass: HomeAssistant, key: str, **data: Any) -> ServiceValidationError:
    with pytest.raises(ServiceValidationError) as exc:
        await _call(hass, **data)
    assert exc.value.translation_domain == DOMAIN
    assert exc.value.translation_key == key
    return exc.value


async def test_submit_success(
    hass: HomeAssistant, loaded: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    refreshes = loaded.async_get_account.call_count
    response = await _call(hass, device_id=_elec_device(hass, mock_config_entry), value=12400.7)

    assert response == {
        "reading_date": "2026-11-28",
        "number_of_readings_created": 1,
        "meter_number": "1EMH0012345678",
        "register": "1-1:1.8.0",
    }
    loaded.async_submit_meter_reading.assert_awaited_once_with(
        ACCOUNT_NUMBER,
        "m1",
        Utility.ELECTRICITY,
        date(2026, 11, 28),
        [("1-1:1.8.0", Decimal("12400.7"))],
    )
    await hass.async_block_till_done()
    assert loaded.async_get_account.call_count > refreshes  # account refreshed


async def test_submit_gas_with_explicit_fields(
    hass: HomeAssistant, loaded: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    loaded.async_submit_meter_reading.return_value = MeterReadingSubmission(None, None)
    response = await _call(
        hass,
        device_id=_device(hass, mock_config_entry, f"{ACCOUNT_NUMBER}_{GAS_MALO}"),
        value="4400.5",
        register=" 7-0:3.0.0 ",
        reading_date="2026-11-20",
        meter_id="GAS-778899",  # meter number is accepted as well
    )
    assert response == {
        "reading_date": "2026-11-20",
        "number_of_readings_created": None,
        "meter_number": "GAS-778899",
        "register": "7-0:3.0.0",
    }
    loaded.async_submit_meter_reading.assert_awaited_once_with(
        ACCOUNT_NUMBER, "m2", Utility.GAS, date(2026, 11, 20), [("7-0:3.0.0", Decimal("4400.5"))]
    )


async def test_submit_without_response(
    hass: HomeAssistant, loaded: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    result = await hass.services.async_call(
        DOMAIN,
        SERVICE_SUBMIT_METER_READING,
        {"device_id": _elec_device(hass, mock_config_entry), "value": 12400},
        blocking=True,
    )
    assert result is None
    loaded.async_submit_meter_reading.assert_awaited_once()


async def test_service_registered_without_entry(hass: HomeAssistant) -> None:
    assert await async_setup_component(hass, DOMAIN, {})
    assert hass.services.has_service(DOMAIN, SERVICE_SUBMIT_METER_READING)
    await _invalid(hass, "device_not_found", device_id="nope", value=1)


async def test_device_of_other_integration(
    hass: HomeAssistant, loaded: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    other = MockConfigEntry(domain="other_integration")
    other.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=other.entry_id, identifiers={("other_integration", "x")}
    )
    await _invalid(hass, "device_not_found", device_id=device.id, value=1)


async def test_account_device_rejected(
    hass: HomeAssistant, loaded: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    await _invalid(
        hass,
        "device_not_supply_point",
        device_id=_device(hass, mock_config_entry, ACCOUNT_NUMBER),
        value=1,
    )


async def test_entry_not_loaded(
    hass: HomeAssistant, loaded: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    device_id = _elec_device(hass, mock_config_entry)
    assert await hass.config_entries.async_unload(mock_config_entry.entry_id)
    await _invalid(hass, "entry_not_loaded", device_id=device_id, value=1)


@pytest.mark.parametrize("value", [0, -5])
async def test_value_not_positive(
    hass: HomeAssistant, loaded: AsyncMock, mock_config_entry: MockConfigEntry, value: int
) -> None:
    await _invalid(
        hass, "value_not_positive", device_id=_elec_device(hass, mock_config_entry), value=value
    )
    loaded.async_submit_meter_reading.assert_not_awaited()


@pytest.mark.parametrize("value", ["abc", "nan", "inf"])
async def test_value_not_a_number(
    hass: HomeAssistant, loaded: AsyncMock, mock_config_entry: MockConfigEntry, value: str
) -> None:
    with pytest.raises(vol.Invalid):
        await _call(hass, device_id=_elec_device(hass, mock_config_entry), value=value)


async def test_reading_date_in_future(
    hass: HomeAssistant, loaded: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    err = await _invalid(
        hass,
        "reading_date_in_future",
        device_id=_elec_device(hass, mock_config_entry),
        value=13000,
        reading_date="2026-11-29",
    )
    assert err.translation_placeholders == {"reading_date": "2026-11-29"}


async def test_reading_lower_than_previous(
    hass: HomeAssistant, loaded: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    err = await _invalid(
        hass,
        "reading_lower_than_previous",
        device_id=_elec_device(hass, mock_config_entry),
        value=12000,
    )
    assert err.translation_placeholders == {
        "value": "12000",
        "previous": "12345.6",
        "previous_date": "2026-11-01",
        "register": "1-1:1.8.0",
    }
    # same day as the previous reading is still checked
    await _invalid(
        hass,
        "reading_lower_than_previous",
        device_id=_elec_device(hass, mock_config_entry),
        value=12000,
        reading_date="2026-11-01",
    )
    loaded.async_submit_meter_reading.assert_not_awaited()


async def test_lower_reading_for_earlier_date_and_equal_value_allowed(
    hass: HomeAssistant, loaded: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    device_id = _elec_device(hass, mock_config_entry)
    await _call(hass, device_id=device_id, value=12000, reading_date="2026-10-31")
    await _call(hass, device_id=device_id, value=12345.6)
    assert loaded.async_submit_meter_reading.await_count == 2


async def test_previous_reading_without_date_is_checked(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    freezer.move_to(NOW)
    undated = _node("500", "1-1:1.8.0")
    undated["node"]["readAt"] = None
    mock_client.async_get_account.side_effect = readings_account(electricity=_elec(undated))
    await setup_integration(hass, mock_config_entry)
    err = await _invalid(
        hass,
        "reading_lower_than_previous",
        device_id=_elec_device(hass, mock_config_entry),
        value=400,
    )
    assert err.translation_placeholders["previous_date"] == "-"


async def test_unknown_register_not_compared(
    hass: HomeAssistant, loaded: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    await _call(
        hass, device_id=_elec_device(hass, mock_config_entry), value=5, register="1-1:2.8.0"
    )
    args = loaded.async_submit_meter_reading.await_args.args
    assert args[4] == [("1-1:2.8.0", Decimal(5))]


async def _setup_with(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    **kwargs: Any,
) -> None:
    freezer.move_to(NOW)
    mock_client.async_get_account.side_effect = readings_account(**kwargs)
    mock_client.async_submit_meter_reading.return_value = MeterReadingSubmission(
        date(2026, 11, 28), 1
    )
    await setup_integration(hass, entry)


def _no_readings(account: Account) -> None:
    for malo in account.market_locations:
        for meter in malo.meters:
            meter.readings = []


async def test_default_register_without_readings(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await _setup_with(hass, mock_client, mock_config_entry, freezer, modify=_no_readings)
    response = await _call(hass, device_id=_elec_device(hass, mock_config_entry), value=100)
    assert response["register"] == "1-1:1.8.0"
    # gas: no sensible default -> the register must be given
    err = await _invalid(
        hass,
        "register_required",
        device_id=_device(hass, mock_config_entry, f"{ACCOUNT_NUMBER}_{GAS_MALO}"),
        value=100,
    )
    assert err.translation_placeholders == {"registers": "-"}


async def test_register_required_with_several_registers(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await _setup_with(
        hass,
        mock_client,
        mock_config_entry,
        freezer,
        electricity=_elec(_node("800", "1-1:1.8.2"), _node("2000", "1-1:1.8.1")),
    )
    device_id = _elec_device(hass, mock_config_entry)
    err = await _invalid(hass, "register_required", device_id=device_id, value=3000)
    assert err.translation_placeholders == {"registers": "1-1:1.8.1, 1-1:1.8.2"}
    response = await _call(hass, device_id=device_id, value=900, register="1-1:1.8.2")
    assert response["register"] == "1-1:1.8.2"


def _second_meter(account: Account) -> None:
    malo = account.market_locations[0]
    meter = type(malo.meters[0])(
        id="m9", number="1EMH0099999999", meter_type="SMART", melo_number=None, is_smart=True
    )
    malo.meters.append(meter)


async def test_meter_selection(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await _setup_with(hass, mock_client, mock_config_entry, freezer, modify=_second_meter)
    device_id = _elec_device(hass, mock_config_entry)
    err = await _invalid(hass, "meter_required", device_id=device_id, value=100)
    assert err.translation_placeholders == {"meters": "1EMH0012345678, 1EMH0099999999"}
    err = await _invalid(hass, "meter_not_found", device_id=device_id, value=1, meter_id="zz")
    assert err.translation_placeholders == {"meter_id": "zz"}

    response = await _call(hass, device_id=device_id, value=100, meter_id="m9")
    assert response["meter_number"] == "1EMH0099999999"
    assert response["register"] == "1-1:1.8.0"  # no readings known for m9 -> default
    assert mock_client.async_submit_meter_reading.await_args.args[1] == "m9"


async def test_no_meter(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    def no_meter(account: Account) -> None:
        account.market_locations[0].meters.clear()

    await _setup_with(hass, mock_client, mock_config_entry, freezer, modify=no_meter)
    await _invalid(hass, "no_meter", device_id=_elec_device(hass, mock_config_entry), value=1)


@pytest.mark.parametrize(
    ("error", "key", "placeholders"),
    [
        (OctopusApiError("Meter has no MaLo.", "KT-DE-6411"), "submit_meter_without_malo", None),
        (
            OctopusApiError("Meter reading submission failed.", "KT-DE-6412"),
            "submit_rejected",
            {"code": "KT-DE-6412", "error": "Meter reading submission failed."},
        ),
        (
            OctopusApiError("An internal error occurred.", "KT-DE-6413"),
            "submit_internal_error",
            None,
        ),
        (
            OctopusApiError("Invalid data for meter 1234567890.", "KT-DE-6414"),
            "submit_invalid_data",
            {"code": "KT-DE-6414", "error": "Invalid data for meter **REDACTED**."},
        ),
        (
            OctopusApiError("Something else"),
            "submit_failed",
            {"code": "-", "error": "Something else"},
        ),
        (OctopusAuthError("rejected"), "submit_auth_failed", None),
        (OctopusRateLimitError("slow down"), "submit_rate_limited", None),
        (
            OctopusConnectionError("timeout"),
            "submit_connection_error",
            {"error": "timeout"},
        ),
    ],
)
async def test_api_errors(
    hass: HomeAssistant,
    loaded: AsyncMock,
    mock_config_entry: MockConfigEntry,
    error: Exception,
    key: str,
    placeholders: dict[str, str] | None,
) -> None:
    loaded.async_submit_meter_reading.side_effect = error
    refreshes = loaded.async_get_account.call_count
    with pytest.raises(HomeAssistantError) as exc:
        await _call(hass, device_id=_elec_device(hass, mock_config_entry), value=12400)
    assert not isinstance(exc.value, ServiceValidationError)
    assert exc.value.translation_domain == DOMAIN
    assert exc.value.translation_key == key
    if placeholders is not None:
        assert exc.value.translation_placeholders == placeholders
    if isinstance(error, OctopusApiError) and error.code:
        assert exc.value.translation_placeholders["code"] == error.code
    await hass.async_block_till_done()
    assert loaded.async_get_account.call_count == refreshes  # no refresh on failure


async def test_error_messages_translated(
    hass: HomeAssistant, loaded: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    loaded.async_submit_meter_reading.side_effect = OctopusApiError("bad", "KT-DE-6414")
    with pytest.raises(HomeAssistantError, match=r"invalid \(KT-DE-6414\): bad"):
        await _call(hass, device_id=_elec_device(hass, mock_config_entry), value=12400)
    with pytest.raises(ServiceValidationError, match=r"lower than the last known reading 12345\.6"):
        await _call(hass, device_id=_elec_device(hass, mock_config_entry), value=1)
