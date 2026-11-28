"""Probe the Octopus Energy Germany API with your own login and save anonymised responses.

Runs every GraphQL document the integration uses, raw, and stores the (anonymised)
responses in ``probe_output/``. These files let the developers verify unconfirmed fields
(payment schedules, bills, gas measurements) and build realistic test fixtures.

Requirements: Python >= 3.11 and ``pip install aiohttp``. Home Assistant is NOT needed.

    python scripts/probe_api.py              # asks for e-mail and password
    python scripts/probe_api.py --introspect # additionally tries to download the full schema

Nothing is sent anywhere except to api.oeg-kraken.energy. Review the files in
``probe_output/`` before sharing them: names, numbers, addresses, IDs and tokens are
replaced, amounts and dates are kept.
"""

from __future__ import annotations

import argparse
import asyncio
from datetime import UTC, datetime, timedelta
import getpass
import json
from pathlib import Path
import re
import sys
from typing import Any

import aiohttp

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "custom_components" / "octopus_energy_de"))

from api import OctopusGermanyClient, queries  # noqa: E402

OUT = ROOT / "probe_output"
SENSITIVE_KEYS = {
    "number": "NUMBER",
    "maloNumber": "MALO",
    "meloNumber": "MELO",
    "marketSupplyPointId": "MALO",
    "address": "ADDRESS",
    "id": "ID",
    "token": "TOKEN",
    "refreshToken": "TOKEN",
    "payload": "PAYLOAD",
    "endCursor": "CURSOR",
    "after": "CURSOR",
    "propertyId": "ID",
    "accountNumber": "NUMBER",
    "email": "EMAIL",
    "password": "PASSWORD",
    "submitMeterReadingUrl": "URL",
}
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")

INTROSPECTION = """
query Introspection {
  __schema {
    queryType { name }
    mutationType { name }
    types {
      kind name description
      fields(includeDeprecated: true) {
        name description
        args { name description type { ...TypeRef } defaultValue }
        type { ...TypeRef }
      }
      inputFields { name description type { ...TypeRef } defaultValue }
      enumValues(includeDeprecated: true) { name description }
      possibleTypes { name }
    }
  }
}
fragment TypeRef on __Type {
  kind name
  ofType { kind name ofType { kind name ofType { kind name ofType { kind name } } } }
}
"""


class Anonymiser:
    """Replace sensitive values consistently (same input -> same placeholder)."""

    def __init__(self) -> None:
        """Initialise the mapping."""
        self._map: dict[str, str] = {}

    def _token(self, kind: str, value: Any) -> str:
        key = f"{kind}:{value}"
        if key not in self._map:
            self._map[key] = f"<{kind}_{sum(k.startswith(kind) for k in self._map) + 1}>"
        return self._map[key]

    def __call__(self, node: Any, key: str | None = None) -> Any:
        """Return an anonymised copy of ``node``."""
        if isinstance(node, dict):
            return {k: self(v, k) for k, v in node.items()}
        if isinstance(node, list):
            return [self(v, key) for v in node]
        if key in SENSITIVE_KEYS and node not in (None, "", [], {}):
            return self._token(SENSITIVE_KEYS[key], node)
        if isinstance(node, str):
            return EMAIL_RE.sub("<EMAIL>", node)
        return node


def main() -> None:
    """Parse arguments, ask for credentials and run the probe."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--email")
    parser.add_argument("--introspect", action="store_true")
    parser.add_argument("--days", type=int, default=2, help="days of interval data")
    args = parser.parse_args()
    email = args.email or input("E-Mail: ").strip()
    password = getpass.getpass("Passwort: ")
    asyncio.run(probe(email, password, args))


async def probe(email: str, password: str, args: argparse.Namespace) -> None:
    """Run all queries and store anonymised responses."""
    anon = Anonymiser()
    OUT.mkdir(exist_ok=True)

    def save(name: str, data: Any) -> None:
        path = OUT / f"{name}.json"
        path.write_text(json.dumps(anon(data), indent=2, ensure_ascii=False))
        print(f"  -> {path.relative_to(ROOT)}")

    async with aiohttp.ClientSession() as session:
        client = OctopusGermanyClient(session, email, password)
        print("Login ...")
        await client.async_login()
        token = await client._ensure_token()

        async def raw(name: str, query: str, variables: dict[str, Any] | None = None) -> Any:
            print(f"{name} ...")
            body = await client._post(query, variables, token)
            if body.get("errors"):
                print(
                    f"  ! errors: {[e.get('extensions', {}).get('errorCode') for e in body['errors']]}"
                )
            save(name, {"variables": variables, "response": body})
            return body

        viewer = await raw("viewer", queries.VIEWER_ACCOUNTS_QUERY)
        numbers = [
            a["number"] for a in viewer.get("data", {}).get("viewer", {}).get("accounts", [])
        ]
        for index, number in enumerate(numbers, start=1):
            var = {"accountNumber": number}
            body = await raw(f"account_{index}", queries.ACCOUNT_QUERY, var)
            await raw(f"forecast_{index}", queries.RATE_FORECAST_QUERY, var)
            await raw(f"payment_schedules_{index}", queries.PAYMENT_SCHEDULES_QUERY, var)
            await raw(f"bills_{index}", queries.BILLS_QUERY, var)
            account = (body.get("data") or {}).get("account") or {}
            end = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
            start = end - timedelta(days=args.days)
            for prop in account.get("allProperties") or []:
                for key, filt in (
                    ("electricityMalos", "electricityFilters"),
                    ("gasMalos", "gasFilters"),
                ):
                    for malo_index, malo in enumerate(prop.get(key) or [], start=1):
                        for freq in ("HOUR_INTERVAL", "DAY_INTERVAL"):
                            await raw(
                                f"measurements_{index}_{filt}_{malo_index}_{freq.lower()}",
                                queries.MEASUREMENTS_QUERY,
                                {
                                    "propertyId": prop["id"],
                                    "first": 100,
                                    "after": None,
                                    "utilityFilters": [
                                        {
                                            filt: {
                                                "marketSupplyPointId": malo["maloNumber"],
                                                "readingFrequencyType": freq,
                                            }
                                        }
                                    ],
                                    "startAt": start.isoformat(),
                                    "endAt": end.isoformat(),
                                    "timezone": "Europe/Berlin",
                                },
                            )
        if args.introspect:
            print("introspection ...")
            body = await client._post(INTROSPECTION, None, token)
            if body.get("data"):
                (OUT / "kraken_schema_full.json").write_text(json.dumps(body))
                print("  -> probe_output/kraken_schema_full.json (no personal data)")
            else:
                print(f"  ! introspection not allowed: {body.get('errors')}")
    print("\nFertig. Bitte die Dateien in probe_output/ prüfen, bevor du sie weitergibst.")


if __name__ == "__main__":
    main()
