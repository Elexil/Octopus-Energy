"""Data update coordinators for Octopus Energy Deutschland."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
import logging
import re
from typing import Any, Final

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    Account,
    MarketLocation,
    Measurement,
    OctopusApiError,
    OctopusAuthError,
    OctopusError,
    OctopusGermanyClient,
    OctopusRateLimitError,
)
from .const import (
    ACCOUNT_UPDATE_INTERVAL,
    CONSUMPTION_INITIAL_DAYS,
    CONSUMPTION_REFRESH_DAYS,
    CONSUMPTION_UPDATE_INTERVAL,
    DOMAIN,
    TIMEZONE,
)
from .statistics import async_import_consumption_statistics, async_last_statistic_start

_LOGGER = logging.getLogger(__name__)

type OctopusConfigEntry = ConfigEntry[OctopusRuntimeData]


@dataclass(slots=True)
class OctopusRuntimeData:
    """Objects stored on the config entry while it is loaded."""

    client: OctopusGermanyClient
    account: OctopusAccountCoordinator
    consumption: OctopusConsumptionCoordinator


class OctopusAccountCoordinator(DataUpdateCoordinator[dict[str, Account]]):
    """Fetch account, tariff, balance, payment schedule and bill data."""

    config_entry: OctopusConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: OctopusConfigEntry, client: OctopusGermanyClient
    ) -> None:
        """Initialise the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN}_account",
            update_interval=ACCOUNT_UPDATE_INTERVAL,
        )
        self.client = client
        self.account_numbers: list[str] = []

    async def _async_setup(self) -> None:
        """Discover the account numbers once."""
        try:
            self.account_numbers = await self.client.async_get_account_numbers()
        except OctopusAuthError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key="auth_failed"
            ) from err
        except OctopusError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="update_failed",
                translation_placeholders={"error": str(err)},
            ) from err
        if not self.account_numbers:
            raise UpdateFailed(translation_domain=DOMAIN, translation_key="no_accounts")

    async def _async_update_data(self) -> dict[str, Account]:
        """Fetch the latest data for all accounts."""
        today = dt_util.now().date()
        accounts: dict[str, Account] = {}
        try:
            for number in self.account_numbers:
                accounts[number] = await self.client.async_get_account(number, today)
        except OctopusAuthError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key="auth_failed"
            ) from err
        except OctopusRateLimitError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN, translation_key="rate_limited", retry_after=900
            ) from err
        except OctopusError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="update_failed",
                translation_placeholders={"error": str(err)},
            ) from err
        return accounts


@dataclass(slots=True)
class ConsumptionSummary:
    """Aggregated consumption for one market location."""

    unit: str | None = None
    today: Decimal | None = None
    yesterday: Decimal | None = None
    last_interval_end: datetime | None = None
    hourly: list[Measurement] = field(default_factory=list)


def hourly_buckets(measurements: list[Measurement]) -> list[Measurement]:
    """Aggregate (quarter-)hourly measurements into full UTC hours."""
    buckets: dict[datetime, Measurement] = {}
    for item in measurements:
        start = dt_util.as_utc(item.start).replace(minute=0, second=0, microsecond=0)
        bucket = buckets.get(start)
        if bucket is None:
            buckets[start] = Measurement(start, start + timedelta(hours=1), item.value, item.unit)
        else:
            bucket.value += item.value
    return [buckets[key] for key in sorted(buckets)]


def summarize(hourly: list[Measurement], today: date) -> ConsumptionSummary:
    """Build day totals (local time) from hourly values."""
    summary = ConsumptionSummary(hourly=hourly)
    if not hourly:
        return summary
    summary.unit = hourly[-1].unit
    summary.last_interval_end = hourly[-1].end
    yesterday = today - timedelta(days=1)
    for item in hourly:
        day = dt_util.as_local(item.start).date()
        if day == today:
            summary.today = (summary.today or Decimal(0)) + item.value
        elif day == yesterday:
            summary.yesterday = (summary.yesterday or Decimal(0)) + item.value
    return summary


# Values of ``OctopusConsumptionCoordinator.status[malo]["state"]``.
CONSUMPTION_OK: Final = "ok"
CONSUMPTION_NO_DATA: Final = "no_data"
CONSUMPTION_ERROR: Final = "error"
CONSUMPTION_SKIPPED_NO_SMART_METER: Final = "skipped_no_smart_meter"


def short_malo(malo_number: str) -> str:
    """Return a log-safe reference to a MaLo (last four characters only)."""
    return f"...{malo_number[-4:]}"


_LONG_DIGITS: Final = re.compile(r"\d{6,}")


def redact_digits(text: str) -> str:
    """Mask digit runs of length >= 6 (MaLo, meter or account numbers) in free text."""
    return _LONG_DIGITS.sub("**REDACTED**", text)


def _error_text(err: OctopusError) -> str:
    """Return a redacted error message including the Kraken error code, if any."""
    code = err.code if isinstance(err, OctopusApiError) else None
    text = str(err) or type(err).__name__
    if code is not None and code not in text:
        text = f"{code}: {text}"
    return redact_digits(text)


class OctopusConsumptionCoordinator(DataUpdateCoordinator[dict[str, ConsumptionSummary]]):
    """Fetch smart-meter interval data and feed the long-term statistics."""

    config_entry: OctopusConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: OctopusConfigEntry,
        client: OctopusGermanyClient,
        account: OctopusAccountCoordinator,
    ) -> None:
        """Initialise the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN}_consumption",
            update_interval=CONSUMPTION_UPDATE_INTERVAL,
        )
        self.client = client
        self.account = account
        # Per-MaLo outcome of the last refresh, keyed by MaLo number (see diagnostics).
        self.status: dict[str, dict[str, Any]] = {}
        self._reported: set[str] = set()

    def _market_locations(self) -> list[tuple[Account, MarketLocation]]:
        return [
            (account, malo)
            for account in (self.account.data or {}).values()
            for malo in account.market_locations
        ]

    def _report(self, malo: MarketLocation, message: str, *args: object) -> None:
        """Log a consumption problem at INFO once per MaLo, at DEBUG afterwards."""
        level = logging.DEBUG if malo.malo_number in self._reported else logging.INFO
        self._reported.add(malo.malo_number)
        _LOGGER.log(level, message, malo.utility.value, short_malo(malo.malo_number), *args)

    async def _async_update_data(self) -> dict[str, ConsumptionSummary]:
        """Fetch interval data for every smart-meter market location."""
        now = dt_util.now()
        result: dict[str, ConsumptionSummary] = {}
        status: dict[str, dict[str, Any]] = {}
        try:
            await self._update_market_locations(now, result, status)
        finally:
            self.status = status
        return result

    async def _update_market_locations(
        self,
        now: datetime,
        result: dict[str, ConsumptionSummary],
        status: dict[str, dict[str, Any]],
    ) -> None:
        for _account, malo in self._market_locations():
            entry: dict[str, Any] = {"utility": malo.utility.value}
            status[malo.malo_number] = entry
            if malo.meters and not malo.has_smart_meter:
                entry["state"] = CONSUMPTION_SKIPPED_NO_SMART_METER
                entry["meters"] = [
                    {"meter_type": meter.meter_type, "should_receive_smart_meter_data": meter.is_smart}
                    for meter in malo.meters
                ]
                self._report(
                    malo,
                    "Skipping consumption for %s MaLo %s: the API reports no smart meter "
                    "(meter types: %s)",
                    ", ".join(str(meter.meter_type) for meter in malo.meters),
                )
                continue
            last_start = await async_last_statistic_start(self.hass, malo)
            fetch_from = now - timedelta(days=CONSUMPTION_REFRESH_DAYS)
            if last_start is None:
                fetch_from = now - timedelta(days=CONSUMPTION_INITIAL_DAYS)
            elif last_start < fetch_from:
                fetch_from = max(last_start, now - timedelta(days=CONSUMPTION_INITIAL_DAYS))
            fetch_from = fetch_from.replace(minute=0, second=0, microsecond=0)
            entry.update(
                fetched_from=fetch_from,
                fetched_to=now,
                last_statistic_start=last_start,
                measurements=0,
                error=None,
            )
            try:
                raw = await self.client.async_get_measurements(
                    malo.property_id,
                    malo.malo_number,
                    malo.utility,
                    fetch_from,
                    now,
                    timezone=TIMEZONE,
                )
            except OctopusAuthError as err:
                raise ConfigEntryAuthFailed(
                    translation_domain=DOMAIN, translation_key="auth_failed"
                ) from err
            except OctopusError as err:
                entry["state"] = CONSUMPTION_ERROR
                entry["error"] = _error_text(err)
                self._report(
                    malo, "Fetching consumption for %s MaLo %s failed: %s", entry["error"]
                )
                continue
            entry["measurements"] = len(raw)
            hourly = hourly_buckets(raw)
            result[malo.malo_number] = summarize(hourly, now.date())
            if hourly:
                entry["state"] = CONSUMPTION_OK
                await async_import_consumption_statistics(self.hass, malo, hourly, last_start)
            else:
                entry["state"] = CONSUMPTION_NO_DATA
                self._report(
                    malo,
                    "The API returned no consumption for %s MaLo %s between %s and %s",
                    fetch_from.isoformat(),
                    now.isoformat(),
                )
