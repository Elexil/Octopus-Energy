"""Tests for the pure-python Kraken GraphQL client (against a fake aiohttp session)."""

from __future__ import annotations

import base64
from collections.abc import Callable
import copy
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
import json
import time
from typing import Any

import aiohttp
import pytest

from custom_components.octopus_energy_de.api import (
    OctopusApiError,
    OctopusAuthError,
    OctopusConnectionError,
    OctopusGermanyClient,
    OctopusRateLimitError,
    Utility,
)
from custom_components.octopus_energy_de.api.client import (
    DEFAULT_TOKEN_LIFETIME,
    MAX_MEASUREMENT_PAGES,
    _jwt_expiry,
)
from custom_components.octopus_energy_de.api.queries import (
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

from .conftest import ACCOUNT_NUMBER, EMAIL, PASSWORD, load_fixture

TOKEN = load_fixture("login.json")["data"]["obtainKrakenToken"]["token"]


def _jwt(payload: Any) -> str:
    body = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    return f"eyJhbGciOiJIUzI1NiJ9.{body}.sig"


def _login(
    token: str = "tok-1",
    *,
    exp: Any = None,
    refresh: str | None = "refresh-abc",
    refresh_exp: Any = None,
    payload: Any = "default",
) -> dict[str, Any]:
    """Build an obtainKrakenToken response."""
    if payload == "default":
        payload = {"exp": exp if exp is not None else time.time() + 3600}
    result: dict[str, Any] = {"token": token, "payload": payload}
    if refresh is not None:
        result["refreshToken"] = refresh
        result["refreshExpiresIn"] = refresh_exp if refresh_exp is not None else time.time() + 86400
    return {"data": {"obtainKrakenToken": result}}


VIEWER = load_fixture("viewer.json")


@dataclass
class _Canned:
    payload: Any = None
    status: int = 200
    body: str | None = None
    exception: BaseException | None = None
    repeat: bool = False
    callback: Callable[[], Any] | None = None


class _FakeResponse:
    def __init__(self, canned: _Canned) -> None:
        self.status = canned.status
        self._canned = canned

    async def json(self, content_type: str | None = "application/json") -> Any:
        assert content_type is None  # client must accept any content type
        if self._canned.callback is not None:
            return self._canned.callback()
        if self._canned.body is not None:
            return json.loads(self._canned.body)
        return self._canned.payload


class _FakeRequest:
    def __init__(self, canned: _Canned) -> None:
        self._canned = canned

    async def __aenter__(self) -> _FakeResponse:
        if self._canned.exception is not None:
            raise self._canned.exception
        return _FakeResponse(self._canned)

    async def __aexit__(self, *exc: object) -> None:
        return None


@dataclass
class FakeKraken:
    """Minimal stand-in for ``aiohttp.ClientSession`` with queued responses.

    (aioresponses 0.7.9 is incompatible with the installed aiohttp: ``ClientResponse``
    requires ``stream_writer``.)
    """

    queue: list[_Canned] = field(default_factory=list)
    requests: list[dict[str, Any]] = field(default_factory=list)

    def add(self, url: str, **kwargs: Any) -> None:
        assert url == GRAPHQL_URL
        self.queue.append(_Canned(**kwargs))

    def post(
        self,
        url: str,
        *,
        json: dict[str, Any],
        headers: dict[str, str],
        timeout: aiohttp.ClientTimeout,
    ) -> _FakeRequest:
        assert url == GRAPHQL_URL
        assert isinstance(timeout, aiohttp.ClientTimeout)
        assert headers["Content-Type"] == "application/json"
        self.requests.append({"json": copy.deepcopy(json), "headers": dict(headers)})
        if not self.queue:
            raise AssertionError(f"unexpected request: {json['query'][:60]}")
        canned = self.queue[0] if self.queue[0].repeat else self.queue.pop(0)
        return _FakeRequest(canned)


@pytest.fixture
def mocked() -> FakeKraken:
    return FakeKraken()


@pytest.fixture
def client(mocked: FakeKraken) -> OctopusGermanyClient:
    return OctopusGermanyClient(mocked, EMAIL, PASSWORD)  # type: ignore[arg-type]


def _calls(mocked: FakeKraken) -> list[dict[str, Any]]:
    """Return ``{"query", "variables", "auth"}`` of every POST sent, in order."""
    return [
        {
            "query": call["json"]["query"],
            "variables": call["json"]["variables"],
            "auth": call["headers"].get("Authorization"),
        }
        for call in mocked.requests
    ]


def _is_password_login(call: dict[str, Any]) -> bool:
    return call["query"] == LOGIN_MUTATION and call["variables"] == {
        "input": {"email": EMAIL, "password": PASSWORD}
    }


def _is_refresh_login(call: dict[str, Any], refresh: str = "refresh-abc") -> bool:
    return call["query"] == LOGIN_MUTATION and call["variables"] == {
        "input": {"refreshToken": refresh}
    }


# ------------------------------------------------------------------------- login


async def test_login_success_stores_token(client: OctopusGermanyClient, mocked: FakeKraken) -> None:
    mocked.add(GRAPHQL_URL, payload=load_fixture("login.json"))
    mocked.add(GRAPHQL_URL, payload=VIEWER)
    mocked.add(GRAPHQL_URL, payload=VIEWER)

    await client.async_login()
    assert await client.async_get_account_numbers() == [ACCOUNT_NUMBER]
    assert await client.async_get_account_numbers() == [ACCOUNT_NUMBER]

    calls = _calls(mocked)
    assert len(calls) == 3  # token re-used, no second login
    assert _is_password_login(calls[0])
    assert calls[0]["auth"] is None
    assert calls[1]["query"] == VIEWER_ACCOUNTS_QUERY
    assert calls[1]["auth"] == TOKEN  # raw token, no "JWT"/"Bearer" prefix
    assert calls[2]["auth"] == TOKEN
    # expiry and refresh token from the response are stored
    assert client._token == TOKEN
    assert client._token_expires_at == 4102444800
    assert client._refresh_token == "refresh-abc"
    assert client._refresh_expires_at == 4102531200


async def test_execute_logs_in_automatically(
    client: OctopusGermanyClient, mocked: FakeKraken
) -> None:
    mocked.add(GRAPHQL_URL, payload=_login("tok-auto"))
    mocked.add(GRAPHQL_URL, payload=VIEWER)
    data, errors = await client.execute(VIEWER_ACCOUNTS_QUERY)
    assert data == VIEWER["data"]
    assert errors == []
    calls = _calls(mocked)
    assert _is_password_login(calls[0])
    assert calls[1]["auth"] == "tok-auto"
    assert calls[1]["variables"] == {}


async def test_login_payload_as_json_string(
    client: OctopusGermanyClient, mocked: FakeKraken
) -> None:
    exp = time.time() + 7200
    mocked.add(GRAPHQL_URL, payload=_login("tok", payload=json.dumps({"exp": exp})))
    await client.async_login()
    assert client._token_expires_at == pytest.approx(exp)


async def test_login_expiry_from_jwt_when_payload_missing(
    client: OctopusGermanyClient, mocked: FakeKraken
) -> None:
    exp = int(time.time()) + 5000
    mocked.add(GRAPHQL_URL, payload=_login(_jwt({"exp": exp}), payload=None))
    await client.async_login()
    assert client._token_expires_at == exp


async def test_login_expiry_default_when_unknown(
    client: OctopusGermanyClient, mocked: FakeKraken
) -> None:
    mocked.add(GRAPHQL_URL, payload=_login("opaque", payload="not json", refresh=None))
    before = time.time()
    await client.async_login()
    assert before + DEFAULT_TOKEN_LIFETIME <= client._token_expires_at
    assert client._token_expires_at <= time.time() + DEFAULT_TOKEN_LIFETIME
    assert client._refresh_token is None


async def test_login_refresh_expiry_not_numeric(
    client: OctopusGermanyClient, mocked: FakeKraken
) -> None:
    mocked.add(GRAPHQL_URL, payload=_login("tok", refresh_exp="soon"))
    await client.async_login()
    assert client._refresh_token == "refresh-abc"
    assert client._refresh_expires_at == 0


async def test_login_invalid_credentials(client: OctopusGermanyClient, mocked: FakeKraken) -> None:
    mocked.add(GRAPHQL_URL, payload=load_fixture("login_invalid.json"))
    with pytest.raises(OctopusAuthError, match="Invalid data"):
        await client.async_login()


async def test_login_without_token(client: OctopusGermanyClient, mocked: FakeKraken) -> None:
    mocked.add(GRAPHQL_URL, payload={"data": {"obtainKrakenToken": None}})
    with pytest.raises(OctopusAuthError, match="no token"):
        await client.async_login()


async def test_login_rate_limited(client: OctopusGermanyClient, mocked: FakeKraken) -> None:
    mocked.add(GRAPHQL_URL, payload=load_fixture("rate_limited.json"))
    with pytest.raises(OctopusRateLimitError):
        await client.async_login()


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (429, OctopusRateLimitError),
        (401, OctopusAuthError),
        (403, OctopusAuthError),
        (500, OctopusConnectionError),
        (502, OctopusConnectionError),
        (404, OctopusConnectionError),
    ],
)
async def test_login_http_status(
    client: OctopusGermanyClient,
    mocked: FakeKraken,
    status: int,
    error: type[Exception],
) -> None:
    mocked.add(GRAPHQL_URL, status=status, body="error")
    with pytest.raises(error):
        await client.async_login()


@pytest.mark.parametrize(
    "exc",
    [aiohttp.ClientConnectionError("boom"), aiohttp.ServerDisconnectedError(), TimeoutError()],
)
async def test_transport_errors(
    client: OctopusGermanyClient, mocked: FakeKraken, exc: Exception
) -> None:
    mocked.add(GRAPHQL_URL, exception=exc)
    with pytest.raises(OctopusConnectionError):
        await client.async_login()


async def test_invalid_json(client: OctopusGermanyClient, mocked: FakeKraken) -> None:
    mocked.add(GRAPHQL_URL, body="<html>not json</html>")
    with pytest.raises(OctopusConnectionError, match="Invalid JSON"):
        await client.async_login()


async def test_non_object_json(client: OctopusGermanyClient, mocked: FakeKraken) -> None:
    mocked.add(GRAPHQL_URL, payload=[1, 2, 3])
    with pytest.raises(OctopusConnectionError, match="Unexpected response"):
        await client.async_login()


async def test_http_500_on_query(client: OctopusGermanyClient, mocked: FakeKraken) -> None:
    mocked.add(GRAPHQL_URL, payload=_login())
    mocked.add(GRAPHQL_URL, status=500)
    with pytest.raises(OctopusConnectionError, match="HTTP 500"):
        await client.execute(VIEWER_ACCOUNTS_QUERY)


async def test_http_429_on_query(client: OctopusGermanyClient, mocked: FakeKraken) -> None:
    mocked.add(GRAPHQL_URL, payload=_login())
    mocked.add(GRAPHQL_URL, status=429)
    with pytest.raises(OctopusRateLimitError):
        await client.execute(VIEWER_ACCOUNTS_QUERY)


# ------------------------------------------------------------- token handling


async def test_token_expired_reauth_and_single_retry(
    client: OctopusGermanyClient, mocked: FakeKraken
) -> None:
    mocked.add(GRAPHQL_URL, payload=_login("tok-1"))
    mocked.add(GRAPHQL_URL, payload=load_fixture("token_expired.json"))
    mocked.add(GRAPHQL_URL, payload=_login("tok-2", refresh="refresh-2"))
    mocked.add(GRAPHQL_URL, payload=VIEWER)

    assert await client.async_get_account_numbers() == [ACCOUNT_NUMBER]
    calls = _calls(mocked)
    assert len(calls) == 4
    assert _is_password_login(calls[0])
    assert calls[1]["auth"] == "tok-1"
    assert _is_refresh_login(calls[2])  # stored refresh token is used first
    assert calls[3]["auth"] == "tok-2"
    assert calls[3]["query"] == VIEWER_ACCOUNTS_QUERY


async def test_token_expired_twice_raises_auth_error(
    client: OctopusGermanyClient, mocked: FakeKraken
) -> None:
    mocked.add(GRAPHQL_URL, payload=_login("tok-1"))
    mocked.add(GRAPHQL_URL, payload=load_fixture("token_expired.json"))
    mocked.add(GRAPHQL_URL, payload=_login("tok-2"))
    mocked.add(GRAPHQL_URL, payload=load_fixture("token_expired.json"))
    mocked.add(GRAPHQL_URL, payload=VIEWER)  # must never be requested

    with pytest.raises(OctopusAuthError):
        await client.async_get_account_numbers()
    assert len(_calls(mocked)) == 4  # exactly one retry


async def test_http_401_on_query_retries_once(
    client: OctopusGermanyClient, mocked: FakeKraken
) -> None:
    mocked.add(GRAPHQL_URL, payload=_login("tok-1"))
    mocked.add(GRAPHQL_URL, status=401)
    mocked.add(GRAPHQL_URL, payload=_login("tok-2"))
    mocked.add(GRAPHQL_URL, payload=VIEWER)
    assert await client.async_get_account_numbers() == [ACCOUNT_NUMBER]
    calls = _calls(mocked)
    assert len(calls) == 4
    assert calls[3]["auth"] == "tok-2"


async def test_http_401_twice_raises(client: OctopusGermanyClient, mocked: FakeKraken) -> None:
    mocked.add(GRAPHQL_URL, payload=_login("tok-1"))
    mocked.add(GRAPHQL_URL, status=401)
    mocked.add(GRAPHQL_URL, payload=_login("tok-2"))
    mocked.add(GRAPHQL_URL, status=403)
    with pytest.raises(OctopusAuthError):
        await client.async_get_account_numbers()
    assert len(_calls(mocked)) == 4


async def test_refresh_token_used_near_expiry(
    client: OctopusGermanyClient, mocked: FakeKraken
) -> None:
    # token expires within the refresh margin -> refresh before the next query
    mocked.add(GRAPHQL_URL, payload=_login("tok-1", exp=time.time() + 60))
    mocked.add(GRAPHQL_URL, payload=_login("tok-2", exp=time.time() + 3600, refresh=None))
    mocked.add(GRAPHQL_URL, payload=VIEWER)

    await client.async_login()
    await client.async_get_account_numbers()
    calls = _calls(mocked)
    assert len(calls) == 3
    assert _is_password_login(calls[0])
    assert _is_refresh_login(calls[1])
    assert calls[2]["auth"] == "tok-2"
    # refresh response without a refresh token keeps the old one
    assert client._refresh_token == "refresh-abc"


async def test_refresh_rejected_falls_back_to_password(
    client: OctopusGermanyClient, mocked: FakeKraken
) -> None:
    mocked.add(GRAPHQL_URL, payload=_login("tok-1", exp=time.time() + 10))
    mocked.add(GRAPHQL_URL, payload=load_fixture("login_invalid.json"))
    mocked.add(GRAPHQL_URL, payload=_login("tok-3", refresh=None))
    mocked.add(GRAPHQL_URL, payload=VIEWER)

    await client.async_login()
    assert await client.async_get_account_numbers() == [ACCOUNT_NUMBER]
    calls = _calls(mocked)
    assert len(calls) == 4
    assert _is_refresh_login(calls[1])
    assert _is_password_login(calls[2])
    assert calls[3]["auth"] == "tok-3"
    assert client._refresh_token is None


async def test_refresh_token_expired_uses_password(
    client: OctopusGermanyClient, mocked: FakeKraken
) -> None:
    mocked.add(
        GRAPHQL_URL,
        payload=_login("tok-1", exp=time.time() + 10, refresh_exp=time.time() - 1),
    )
    mocked.add(GRAPHQL_URL, payload=_login("tok-2"))
    mocked.add(GRAPHQL_URL, payload=VIEWER)
    await client.async_login()
    await client.async_get_account_numbers()
    calls = _calls(mocked)
    assert len(calls) == 3
    assert _is_password_login(calls[1])


async def test_refresh_without_expiry_is_used(
    client: OctopusGermanyClient, mocked: FakeKraken
) -> None:
    """A refresh token without known expiry (0) is still tried."""
    mocked.add(GRAPHQL_URL, payload=_login("tok-1", exp=time.time() + 10, refresh_exp="x"))
    mocked.add(GRAPHQL_URL, payload=_login("tok-2"))
    mocked.add(GRAPHQL_URL, payload=VIEWER)
    await client.async_login()
    await client.async_get_account_numbers()
    assert _is_refresh_login(_calls(mocked)[1])


async def test_password_relogin_fails(client: OctopusGermanyClient, mocked: FakeKraken) -> None:
    mocked.add(GRAPHQL_URL, payload=_login("tok-1", exp=time.time() + 10, refresh=None))
    mocked.add(GRAPHQL_URL, payload=load_fixture("login_invalid.json"))
    await client.async_login()
    with pytest.raises(OctopusAuthError):
        await client.async_get_account_numbers()


# ------------------------------------------------------------------- execute


async def test_rate_limited_query(client: OctopusGermanyClient, mocked: FakeKraken) -> None:
    mocked.add(GRAPHQL_URL, payload=_login())
    mocked.add(GRAPHQL_URL, payload=load_fixture("rate_limited.json"))
    with pytest.raises(OctopusRateLimitError):
        await client.execute(VIEWER_ACCOUNTS_QUERY)
    assert len(_calls(mocked)) == 2  # no retry on rate limit


async def test_partial_errors_tolerated(client: OctopusGermanyClient, mocked: FakeKraken) -> None:
    error = {"message": "field failed", "extensions": {"errorCode": "KT-CT-3956"}}
    mocked.add(GRAPHQL_URL, payload=_login())
    mocked.add(
        GRAPHQL_URL,
        payload={
            "data": {"viewer": {"accounts": [{"number": "A-1"}]}, "x": None},
            "errors": [error],
        },
    )
    data, errors = await client.execute(VIEWER_ACCOUNTS_QUERY, {"a": 1})
    assert data["viewer"] == {"accounts": [{"number": "A-1"}]}
    assert errors == [error]
    assert _calls(mocked)[1]["variables"] == {"a": 1}


async def test_no_data_raises_api_error(client: OctopusGermanyClient, mocked: FakeKraken) -> None:
    mocked.add(GRAPHQL_URL, payload=_login())
    mocked.add(GRAPHQL_URL, payload=load_fixture("partial_error.json"))
    with pytest.raises(OctopusApiError) as err:
        await client.execute(ACCOUNT_QUERY, {"accountNumber": ACCOUNT_NUMBER})
    assert err.value.code == "KT-CT-3956"
    assert str(err.value) == "KT-CT-3956: Temporary error occurred."


@pytest.mark.parametrize("body", [{"data": None}, {}, {"data": "x"}, {"data": {"a": None}}])
async def test_empty_data_raises_api_error(
    client: OctopusGermanyClient, mocked: FakeKraken, body: dict[str, Any]
) -> None:
    mocked.add(GRAPHQL_URL, payload=_login())
    mocked.add(GRAPHQL_URL, payload=body)
    with pytest.raises(OctopusApiError) as err:
        await client.execute(VIEWER_ACCOUNTS_QUERY)
    assert err.value.code is None
    assert str(err.value) == "No data returned"


async def test_error_without_extensions(client: OctopusGermanyClient, mocked: FakeKraken) -> None:
    mocked.add(GRAPHQL_URL, payload=_login())
    mocked.add(
        GRAPHQL_URL,
        payload={"data": None, "errors": [{"message": "odd"}, "not-a-dict"]},
    )
    with pytest.raises(OctopusApiError) as err:
        await client.execute(VIEWER_ACCOUNTS_QUERY)
    assert err.value.code is None
    assert str(err.value) == "odd"


async def test_account_numbers_filters_invalid(
    client: OctopusGermanyClient, mocked: FakeKraken
) -> None:
    mocked.add(GRAPHQL_URL, payload=_login())
    mocked.add(
        GRAPHQL_URL,
        payload={
            "data": {
                "viewer": {"accounts": [{"number": "A-1"}, {"number": None}, "x", {"number": 7}]}
            }
        },
    )
    assert await client.async_get_account_numbers() == ["A-1", "7"]


async def test_account_numbers_empty_viewer(
    client: OctopusGermanyClient, mocked: FakeKraken
) -> None:
    mocked.add(GRAPHQL_URL, payload=_login())
    mocked.add(GRAPHQL_URL, payload={"data": {"viewer": {"accounts": None}}})
    assert await client.async_get_account_numbers() == []


# ------------------------------------------------------------------- account


_VALIDATION_ERROR = {
    "errors": [
        {
            "message": 'Cannot query field "grossAmount" on type "PreKrakenBillType".',
            "extensions": {"errorCode": "KT-CT-1000"},
        }
    ]
}


async def test_get_account_combines_queries(
    client: OctopusGermanyClient, mocked: FakeKraken
) -> None:
    mocked.add(GRAPHQL_URL, payload=_login())
    mocked.add(GRAPHQL_URL, payload=load_fixture("account.json"))
    mocked.add(GRAPHQL_URL, payload=load_fixture("forecast.json"))
    mocked.add(GRAPHQL_URL, payload=load_fixture("payment_schedules.json"))
    mocked.add(GRAPHQL_URL, payload=load_fixture("bills.json"))
    mocked.add(GRAPHQL_URL, payload=load_fixture("meter_readings_electricity.json"))
    mocked.add(GRAPHQL_URL, payload=load_fixture("meter_readings_gas.json"))

    account = await client.async_get_account(ACCOUNT_NUMBER, date(2026, 11, 28))

    calls = _calls(mocked)
    assert [c["query"] for c in calls[1:]] == [
        ACCOUNT_QUERY,
        RATE_FORECAST_QUERY,
        PAYMENT_SCHEDULES_QUERY,
        BILLS_QUERY,
        ELECTRICITY_METER_READINGS_QUERY,
        GAS_METER_READINGS_QUERY,
    ]
    assert all(c["variables"] == {"accountNumber": ACCOUNT_NUMBER} for c in calls[1:5])
    assert calls[5]["variables"] == {"accountNumber": ACCOUNT_NUMBER, "meterId": "m1"}
    assert calls[6]["variables"] == {"accountNumber": ACCOUNT_NUMBER, "meterId": "m2"}
    assert account.number == ACCOUNT_NUMBER
    assert len(account.market_locations) == 2
    electricity = account.market_locations[0]
    assert len(electricity.agreements[0].forecast) == 48
    assert len(account.payment_schedules) == 2
    assert len(account.bills) == 2
    assert account.balance_eur is not None
    (elec_reading,) = electricity.meters[0].readings
    assert elec_reading.value == Decimal("12345.6")  # newest, although not first
    assert elec_reading.unit == "kWh"
    (gas_reading,) = account.market_locations[1].meters[0].readings
    assert gas_reading.value == Decimal("4321.123")
    assert gas_reading.unit == "m³"
    assert gas_reading.register_type is None


async def test_get_account_optional_failures_ignored(
    client: OctopusGermanyClient, mocked: FakeKraken
) -> None:
    mocked.add(GRAPHQL_URL, payload=_login())
    mocked.add(GRAPHQL_URL, payload=load_fixture("account.json"))
    mocked.add(GRAPHQL_URL, payload=load_fixture("rate_limited.json"))  # forecast
    mocked.add(GRAPHQL_URL, payload=load_fixture("partial_error.json"))  # schedules
    mocked.add(GRAPHQL_URL, payload={"data": {"account": "bogus", "x": 1}})  # bills
    mocked.add(GRAPHQL_URL, payload=_VALIDATION_ERROR)  # electricity readings
    mocked.add(GRAPHQL_URL, payload=load_fixture("rate_limited.json"))  # gas readings

    account = await client.async_get_account(ACCOUNT_NUMBER)

    assert len(_calls(mocked)) == 7
    assert all(meter.readings == [] for m in account.market_locations for meter in m.meters)
    assert account.market_locations[0].agreements[0].forecast == []
    assert account.payment_schedules == []
    assert account.bills == []
    assert account.balance_eur is not None


async def test_get_account_without_electricity_skips_forecast(
    client: OctopusGermanyClient, mocked: FakeKraken
) -> None:
    account_json = load_fixture("account.json")
    account_json["data"]["account"]["allProperties"][0]["electricityMalos"] = []
    mocked.add(GRAPHQL_URL, payload=_login())
    mocked.add(GRAPHQL_URL, payload=account_json)
    mocked.add(GRAPHQL_URL, payload=load_fixture("payment_schedules.json"))
    mocked.add(GRAPHQL_URL, payload=load_fixture("bills.json"))
    mocked.add(GRAPHQL_URL, payload=load_fixture("meter_readings_gas.json"))

    account = await client.async_get_account(ACCOUNT_NUMBER)

    queries = [c["query"] for c in _calls(mocked)]
    assert RATE_FORECAST_QUERY not in queries
    assert queries[1:] == [
        ACCOUNT_QUERY,
        PAYMENT_SCHEDULES_QUERY,
        BILLS_QUERY,
        GAS_METER_READINGS_QUERY,
    ]
    assert [m.utility for m in account.market_locations] == [Utility.GAS]


async def test_get_account_bills_invoice_and_period_based(
    client: OctopusGermanyClient, mocked: FakeKraken
) -> None:
    account_json = load_fixture("account.json")
    account_json["data"]["account"]["allProperties"][0]["electricityMalos"] = []
    mocked.add(GRAPHQL_URL, payload=_login())
    mocked.add(GRAPHQL_URL, payload=account_json)
    mocked.add(GRAPHQL_URL, payload=load_fixture("payment_schedules.json"))
    mocked.add(GRAPHQL_URL, payload=load_fixture("bills_mixed.json"))
    mocked.add(GRAPHQL_URL, payload=load_fixture("meter_readings_gas.json"))

    account = await client.async_get_account(ACCOUNT_NUMBER)

    latest = account.latest_bill
    assert latest is not None
    assert latest.type_name == "PeriodBasedDocumentType"
    assert float(latest.total_gross_eur or 0) == 1234.56
    assert {b.id: b.total_gross_eur is not None for b in account.bills} == {
        "inv1": True,
        "pbd1": True,
        "pk1": True,
        "cb1": False,
    }


async def test_get_account_bills_fallback_to_basic_query(
    client: OctopusGermanyClient, mocked: FakeKraken, caplog: pytest.LogCaptureFixture
) -> None:
    account_json = load_fixture("account.json")
    account_json["data"]["account"]["allProperties"][0]["electricityMalos"] = []
    basic = load_fixture("bills.json")
    for edge in basic["data"]["account"]["bills"]["edges"]:
        node = edge["node"]
        for key in ("paymentDueDate", "closingBalance", "totalCharges"):
            node.pop(key)
    mocked.add(GRAPHQL_URL, payload=_login())
    mocked.add(GRAPHQL_URL, payload=account_json)
    mocked.add(GRAPHQL_URL, payload=load_fixture("payment_schedules.json"))
    mocked.add(GRAPHQL_URL, payload=_VALIDATION_ERROR)
    mocked.add(GRAPHQL_URL, payload=basic)
    mocked.add(GRAPHQL_URL, payload=load_fixture("meter_readings_gas.json"))

    with caplog.at_level("DEBUG", logger="custom_components.octopus_energy_de.api.client"):
        account = await client.async_get_account(ACCOUNT_NUMBER)

    queries = [c["query"] for c in _calls(mocked)]
    assert queries[-3:-1] == [BILLS_QUERY, BILLS_QUERY_BASIC]
    latest = account.latest_bill
    assert latest is not None
    assert latest.issued_date == date(2026, 1, 10)
    assert latest.total_gross_eur is None
    assert "retrying without amounts" in caplog.text


async def test_get_account_bills_fallback_also_fails(
    client: OctopusGermanyClient, mocked: FakeKraken
) -> None:
    account_json = load_fixture("account.json")
    account_json["data"]["account"]["allProperties"][0]["electricityMalos"] = []
    mocked.add(GRAPHQL_URL, payload=_login())
    mocked.add(GRAPHQL_URL, payload=account_json)
    mocked.add(GRAPHQL_URL, payload=load_fixture("payment_schedules.json"))
    mocked.add(GRAPHQL_URL, payload=_VALIDATION_ERROR)
    mocked.add(GRAPHQL_URL, payload=_VALIDATION_ERROR)
    mocked.add(GRAPHQL_URL, payload=load_fixture("meter_readings_gas.json"))

    account = await client.async_get_account(ACCOUNT_NUMBER)

    assert account.bills == []
    assert len(_calls(mocked)) == 6


async def test_get_account_bills_rate_limited_no_fallback(
    client: OctopusGermanyClient, mocked: FakeKraken
) -> None:
    account_json = load_fixture("account.json")
    account_json["data"]["account"]["allProperties"][0]["electricityMalos"] = []
    mocked.add(GRAPHQL_URL, payload=_login())
    mocked.add(GRAPHQL_URL, payload=account_json)
    mocked.add(GRAPHQL_URL, payload=load_fixture("payment_schedules.json"))
    mocked.add(GRAPHQL_URL, payload=load_fixture("rate_limited.json"))
    mocked.add(GRAPHQL_URL, payload=load_fixture("meter_readings_gas.json"))

    account = await client.async_get_account(ACCOUNT_NUMBER)

    assert account.bills == []
    assert _calls(mocked)[-2]["query"] == BILLS_QUERY


async def test_get_account_not_found(client: OctopusGermanyClient, mocked: FakeKraken) -> None:
    mocked.add(GRAPHQL_URL, payload=_login())
    mocked.add(GRAPHQL_URL, payload={"data": {"account": None, "viewer": {}}})
    with pytest.raises(OctopusApiError, match="not found"):
        await client.async_get_account(ACCOUNT_NUMBER)


async def test_get_account_main_query_error_propagates(
    client: OctopusGermanyClient, mocked: FakeKraken
) -> None:
    mocked.add(GRAPHQL_URL, payload=_login())
    mocked.add(GRAPHQL_URL, payload=load_fixture("rate_limited.json"))
    with pytest.raises(OctopusRateLimitError):
        await client.async_get_account(ACCOUNT_NUMBER)


# -------------------------------------------------------------- measurements

START = datetime(2026, 11, 26, 23, 0, tzinfo=UTC)
END = datetime(2026, 11, 28, 9, 30, tzinfo=UTC)


async def test_measurements_paginated(client: OctopusGermanyClient, mocked: FakeKraken) -> None:
    mocked.add(GRAPHQL_URL, payload=_login())
    mocked.add(GRAPHQL_URL, payload=load_fixture("measurements_page1.json"))
    mocked.add(GRAPHQL_URL, payload=load_fixture("measurements_page2.json"))

    items = await client.async_get_measurements(
        "98765", "51234567890", Utility.ELECTRICITY, START, END
    )

    calls = _calls(mocked)
    assert len(calls) == 3
    first, second = calls[1]["variables"], calls[2]["variables"]
    assert calls[1]["query"] == MEASUREMENTS_QUERY
    assert first["after"] is None
    assert second["after"] == "c1"
    assert first["propertyId"] == "98765"
    assert first["utilityFilters"] == [
        {
            "electricityFilters": {
                "marketSupplyPointId": "51234567890",
                "readingFrequencyType": "HOUR_INTERVAL",
            }
        }
    ]
    assert first["startAt"] == START.isoformat()
    assert first["endAt"] == END.isoformat()
    assert first["timezone"] == "Europe/Berlin"
    assert len(items) == 8
    assert [m.start for m in items] == sorted(m.start for m in items)
    assert items[0].start == START


async def test_measurements_gas_filters_and_sorting(
    client: OctopusGermanyClient, mocked: FakeKraken
) -> None:
    page = load_fixture("measurements_page1.json")
    page["data"]["property"]["measurements"]["pageInfo"] = {"hasNextPage": False}
    page["data"]["property"]["measurements"]["edges"].reverse()
    mocked.add(GRAPHQL_URL, payload=_login())
    mocked.add(GRAPHQL_URL, payload=page)

    items = await client.async_get_measurements(
        "98765",
        "59876543210",
        Utility.GAS,
        START,
        END,
        frequency="DAY_INTERVAL",
        timezone="UTC",
    )
    variables = _calls(mocked)[1]["variables"]
    assert variables["utilityFilters"] == [
        {
            "gasFilters": {
                "marketSupplyPointId": "59876543210",
                "readingFrequencyType": "DAY_INTERVAL",
            }
        }
    ]
    assert variables["timezone"] == "UTC"
    assert [m.start for m in items] == sorted(m.start for m in items)


async def test_measurements_stop_on_repeated_cursor(
    client: OctopusGermanyClient, mocked: FakeKraken
) -> None:
    mocked.add(GRAPHQL_URL, payload=_login())
    mocked.add(GRAPHQL_URL, payload=load_fixture("measurements_page1.json"), repeat=True)
    items = await client.async_get_measurements(
        "98765", "51234567890", Utility.ELECTRICITY, START, END
    )
    calls = _calls(mocked)
    assert len(calls) == 3  # login + page(after=None) + page(after=c1) -> c1 again, stop
    assert calls[2]["variables"]["after"] == "c1"
    assert items


async def test_measurements_repeated_cursor_no_duplicates(
    client: OctopusGermanyClient, mocked: FakeKraken
) -> None:
    from custom_components.octopus_energy_de.coordinator import hourly_buckets

    mocked.add(GRAPHQL_URL, payload=_login())
    mocked.add(GRAPHQL_URL, payload=load_fixture("measurements_page1.json"), repeat=True)
    items = await client.async_get_measurements(
        "98765", "51234567890", Utility.ELECTRICITY, START, END
    )
    assert len({m.start for m in items}) == len(items) == 4
    assert [float(h.value) for h in hourly_buckets(items)] == [0.5]


async def test_measurements_overlapping_pages_deduplicated(
    client: OctopusGermanyClient, mocked: FakeKraken
) -> None:
    first = load_fixture("measurements_page1.json")
    first["data"]["property"]["measurements"]["pageInfo"] = {
        "hasNextPage": True,
        "endCursor": "c1",
    }
    # second page has a new cursor but re-sends the same intervals
    second = copy.deepcopy(first)
    second["data"]["property"]["measurements"]["pageInfo"] = {
        "hasNextPage": False,
        "endCursor": "c2",
    }
    mocked.add(GRAPHQL_URL, payload=_login())
    mocked.add(GRAPHQL_URL, payload=first)
    mocked.add(GRAPHQL_URL, payload=second)
    items = await client.async_get_measurements(
        "98765", "51234567890", Utility.ELECTRICITY, START, END
    )
    assert len(_calls(mocked)) == 3
    assert len(items) == 4
    assert [m.start for m in items] == sorted(m.start for m in items)


async def test_measurements_cursor_cycle_stops(
    client: OctopusGermanyClient, mocked: FakeKraken
) -> None:
    pages = []
    for cursor in ("c1", "c2", "c1"):
        page = load_fixture("measurements_page1.json")
        page["data"]["property"]["measurements"]["pageInfo"] = {
            "hasNextPage": True,
            "endCursor": cursor,
        }
        pages.append(page)
    mocked.add(GRAPHQL_URL, payload=_login())
    for page in pages:
        mocked.add(GRAPHQL_URL, payload=page)
    items = await client.async_get_measurements(
        "98765", "51234567890", Utility.ELECTRICITY, START, END
    )
    assert len(_calls(mocked)) == 4  # login + 3 pages, then the cycle is detected
    assert len(items) == 4


async def test_measurements_stop_on_missing_cursor(
    client: OctopusGermanyClient, mocked: FakeKraken
) -> None:
    page = load_fixture("measurements_page1.json")
    page["data"]["property"]["measurements"]["pageInfo"] = {
        "hasNextPage": True,
        "endCursor": None,
    }
    mocked.add(GRAPHQL_URL, payload=_login())
    mocked.add(GRAPHQL_URL, payload=page)
    items = await client.async_get_measurements(
        "98765", "51234567890", Utility.ELECTRICITY, START, END
    )
    assert len(_calls(mocked)) == 2
    assert len(items) == 4


async def test_measurements_page_limit(client: OctopusGermanyClient, mocked: FakeKraken) -> None:
    counter = {"n": 0}

    def _page() -> dict[str, Any]:
        counter["n"] += 1
        return {
            "data": {
                "property": {
                    "measurements": {
                        "pageInfo": {"hasNextPage": True, "endCursor": f"c{counter['n']}"},
                        "edges": [],
                    }
                }
            }
        }

    mocked.add(GRAPHQL_URL, payload=_login())
    mocked.add(GRAPHQL_URL, callback=_page, repeat=True)
    items = await client.async_get_measurements(
        "98765", "51234567890", Utility.ELECTRICITY, START, END
    )
    assert items == []
    assert counter["n"] == MAX_MEASUREMENT_PAGES


# ---------------------------------------------------------------- helpers


@pytest.mark.parametrize(
    ("token", "expected"),
    [
        (_jwt({"exp": 1700000000}), 1700000000.0),
        (_jwt({"exp": 1700000000.5}), 1700000000.5),
        (_jwt({"exp": "1700000000"}), None),
        (_jwt({"sub": "x"}), None),
        (_jwt([1, 2]), None),
        ("no-dots", None),
        ("a.!!!notbase64!!!.c", None),
        ("a." + base64.urlsafe_b64encode(b"not json").decode() + ".c", None),
        ("a.äöü.c", None),
    ],
)
def test_jwt_expiry(token: str, expected: float | None) -> None:
    assert _jwt_expiry(token) == expected


def test_api_error_message() -> None:
    assert str(OctopusApiError("msg")) == "msg"
    assert OctopusApiError("msg").code is None
    err = OctopusApiError("msg", "KT-CT-1")
    assert str(err) == "KT-CT-1: msg"
    assert err.code == "KT-CT-1"


# ------------------------------------------------------------- meter readings


async def test_get_account_meter_without_id_skips_readings(
    client: OctopusGermanyClient, mocked: FakeKraken
) -> None:
    account_json = load_fixture("account.json")
    props = account_json["data"]["account"]["allProperties"][0]
    props["electricityMalos"] = []
    props["gasMalos"][0]["meters"][0]["id"] = None
    mocked.add(GRAPHQL_URL, payload=_login())
    mocked.add(GRAPHQL_URL, payload=account_json)
    mocked.add(GRAPHQL_URL, payload=load_fixture("payment_schedules.json"))
    mocked.add(GRAPHQL_URL, payload=load_fixture("bills.json"))

    account = await client.async_get_account(ACCOUNT_NUMBER)

    assert GAS_METER_READINGS_QUERY not in [c["query"] for c in _calls(mocked)]
    assert account.market_locations[0].meters[0].readings == []


def _submission(field_name: str = "createElectricityMeterReadings") -> dict[str, Any]:
    return {"data": {field_name: {"readingDate": "2026-11-28", "numberOfReadingsCreated": 1}}}


def _kraken_error(code: str, message: str = "Invalid data.") -> dict[str, Any]:
    return {"data": None, "errors": [{"message": message, "extensions": {"errorCode": code}}]}


async def _submit(client: OctopusGermanyClient, utility: Utility = Utility.ELECTRICITY) -> Any:
    return await client.async_submit_meter_reading(
        ACCOUNT_NUMBER, "m1", utility, date(2026, 11, 28), [("1-1:1.8.0", Decimal("12400.50"))]
    )


@pytest.mark.parametrize(
    ("utility", "mutation", "field_name"),
    [
        (
            Utility.ELECTRICITY,
            SUBMIT_ELECTRICITY_READINGS_MUTATION,
            "createElectricityMeterReadings",
        ),
        (Utility.GAS, SUBMIT_GAS_READINGS_MUTATION, "createGasMeterReadings"),
    ],
)
async def test_submit_meter_reading(
    client: OctopusGermanyClient,
    mocked: FakeKraken,
    utility: Utility,
    mutation: str,
    field_name: str,
) -> None:
    mocked.add(GRAPHQL_URL, payload=_login())
    mocked.add(GRAPHQL_URL, payload=_submission(field_name))

    result = await _submit(client, utility)

    assert result.reading_date == date(2026, 11, 28)
    assert result.number_of_readings_created == 1
    call = _calls(mocked)[1]
    assert call["query"] == mutation
    assert call["variables"] == {
        "input": {
            "accountNumber": ACCOUNT_NUMBER,
            "meterId": "m1",
            "readingDate": "2026-11-28",
            "readings": [{"registerObisCode": "1-1:1.8.0", "value": "12400.50"}],
        }
    }


async def test_submit_value_never_in_exponent_notation(
    client: OctopusGermanyClient, mocked: FakeKraken
) -> None:
    mocked.add(GRAPHQL_URL, payload=_login())
    mocked.add(GRAPHQL_URL, payload=_submission())
    await client.async_submit_meter_reading(
        ACCOUNT_NUMBER, "m1", Utility.ELECTRICITY, date(2026, 11, 28), [("1.8.0", Decimal("1E+4"))]
    )
    reading = _calls(mocked)[1]["variables"]["input"]["readings"][0]
    assert reading["value"] == "10000"


@pytest.mark.parametrize("code", ["KT-DE-6411", "KT-DE-6412", "KT-DE-6413", "KT-DE-6414"])
async def test_submit_api_error_not_retried(
    client: OctopusGermanyClient, mocked: FakeKraken, code: str
) -> None:
    mocked.add(GRAPHQL_URL, payload=_login())
    mocked.add(GRAPHQL_URL, payload=_kraken_error(code))
    with pytest.raises(OctopusApiError) as exc:
        await _submit(client)
    assert exc.value.code == code
    assert len(_calls(mocked)) == 2  # no second submission


@pytest.mark.parametrize(
    ("canned", "error"),
    [
        ({"payload": load_fixture("rate_limited.json")}, OctopusRateLimitError),
        ({"status": 500}, OctopusConnectionError),
        ({"exception": TimeoutError()}, OctopusConnectionError),
    ],
)
async def test_submit_other_failures_not_retried(
    client: OctopusGermanyClient,
    mocked: FakeKraken,
    canned: dict[str, Any],
    error: type[Exception],
) -> None:
    mocked.add(GRAPHQL_URL, payload=_login())
    mocked.add(GRAPHQL_URL, **canned)
    with pytest.raises(error):
        await _submit(client)
    assert len(_calls(mocked)) == 2


async def test_submit_retried_once_after_token_expiry(
    client: OctopusGermanyClient, mocked: FakeKraken
) -> None:
    mocked.add(GRAPHQL_URL, payload=_login("tok-1"))
    mocked.add(GRAPHQL_URL, payload=load_fixture("token_expired.json"))
    mocked.add(GRAPHQL_URL, payload=_login("tok-2"))
    mocked.add(GRAPHQL_URL, payload=_submission())

    result = await _submit(client)

    assert result.number_of_readings_created == 1
    calls = _calls(mocked)
    assert [c["query"] for c in calls].count(SUBMIT_ELECTRICITY_READINGS_MUTATION) == 2
    assert calls[3]["auth"] == "tok-2"


async def test_submit_token_expired_twice_raises(
    client: OctopusGermanyClient, mocked: FakeKraken
) -> None:
    mocked.add(GRAPHQL_URL, payload=_login("tok-1"))
    mocked.add(GRAPHQL_URL, payload=load_fixture("token_expired.json"))
    mocked.add(GRAPHQL_URL, payload=_login("tok-2"))
    mocked.add(GRAPHQL_URL, payload=load_fixture("token_expired.json"))
    with pytest.raises(OctopusAuthError):
        await _submit(client)
    assert len(_calls(mocked)) == 4


async def test_submit_auth_error_with_data_not_retried(
    client: OctopusGermanyClient, mocked: FakeKraken
) -> None:
    """If the mutation returned a result, it was written: never send it again."""
    payload = _submission()
    payload["errors"] = load_fixture("token_expired.json")["errors"]
    mocked.add(GRAPHQL_URL, payload=_login())
    mocked.add(GRAPHQL_URL, payload=payload)

    result = await _submit(client)

    assert result.number_of_readings_created == 1
    assert len(_calls(mocked)) == 2


async def test_submit_without_result_raises(
    client: OctopusGermanyClient, mocked: FakeKraken
) -> None:
    mocked.add(GRAPHQL_URL, payload=_login())
    mocked.add(GRAPHQL_URL, payload={"data": {"createElectricityMeterReadings": None}})
    with pytest.raises(OctopusApiError, match="No data returned"):
        await _submit(client)


async def test_submit_result_under_other_key_raises(
    client: OctopusGermanyClient, mocked: FakeKraken
) -> None:
    mocked.add(GRAPHQL_URL, payload=_login())
    mocked.add(
        GRAPHQL_URL,
        payload={
            "data": {"createElectricityMeterReadings": None, "other": 1},
            "errors": [
                {
                    "message": "Meter reading submission failed.",
                    "extensions": {"errorCode": "KT-DE-6412"},
                }
            ],
        },
    )
    with pytest.raises(OctopusApiError) as exc:
        await _submit(client)
    assert exc.value.code == "KT-DE-6412"


async def test_submit_result_under_other_key_without_errors(
    client: OctopusGermanyClient, mocked: FakeKraken
) -> None:
    mocked.add(GRAPHQL_URL, payload=_login())
    mocked.add(GRAPHQL_URL, payload={"data": {"createElectricityMeterReadings": None, "x": 1}})
    with pytest.raises(OctopusApiError, match="not accepted"):
        await _submit(client)


async def test_submit_partial_errors_tolerated(
    client: OctopusGermanyClient, mocked: FakeKraken
) -> None:
    payload = _submission()
    payload["errors"] = [{"message": "warning", "extensions": {"errorCode": "KT-XX-1"}}]
    mocked.add(GRAPHQL_URL, payload=_login())
    mocked.add(GRAPHQL_URL, payload=payload)
    result = await _submit(client)
    assert result.reading_date == date(2026, 11, 28)
