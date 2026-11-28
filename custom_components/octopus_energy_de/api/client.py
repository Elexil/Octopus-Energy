"""Async client for the Octopus Energy Germany Kraken GraphQL API."""

from __future__ import annotations

import asyncio
import base64
import binascii
from datetime import date, datetime
from decimal import Decimal
import json
import logging
import time
from typing import Any

import aiohttp

from .exceptions import (
    OctopusApiError,
    OctopusAuthError,
    OctopusConnectionError,
    OctopusRateLimitError,
)
from .models import (
    TARIFF_TIMEZONE,
    Account,
    Measurement,
    Meter,
    MeterReadingSubmission,
    Utility,
    parse_measurements,
    parse_meter_readings,
)
from .queries import (
    ACCOUNT_QUERY,
    BILLS_QUERY,
    BILLS_QUERY_BASIC,
    ELECTRICITY_METER_READINGS_QUERY,
    GAS_METER_READINGS_QUERY,
    GRAPHQL_URL,
    LOGIN_MUTATION,
    MEASUREMENTS_QUERY,
    PAYMENT_SCHEDULES_QUERY,
    RATE_FORECAST_QUERY,
    SUBMIT_ELECTRICITY_READINGS_MUTATION,
    SUBMIT_GAS_READINGS_MUTATION,
    VIEWER_ACCOUNTS_QUERY,
)

_LOGGER = logging.getLogger(__name__)

ERROR_TOKEN_EXPIRED = "KT-CT-1124"
ERROR_RATE_LIMITED = "KT-CT-1199"
# Errors of obtainKrakenToken that mean "wrong credentials / no access".
LOGIN_ERROR_CODES = frozenset(
    {"KT-CT-1134", "KT-CT-1135", "KT-CT-1138", "KT-CT-1139", "KT-CT-11334"}
)
# Errors that mean the token is no longer accepted.
AUTH_ERROR_CODES = frozenset({"KT-CT-1111", "KT-CT-1112", "KT-CT-1143", ERROR_TOKEN_EXPIRED})

TOKEN_REFRESH_MARGIN = 300  # seconds before expiry to refresh
DEFAULT_TOKEN_LIFETIME = 3600
REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=30)
MEASUREMENT_PAGE_SIZE = 100
MAX_MEASUREMENT_PAGES = 50

FREQUENCY_HOUR = "HOUR_INTERVAL"
FREQUENCY_DAY = "DAY_INTERVAL"
FREQUENCY_RAW = "RAW_INTERVAL"


def _jwt_expiry(token: str) -> float | None:
    """Read ``exp`` from a JWT without verifying it."""
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        data = json.loads(base64.urlsafe_b64decode(payload))
    except IndexError, ValueError, binascii.Error:
        return None
    exp = data.get("exp") if isinstance(data, dict) else None
    return float(exp) if isinstance(exp, int | float) else None


def _error_code(error: dict[str, Any]) -> str | None:
    extensions = error.get("extensions")
    if isinstance(extensions, dict):
        code = extensions.get("errorCode")
        return str(code) if code else None
    return None


class OctopusGermanyClient:
    """Client for one Octopus Energy Germany customer login."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        email: str,
        password: str,
        *,
        endpoint: str = GRAPHQL_URL,
    ) -> None:
        """Initialise the client with an (injected) aiohttp session."""
        self._session = session
        self._email = email
        self._password = password
        self._endpoint = endpoint
        self._token: str | None = None
        self._token_expires_at: float = 0
        self._refresh_token: str | None = None
        self._refresh_expires_at: float = 0
        self._auth_lock = asyncio.Lock()

    # ------------------------------------------------------------------ transport

    async def _post(
        self, query: str, variables: dict[str, Any] | None, token: str | None
    ) -> dict[str, Any]:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if token:
            headers["Authorization"] = token
        try:
            async with self._session.post(
                self._endpoint,
                json={"query": query, "variables": variables or {}},
                headers=headers,
                timeout=REQUEST_TIMEOUT,
            ) as resp:
                if resp.status == 429:
                    raise OctopusRateLimitError("HTTP 429 Too Many Requests")
                if resp.status in (401, 403):
                    raise OctopusAuthError(f"HTTP {resp.status}")
                if resp.status >= 400:
                    raise OctopusConnectionError(f"HTTP {resp.status}")
                body = await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError) as err:
            raise OctopusConnectionError(f"Error talking to Octopus API: {err}") from err
        except ValueError as err:  # invalid JSON
            raise OctopusConnectionError("Invalid JSON from Octopus API") from err
        if not isinstance(body, dict):
            raise OctopusConnectionError("Unexpected response from Octopus API")
        return body

    # ----------------------------------------------------------------- auth

    async def _obtain_token(self, credentials: dict[str, str]) -> None:
        body = await self._post(LOGIN_MUTATION, {"input": credentials}, token=None)
        errors = body.get("errors") or []
        if errors:
            codes = {_error_code(e) for e in errors}
            if ERROR_RATE_LIMITED in codes:
                raise OctopusRateLimitError("Login rate limited")
            raise OctopusAuthError(
                "; ".join(str(e.get("message")) for e in errors) or "Login failed"
            )
        result = (body.get("data") or {}).get("obtainKrakenToken") or {}
        token = result.get("token")
        if not token:
            raise OctopusAuthError("Login returned no token")
        payload = result.get("payload")
        if isinstance(payload, str):
            try:
                payload = json.loads(payload)
            except ValueError:
                payload = None
        exp = payload.get("exp") if isinstance(payload, dict) else None
        expires_at = float(exp) if isinstance(exp, int | float) else _jwt_expiry(token)
        self._token = token
        self._token_expires_at = expires_at or time.time() + DEFAULT_TOKEN_LIFETIME
        refresh = result.get("refreshToken")
        if refresh:
            self._refresh_token = refresh
            refresh_exp = result.get("refreshExpiresIn")
            self._refresh_expires_at = (
                float(refresh_exp) if isinstance(refresh_exp, int | float) else 0
            )

    def _token_valid(self) -> bool:
        return (
            self._token is not None and time.time() < self._token_expires_at - TOKEN_REFRESH_MARGIN
        )

    async def _ensure_token(self, force: bool = False) -> str:
        async with self._auth_lock:
            if force:
                self._token = None
            if self._token_valid():
                assert self._token is not None
                return self._token
            if self._refresh_token and (
                not self._refresh_expires_at or time.time() < self._refresh_expires_at
            ):
                try:
                    await self._obtain_token({"refreshToken": self._refresh_token})
                except OctopusAuthError:
                    _LOGGER.debug("Refresh token rejected, logging in again")
                    self._refresh_token = None
                else:
                    assert self._token is not None
                    return self._token
            await self._obtain_token({"email": self._email, "password": self._password})
            assert self._token is not None
            return self._token

    async def async_login(self) -> None:
        """Log in with email/password; raises OctopusAuthError on bad credentials."""
        async with self._auth_lock:
            await self._obtain_token({"email": self._email, "password": self._password})

    # --------------------------------------------------------------- execute

    async def execute(
        self, query: str, variables: dict[str, Any] | None = None, *, mutation: bool = False
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """Run an authenticated query; return ``(data, non_fatal_errors)``.

        Retries once after re-authentication when the token was rejected (HTTP 401/403 or
        an authentication error code); every other failure is raised without a retry. For
        a ``mutation`` the retry only happens if the response carried no data, i.e. the
        request was rejected before anything was written. Raises if no data was returned.
        """
        for attempt in (0, 1):
            token = await self._ensure_token(force=attempt == 1)
            try:
                body = await self._post(query, variables, token)
            except OctopusAuthError:
                if attempt == 0:
                    continue
                raise
            errors: list[dict[str, Any]] = [
                e for e in body.get("errors") or [] if isinstance(e, dict)
            ]
            codes = {_error_code(e) for e in errors}
            data = body.get("data")
            has_data = isinstance(data, dict) and any(v is not None for v in data.values())
            if codes & AUTH_ERROR_CODES and not (mutation and has_data):
                if attempt == 0:
                    _LOGGER.debug("Token rejected (%s), re-authenticating", codes)
                    continue
                raise OctopusAuthError("Octopus API rejected the session")
            if ERROR_RATE_LIMITED in codes:
                raise OctopusRateLimitError("Octopus API rate limit reached")
            if not isinstance(data, dict) or not has_data:
                first = errors[0] if errors else {}
                raise OctopusApiError(
                    str(first.get("message") or "No data returned"), _error_code(first)
                )
            if errors:
                _LOGGER.debug("Partial GraphQL errors: %s", errors)
            return data, errors
        raise OctopusAuthError("Octopus API rejected the session")  # pragma: no cover

    # ------------------------------------------------------------------ API

    async def async_get_account_numbers(self) -> list[str]:
        """Return all account numbers of the logged-in user."""
        data, _ = await self.execute(VIEWER_ACCOUNTS_QUERY)
        accounts = (data.get("viewer") or {}).get("accounts") or []
        return [str(a["number"]) for a in accounts if isinstance(a, dict) and a.get("number")]

    async def _optional(self, name: str, query: str, number: str) -> dict[str, Any] | None:
        """Run a non-essential query; failures are logged and ignored."""
        try:
            data, _ = await self.execute(query, {"accountNumber": number})
        except (OctopusApiError, OctopusRateLimitError) as err:
            _LOGGER.debug("Optional query %s failed for %s: %s", name, number, err)
            return None
        account = data.get("account")
        return account if isinstance(account, dict) else None

    async def async_get_account(self, number: str, today: date | None = None) -> Account:
        """Fetch account, tariffs, payment schedules and bills."""
        data, _ = await self.execute(ACCOUNT_QUERY, {"accountNumber": number})
        raw = data.get("account")
        if not isinstance(raw, dict):
            raise OctopusApiError(f"Account {number} not found")
        account = Account.from_api(number, raw, today)

        if any(malo.utility is Utility.ELECTRICITY for malo in account.market_locations) and (
            forecast := await self._optional("forecast", RATE_FORECAST_QUERY, number)
        ):
            account.apply_forecast(forecast)
        if schedules := await self._optional("payment_schedules", PAYMENT_SCHEDULES_QUERY, number):
            account.apply_payment_schedules(schedules)
        if bills := await self._get_bills(number):
            account.apply_bills(bills)
        for malo in account.market_locations:
            for meter in malo.meters:
                await self._get_meter_readings(number, malo.utility, meter)
        return account

    async def _get_meter_readings(self, number: str, utility: Utility, meter: Meter) -> None:
        """Attach the newest register readings to ``meter``; failures are non-fatal."""
        if not meter.has_id:
            return
        query = (
            ELECTRICITY_METER_READINGS_QUERY
            if utility is Utility.ELECTRICITY
            else GAS_METER_READINGS_QUERY
        )
        try:
            data, _ = await self.execute(query, {"accountNumber": number, "meterId": meter.id})
        except (OctopusApiError, OctopusRateLimitError) as err:
            _LOGGER.debug("Optional query meter_readings (%s) failed: %s", utility.value, err)
            return
        meter.readings = parse_meter_readings(data, utility)

    async def async_submit_meter_reading(
        self,
        account_number: str,
        meter_id: str,
        utility: Utility,
        reading_date: date,
        readings: list[tuple[str, Decimal]],
    ) -> MeterReadingSubmission:
        """Submit register readings (``[(obis_code, value), ...]``) for one meter.

        Never retried blindly: only a rejected token (nothing written) leads to one retry.
        """
        mutation, field_name = (
            (SUBMIT_ELECTRICITY_READINGS_MUTATION, "createElectricityMeterReadings")
            if utility is Utility.ELECTRICITY
            else (SUBMIT_GAS_READINGS_MUTATION, "createGasMeterReadings")
        )
        variables = {
            "input": {
                "accountNumber": account_number,
                "meterId": meter_id,
                "readingDate": reading_date.isoformat(),
                "readings": [
                    {"registerObisCode": obis, "value": format(value, "f")}
                    for obis, value in readings
                ],
            }
        }
        data, errors = await self.execute(mutation, variables, mutation=True)
        result = data.get(field_name)
        if not isinstance(result, dict):
            first = errors[0] if errors else {}
            raise OctopusApiError(
                str(first.get("message") or "Meter reading was not accepted"), _error_code(first)
            )
        if errors:
            _LOGGER.debug("Meter reading submitted with errors: %s", errors)
        return MeterReadingSubmission.from_api(result)

    async def _get_bills(self, number: str) -> dict[str, Any] | None:
        """Fetch bills with amounts; fall back to interface fields only on API errors."""
        try:
            data, _ = await self.execute(BILLS_QUERY, {"accountNumber": number})
        except OctopusApiError as err:
            _LOGGER.debug("Bills query with amounts failed (%s), retrying without amounts", err)
            return await self._optional("bills", BILLS_QUERY_BASIC, number)
        except OctopusRateLimitError as err:
            _LOGGER.debug("Optional query bills failed for %s: %s", number, err)
            return None
        account = data.get("account")
        return account if isinstance(account, dict) else None

    async def async_get_measurements(
        self,
        property_id: str,
        malo_number: str,
        utility: Utility,
        start: datetime,
        end: datetime,
        *,
        frequency: str = FREQUENCY_HOUR,
        timezone: str = TARIFF_TIMEZONE,
    ) -> list[Measurement]:
        """Fetch interval consumption for one market location (paginated)."""
        filter_key = "electricityFilters" if utility is Utility.ELECTRICITY else "gasFilters"
        variables: dict[str, Any] = {
            "propertyId": property_id,
            "first": MEASUREMENT_PAGE_SIZE,
            "after": None,
            "utilityFilters": [
                {
                    filter_key: {
                        "marketSupplyPointId": malo_number,
                        "readingFrequencyType": frequency,
                    }
                }
            ],
            "startAt": start.isoformat(),
            "endAt": end.isoformat(),
            "timezone": timezone,
        }
        by_interval: dict[tuple[datetime, datetime], Measurement] = {}
        seen_cursors: set[str] = set()
        for _ in range(MAX_MEASUREMENT_PAGES):
            data, _errors = await self.execute(MEASUREMENTS_QUERY, variables)
            items, cursor = parse_measurements(data)
            if cursor is not None and (cursor == variables["after"] or cursor in seen_cursors):
                # The API served a page we already have (cursor did not advance): stop
                # without adding its items a second time.
                break
            for item in items:
                # Defence against overlapping pages: one value per interval.
                by_interval.setdefault((item.start, item.end), item)
            if not cursor:
                break
            seen_cursors.add(cursor)
            variables["after"] = cursor
        return sorted(by_interval.values(), key=lambda m: m.start)
