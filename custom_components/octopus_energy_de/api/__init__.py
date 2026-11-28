"""Async client for the Octopus Energy Germany (Kraken) GraphQL API.

This package must not import Home Assistant so it can be tested and reused standalone.
"""

from .client import OctopusGermanyClient
from .exceptions import (
    OctopusApiError,
    OctopusAuthError,
    OctopusConnectionError,
    OctopusError,
    OctopusRateLimitError,
)
from .models import (
    Account,
    Agreement,
    Bill,
    Ledger,
    MarketLocation,
    Measurement,
    Meter,
    MeterReading,
    MeterReadingSubmission,
    PaymentSchedule,
    Property,
    RateForecastSlot,
    TimeOfUseRate,
    Utility,
)

__all__ = [
    "Account",
    "Agreement",
    "Bill",
    "Ledger",
    "MarketLocation",
    "Measurement",
    "Meter",
    "MeterReading",
    "MeterReadingSubmission",
    "OctopusApiError",
    "OctopusAuthError",
    "OctopusConnectionError",
    "OctopusError",
    "OctopusGermanyClient",
    "OctopusRateLimitError",
    "PaymentSchedule",
    "Property",
    "RateForecastSlot",
    "TimeOfUseRate",
    "Utility",
]
