# Octopus Energy Deutschland – Home Assistant Integration

Custom integration (HACS) that logs into an **Octopus Energy Germany** customer
account via the Kraken GraphQL API and exposes consumption, tariff/prices,
account balance, payment schedule (Abschlag), bills and gas data in Home Assistant.

## Layout

```
custom_components/octopus_energy_de/
  api/            # pure-python async client, NO homeassistant imports
    client.py     # OctopusGermanyClient (aiohttp, auth, retries)
    queries.py    # GraphQL documents
    models.py     # dataclasses parsed from responses
    exceptions.py
  __init__.py     # async_setup_entry / unload, entry.runtime_data
  coordinator.py  # DataUpdateCoordinator(s)
  config_flow.py  # user, reauth, reconfigure steps
  sensor.py  entity.py  diagnostics.py  statistics.py  const.py
  manifest.json  strings.json  translations/{de,en}.json  quality_scale.yaml
tests/            # pytest-homeassistant-custom-component
  fixtures/       # anonymised API responses + kraken_schema.json (names only)
scripts/          # schema_explorer.py, probe_api.py, check_translations.py, fetch_sources.sh
.sources/         # git-ignored reference material (run scripts/fetch_sources.sh)
```

## Reference material (read before guessing)

- HA developer docs: `.sources/ha-devdocs/docs/` (e.g. `core/integration-quality-scale/rules/*.md`,
  `integration_fetching_data.md`, `core/integration/config_flow.md`, `core/entity/sensor.md`).
- HACS publishing docs: `.sources/hacs-docs/`.
- Reference integration (MIT, thecem/octopus_germany): `.sources/octopus_germany/` –
  proven working queries in `custom_components/octopus_germany/api/queries.py`.
- Kraken schema (names + descriptions only, no arg types):
  `python scripts/schema_explorer.py type|desc|search ...`.
- `developers.home-assistant.io`, `hacs.xyz` and `*.oeg-kraken.energy` are **not reachable**
  from the cloud sandbox; GitHub raw + PyPI are.

## Kraken API facts

- Endpoint `https://api.oeg-kraken.energy/v1/graphql/`, POST JSON.
- Login: `obtainKrakenToken(input: {email, password})` → `token`, `payload.exp`,
  `refreshToken`, `refreshExpiresIn`. Refresh: `obtainKrakenToken(input: {refreshToken})`.
- Header `Authorization: <token>` (raw, no prefix).
- Errors in `errors[].extensions.errorCode`: `KT-CT-1124` token expired → refresh/re-login & retry once;
  `KT-CT-1199` rate limited → back off; `KT-CT-1135/1134/1138/1139` invalid credentials.
- Money is in **minor units (cents)**: `balance`, `paymentAmount`. Rates are `...CentsPerKwh`.

## Conventions (Home Assistant 2026.x)

- Target HA >= 2026.10, Python 3.14. Schemas use **`probatio`** (HA replaced voluptuous):
  `import probatio as vol`.
- `entry.runtime_data` with typed `type OctopusConfigEntry = ConfigEntry[OctopusRuntimeData]`.
- Coordinator gets `config_entry=entry`; raise `ConfigEntryAuthFailed` on auth errors,
  `UpdateFailed(translation_domain=..., translation_key=...)` otherwise.
- Use HA's shared session: `async_get_clientsession(hass)` (inject-websession rule).
- Entities: `_attr_has_entity_name = True`, `translation_key`, stable `unique_id`
  (`{account_number}_{malo}_{key}`), `DeviceInfo` per account / per Marktlokation.
- No blocking I/O in the event loop. No secrets in logs; diagnostics redact email/password/tokens/addresses.
- Every user-visible string lives in `strings.json` and `translations/en.json` + `de.json`
  (keep all three in sync).
- Style: ruff (config in `pyproject.toml`), full type hints, mypy strict on the package.

## Commands

```bash
.venv/bin/pytest -q                       # tests (with coverage gate)
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/mypy custom_components/octopus_energy_de
```

## Agents (`.claude/agents/`)

`ha-developer` implements, `ha-tester` writes/runs tests, `ha-bugfixer` reproduces and fixes
failures, `ha-docs-writer` maintains README/CHANGELOG/translations. Each must leave
tests + ruff + mypy green before reporting back.
