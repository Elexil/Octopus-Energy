"""Tests for setup, the coordinators and their helpers."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.octopus_energy_de.api import (
    Measurement,
    OctopusApiError,
    OctopusAuthError,
    OctopusConnectionError,
    OctopusRateLimitError,
    Utility,
)
from custom_components.octopus_energy_de.const import (
    ACCOUNT_UPDATE_INTERVAL,
    DOMAIN,
)
from custom_components.octopus_energy_de.coordinator import (
    CONSUMPTION_ERROR,
    CONSUMPTION_NO_DATA,
    CONSUMPTION_OK,
    CONSUMPTION_SKIPPED_NO_SMART_METER,
    ConsumptionSummary,
    hourly_buckets,
    redact_digits,
    short_malo,
    summarize,
)

from .conftest import (
    ACCOUNT_NUMBER,
    ELEC_MALO,
    GAS_MALO,
    NOW,
    build_account,
    build_measurements,
    entity_id,
    setup_integration,
)

pytestmark = pytest.mark.usefixtures("berlin")


def _reauth_flows(hass: HomeAssistant) -> list[dict]:
    return [
        flow
        for flow in hass.config_entries.flow.async_progress()
        if flow["context"]["source"] == SOURCE_REAUTH and flow["handler"] == DOMAIN
    ]


# ------------------------------------------------------------------- helpers


def test_hourly_buckets_quarter_hours() -> None:
    measurements = build_measurements()
    original = [m.value for m in measurements]
    hourly = hourly_buckets(measurements)
    assert hourly == [
        Measurement(
            datetime(2026, 11, 26, 23, tzinfo=UTC),
            datetime(2026, 11, 27, 0, tzinfo=UTC),
            Decimal("0.500"),
            "kWh",
        ),
        Measurement(
            datetime(2026, 11, 27, 0, tzinfo=UTC),
            datetime(2026, 11, 27, 1, tzinfo=UTC),
            Decimal("0.500"),
            "kWh",
        ),
    ]
    assert [m.value for m in measurements] == original  # input not mutated


def test_hourly_buckets_mixed_timezones_and_order() -> None:
    items = [
        Measurement(
            datetime.fromisoformat("2026-11-27T02:30:00+01:00"),
            datetime.fromisoformat("2026-11-27T02:45:00+01:00"),
            Decimal(2),
            "kWh",
        ),
        Measurement(
            datetime(2026, 11, 27, 0, 0, tzinfo=UTC),
            datetime(2026, 11, 27, 0, 15, tzinfo=UTC),
            Decimal(1),
            "kWh",
        ),
        Measurement(
            datetime(2026, 11, 27, 1, 45, tzinfo=UTC),
            datetime(2026, 11, 27, 2, 0, tzinfo=UTC),
            Decimal(3),
            "kWh",
        ),
    ]
    hourly = hourly_buckets(items)
    assert [(m.start, m.value) for m in hourly] == [
        (datetime(2026, 11, 27, 0, tzinfo=UTC), Decimal(1)),
        (datetime(2026, 11, 27, 1, tzinfo=UTC), Decimal(5)),  # 02:30+01:00 == 01:30Z
    ]
    assert all(m.end - m.start == timedelta(hours=1) for m in hourly)
    assert hourly_buckets([]) == []


async def test_summarize(hass: HomeAssistant) -> None:
    assert summarize([], date(2026, 11, 28)) == ConsumptionSummary()

    def hour(iso: str, value: str) -> Measurement:
        start = datetime.fromisoformat(iso)
        return Measurement(start, start + timedelta(hours=1), Decimal(value), "kWh")

    hourly = [
        hour("2026-11-26T22:00:00+00:00", "9"),  # 23:00 Berlin on the 26th -> ignored
        hour("2026-11-26T23:00:00+00:00", "1"),  # 00:00 Berlin on the 27th -> yesterday
        hour("2026-11-27T22:00:00+00:00", "2"),  # 23:00 Berlin on the 27th -> yesterday
        hour("2026-11-27T23:00:00+00:00", "4"),  # 00:00 Berlin on the 28th -> today
        hour("2026-11-28T08:00:00+00:00", "8"),
    ]
    summary = summarize(hourly, date(2026, 11, 28))
    assert summary.yesterday == Decimal(3)
    assert summary.today == Decimal(12)
    assert summary.unit == "kWh"
    assert summary.last_interval_end == datetime(2026, 11, 28, 9, tzinfo=UTC)
    assert summary.hourly is hourly

    only_old = summarize(hourly[:1], date(2026, 11, 28))
    assert only_old.today is None
    assert only_old.yesterday is None


# --------------------------------------------------------------------- setup


@pytest.mark.parametrize(
    "exc",
    [
        OctopusConnectionError("down"),
        OctopusRateLimitError("slow"),
        OctopusApiError("weird"),
    ],
)
async def test_setup_retry_on_account_numbers_error(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    exc: Exception,
) -> None:
    mock_client.async_get_account_numbers.side_effect = exc
    await setup_integration(hass, mock_config_entry)
    assert mock_config_entry.state is ConfigEntryState.SETUP_RETRY
    assert not _reauth_flows(hass)


@pytest.mark.parametrize(
    "exc",
    [OctopusConnectionError("down"), OctopusRateLimitError("slow"), OctopusApiError("x")],
)
async def test_setup_retry_on_account_error(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    exc: Exception,
) -> None:
    mock_client.async_get_account.side_effect = exc
    await setup_integration(hass, mock_config_entry)
    assert mock_config_entry.state is ConfigEntryState.SETUP_RETRY


async def test_setup_no_accounts(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    mock_client.async_get_account_numbers.return_value = []
    await setup_integration(hass, mock_config_entry)
    assert mock_config_entry.state is ConfigEntryState.SETUP_RETRY
    mock_client.async_get_account.assert_not_called()


@pytest.mark.parametrize("method", ["async_get_account_numbers", "async_get_account"])
async def test_setup_auth_failed_starts_reauth(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    method: str,
) -> None:
    getattr(mock_client, method).side_effect = OctopusAuthError("nope")
    await setup_integration(hass, mock_config_entry)
    assert mock_config_entry.state is ConfigEntryState.SETUP_ERROR
    flows = _reauth_flows(hass)
    assert len(flows) == 1
    assert flows[0]["context"]["entry_id"] == mock_config_entry.entry_id


async def test_setup_fetches_every_account(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    mock_client.async_get_account_numbers.return_value = [ACCOUNT_NUMBER]
    await setup_integration(hass, mock_config_entry)
    assert mock_config_entry.state is ConfigEntryState.LOADED
    mock_client.async_get_account.assert_called_once()
    number, today = mock_client.async_get_account.call_args.args
    assert number == ACCOUNT_NUMBER
    assert isinstance(today, date)


# -------------------------------------------------------------------- updates


@pytest.mark.parametrize(
    "exc",
    [OctopusConnectionError("down"), OctopusRateLimitError("slow"), OctopusApiError("x")],
)
async def test_update_failure_makes_entities_unavailable(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    exc: Exception,
) -> None:
    freezer.move_to(NOW)
    await setup_integration(hass, mock_config_entry)
    balance = entity_id(hass, "balance")
    rate = entity_id(hass, "unit_rate", ELEC_MALO)
    assert hass.states.get(balance).state == "98.45"

    mock_client.async_get_account.side_effect = exc
    freezer.tick(ACCOUNT_UPDATE_INTERVAL + timedelta(seconds=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get(balance).state == STATE_UNAVAILABLE
    assert hass.states.get(rate).state == STATE_UNAVAILABLE
    assert mock_config_entry.state is ConfigEntryState.LOADED
    assert not _reauth_flows(hass)

    # recovers on the next successful update (rate limit backs off for 15 minutes)
    mock_client.async_get_account.side_effect = lambda *_a, **_k: build_account()
    freezer.tick(ACCOUNT_UPDATE_INTERVAL + timedelta(seconds=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get(balance).state == "98.45"
    assert hass.states.get(rate).state == "0.285"


async def test_update_auth_failure_starts_reauth(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    freezer.move_to(NOW)
    await setup_integration(hass, mock_config_entry)
    mock_client.async_get_account.side_effect = OctopusAuthError("expired")
    freezer.tick(ACCOUNT_UPDATE_INTERVAL + timedelta(seconds=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get(entity_id(hass, "balance")).state == STATE_UNAVAILABLE
    assert len(_reauth_flows(hass)) == 1


# ---------------------------------------------------------------- consumption


async def test_consumption_initial_window(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    freezer.move_to(NOW)
    await setup_integration(hass, mock_config_entry)
    # only the smart-meter MaLo is queried (the gas meter is conventional)
    mock_client.async_get_measurements.assert_called_once()
    call = mock_client.async_get_measurements.call_args
    prop, malo, utility, start, end = call.args
    assert (prop, malo, utility) == ("98765", ELEC_MALO, Utility.ELECTRICITY)
    assert start == datetime.fromisoformat("2026-10-29T10:00:00+01:00")  # 30 days, full hour
    assert end == datetime.fromisoformat(NOW)
    assert call.kwargs == {"timezone": "Europe/Berlin"}


async def _refresh_consumption(
    hass: HomeAssistant, entry: MockConfigEntry, freezer: FrozenDateTimeFactory, to: str
) -> None:
    """Move the clock and run a consumption refresh deterministically."""
    await async_wait_recording_done(hass)
    freezer.move_to(to)
    await entry.runtime_data.consumption.async_refresh()
    await hass.async_block_till_done()
    await async_wait_recording_done(hass)


async def test_consumption_window_after_import(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    freezer.move_to(NOW)
    await setup_integration(hass, mock_config_entry)

    # recent statistics exist -> refresh the last 3 days only
    await _refresh_consumption(hass, mock_config_entry, freezer, "2026-11-28T10:31:00+00:00")
    start = mock_client.async_get_measurements.call_args.args[3]
    assert start == datetime.fromisoformat("2026-11-25T11:00:00+01:00")

    # statistics older than 3 days -> continue from the last stored hour
    await _refresh_consumption(hass, mock_config_entry, freezer, "2026-12-08T09:30:00+00:00")
    start = mock_client.async_get_measurements.call_args.args[3]
    assert start == datetime(2026, 11, 27, 0, tzinfo=UTC)

    # very old statistics -> never more than 30 days back
    await _refresh_consumption(hass, mock_config_entry, freezer, "2027-02-01T09:30:00+00:00")
    start = mock_client.async_get_measurements.call_args.args[3]
    assert start == datetime.fromisoformat("2027-01-02T10:00:00+01:00")


async def test_consumption_auth_failure_starts_reauth(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    freezer.move_to(NOW)
    mock_client.async_get_measurements.side_effect = OctopusAuthError("expired")
    await setup_integration(hass, mock_config_entry)
    assert mock_config_entry.state is ConfigEntryState.LOADED
    assert len(_reauth_flows(hass)) == 1
    assert (
        hass.states.get(entity_id(hass, "consumption_today", ELEC_MALO)).state == STATE_UNAVAILABLE
    )
    assert hass.states.get(entity_id(hass, "balance")).state == "98.45"


async def test_consumption_error_skips_malo(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    freezer.move_to(NOW)
    mock_client.async_get_measurements.side_effect = OctopusApiError("no data")
    await setup_integration(hass, mock_config_entry)
    assert not _reauth_flows(hass)
    for key in ("consumption_today", "consumption_yesterday", "last_reading"):
        assert hass.states.get(entity_id(hass, key, ELEC_MALO)).state == STATE_UNAVAILABLE

    mock_client.async_get_measurements.side_effect = None
    await _refresh_consumption(hass, mock_config_entry, freezer, "2026-11-28T09:45:00+00:00")
    assert float(hass.states.get(entity_id(hass, "consumption_yesterday", ELEC_MALO)).state) == 1.0


async def test_consumption_empty_result(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    freezer.move_to(NOW)
    mock_client.async_get_measurements.return_value = []
    await setup_integration(hass, mock_config_entry)
    today = hass.states.get(entity_id(hass, "consumption_today", ELEC_MALO))
    assert today.state == "unknown"
    assert today.attributes["unit_of_measurement"] == "kWh"
    last = hass.states.get(entity_id(hass, "last_reading", ELEC_MALO))
    assert last.state == "unknown"


# ------------------------------------------------------------ consumption status


def test_status_helpers() -> None:
    assert short_malo(ELEC_MALO) == "...7890"
    assert redact_digits("MaLo 51234567890 / KT-CT-4321 / 12345") == (
        "MaLo **REDACTED** / KT-CT-4321 / 12345"
    )


async def test_consumption_status_ok_and_skipped(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    freezer.move_to(NOW)
    await setup_integration(hass, mock_config_entry)
    status = mock_config_entry.runtime_data.consumption.status
    assert list(status) == [ELEC_MALO, GAS_MALO]

    elec = status[ELEC_MALO]
    assert elec["state"] == CONSUMPTION_OK
    assert elec["utility"] == "electricity"
    assert elec["measurements"] == len(build_measurements())
    assert elec["error"] is None
    assert elec["fetched_from"] == datetime.fromisoformat("2026-10-29T10:00:00+01:00")
    assert elec["fetched_to"] == datetime.fromisoformat(NOW)
    assert elec["last_statistic_start"] is None

    assert status[GAS_MALO] == {
        "utility": "gas",
        "state": CONSUMPTION_SKIPPED_NO_SMART_METER,
        "meters": [{"meter_type": "CONVENTIONAL", "should_receive_smart_meter_data": False}],
    }

    await _refresh_consumption(hass, mock_config_entry, freezer, "2026-11-28T10:31:00+00:00")
    assert status is not mock_config_entry.runtime_data.consumption.status
    refreshed = mock_config_entry.runtime_data.consumption.status[ELEC_MALO]
    assert refreshed["last_statistic_start"] is not None


async def test_consumption_status_no_data_logged_once(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    freezer.move_to(NOW)
    mock_client.async_get_measurements.return_value = []
    with caplog.at_level("DEBUG", logger="custom_components.octopus_energy_de.coordinator"):
        await setup_integration(hass, mock_config_entry)
        await _refresh_consumption(hass, mock_config_entry, freezer, "2026-11-28T10:31:00+00:00")

    status = mock_config_entry.runtime_data.consumption.status[ELEC_MALO]
    assert status["state"] == CONSUMPTION_NO_DATA
    assert status["measurements"] == 0
    records = [r for r in caplog.records if "no consumption" in r.getMessage()]
    assert [r.levelname for r in records] == ["INFO", "DEBUG"]
    ours = [r for r in caplog.records if r.name.startswith("custom_components.octopus_energy_de")]
    assert all(ELEC_MALO not in r.getMessage() for r in ours)
    assert "...7890" in records[0].getMessage()
    skipped = [r for r in caplog.records if "no smart meter" in r.getMessage()]
    assert [r.levelname for r in skipped] == ["INFO", "DEBUG"]


async def test_consumption_status_error_with_code(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    freezer.move_to(NOW)
    mock_client.async_get_measurements.side_effect = OctopusApiError(
        f"No measurements for {ELEC_MALO}", "KT-CT-4301"
    )
    with caplog.at_level("INFO", logger="custom_components.octopus_energy_de.coordinator"):
        await setup_integration(hass, mock_config_entry)

    status = mock_config_entry.runtime_data.consumption.status[ELEC_MALO]
    assert status["state"] == CONSUMPTION_ERROR
    assert status["error"] == "KT-CT-4301: No measurements for **REDACTED**"
    assert status["measurements"] == 0
    ours = [
        r.getMessage()
        for r in caplog.records
        if r.name.startswith("custom_components.octopus_energy_de")
    ]
    assert ours
    assert all(ELEC_MALO not in message for message in ours)
    assert any("KT-CT-4301" in message for message in ours)


async def test_consumption_status_error_without_code(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    freezer.move_to(NOW)
    mock_client.async_get_measurements.side_effect = OctopusConnectionError()
    await setup_integration(hass, mock_config_entry)
    status = mock_config_entry.runtime_data.consumption.status[ELEC_MALO]
    assert status["state"] == CONSUMPTION_ERROR
    assert status["error"] == "OctopusConnectionError"


async def test_consumption_status_malo_without_meters(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    account = build_account()
    for malo in account.market_locations:
        malo.meters = []
    mock_client.async_get_account.side_effect = None
    mock_client.async_get_account.return_value = account
    freezer.move_to(NOW)
    await setup_integration(hass, mock_config_entry)
    status = mock_config_entry.runtime_data.consumption.status
    assert status[GAS_MALO]["state"] == CONSUMPTION_OK
    assert mock_client.async_get_measurements.call_count == 2


async def test_unload(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    await setup_integration(hass, mock_config_entry)
    assert await hass.config_entries.async_unload(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert mock_config_entry.state is ConfigEntryState.NOT_LOADED
    assert hass.states.get(entity_id(hass, "balance")).state == STATE_UNAVAILABLE
