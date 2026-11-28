"""Base entities for Octopus Energy Deutschland."""

from __future__ import annotations

from typing import Any

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity, DataUpdateCoordinator

from .api import Account, MarketLocation, Utility
from .const import DOMAIN, MANUFACTURER


def account_device(account_number: str) -> DeviceInfo:
    """Device representing the customer account."""
    return DeviceInfo(
        identifiers={(DOMAIN, account_number)},
        name=f"Octopus Konto {account_number}",
        manufacturer=MANUFACTURER,
        model="Kundenkonto",
        entry_type=DeviceEntryType.SERVICE,
        configuration_url="https://octopusenergy.de/dashboard",
    )


def malo_device(account_number: str, malo: MarketLocation) -> DeviceInfo:
    """Device representing one Marktlokation (electricity or gas supply)."""
    label = "Strom" if malo.utility is Utility.ELECTRICITY else "Gas"
    meter = next((m for m in malo.meters if m.number), None)
    return DeviceInfo(
        identifiers={(DOMAIN, f"{account_number}_{malo.malo_number}")},
        name=f"Octopus {label} {malo.malo_number}",
        manufacturer=MANUFACTURER,
        model=f"{label}-Marktlokation",
        serial_number=meter.number if meter else None,
        entry_type=DeviceEntryType.SERVICE,
    )


class OctopusEntity[CoordinatorT: DataUpdateCoordinator[Any]](CoordinatorEntity[CoordinatorT]):
    """Common base for all entities."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: CoordinatorT,
        account_number: str,
        key: str,
        malo: MarketLocation | None = None,
    ) -> None:
        """Set identifiers and device info."""
        super().__init__(coordinator)
        self.account_number = account_number
        self.malo_number = malo.malo_number if malo else None
        scope = f"{account_number}_{malo.malo_number}" if malo else account_number
        self._attr_unique_id = f"{scope}_{key}"
        self._attr_device_info = (
            malo_device(account_number, malo) if malo else account_device(account_number)
        )

    def _account(self, data: dict[str, Account] | None) -> Account | None:
        return (data or {}).get(self.account_number)
