"""Constants for the Octopus Energy Deutschland integration."""

from __future__ import annotations

from datetime import timedelta
from typing import Final

DOMAIN: Final = "octopus_energy_de"
MANUFACTURER: Final = "Octopus Energy Germany"

ACCOUNT_UPDATE_INTERVAL: Final = timedelta(minutes=30)
CONSUMPTION_UPDATE_INTERVAL: Final = timedelta(hours=1)
# How far back consumption is fetched on first run / after gaps.
CONSUMPTION_INITIAL_DAYS: Final = 30
CONSUMPTION_REFRESH_DAYS: Final = 3

TIMEZONE: Final = "Europe/Berlin"
