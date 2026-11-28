"""Exceptions raised by the Octopus Energy Germany API client."""

from __future__ import annotations


class OctopusError(Exception):
    """Base error for the Octopus client."""


class OctopusConnectionError(OctopusError):
    """Network problem or unexpected HTTP status."""


class OctopusAuthError(OctopusError):
    """Credentials were rejected or the session cannot be refreshed."""


class OctopusRateLimitError(OctopusError):
    """The API rejected the request because of rate limiting (KT-CT-1199)."""


class OctopusApiError(OctopusError):
    """GraphQL returned an error that is not handled specifically."""

    def __init__(self, message: str, code: str | None = None) -> None:
        """Store the Kraken error code next to the message."""
        super().__init__(f"{code}: {message}" if code else message)
        self.code = code
