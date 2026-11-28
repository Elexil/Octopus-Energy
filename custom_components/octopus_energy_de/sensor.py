"""Sensors for Octopus Energy Deutschland."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import CURRENCY_EURO, EntityCategory, UnitOfEnergy, UnitOfVolume
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.typing import StateType
from homeassistant.util import dt as dt_util

from .api import Account, Agreement, MarketLocation, Meter, MeterReading, Utility
from .coordinator import (
    ConsumptionSummary,
    OctopusAccountCoordinator,
    OctopusConfigEntry,
    OctopusConsumptionCoordinator,
)
from .entity import OctopusEntity
from .statistics import normalize_unit

PARALLEL_UPDATES = 0  # coordinator based

type SensorValue = StateType | date | datetime | Decimal


def _iso(value: date | datetime | None) -> str | None:
    return value.isoformat() if value else None


# --------------------------------------------------------------------------- account


@dataclass(frozen=True, kw_only=True)
class AccountSensorDescription(SensorEntityDescription):
    """Sensor bound to an account."""

    value_fn: Callable[[Account], SensorValue]
    attrs_fn: Callable[[Account], dict[str, Any]] | None = None


def _schedule_attrs(account: Account) -> dict[str, Any]:
    schedule = account.current_payment_schedule(dt_util.now().date())
    if schedule is None:
        return {}
    return {
        "payment_day": schedule.payment_day,
        "frequency": schedule.frequency,
        "frequency_multiplier": schedule.frequency_multiplier,
        "valid_from": _iso(schedule.valid_from),
        "valid_to": _iso(schedule.valid_to),
        "is_variable": schedule.is_variable,
        "is_payment_holiday": schedule.is_payment_holiday,
    }


def _bill_attrs(account: Account) -> dict[str, Any]:
    bill = account.latest_bill
    if bill is None:
        return {}
    return {
        "bill_type": bill.bill_type,
        "document_type": bill.type_name,
        "issued_date": _iso(bill.issued_date),
        "from_date": _iso(bill.from_date),
        "to_date": _iso(bill.to_date),
        "payment_due_date": _iso(bill.payment_due_date),
        "closing_balance": float(bill.closing_balance_eur)
        if bill.closing_balance_eur is not None
        else None,
    }


ACCOUNT_SENSORS: tuple[AccountSensorDescription, ...] = (
    AccountSensorDescription(
        key="balance",
        translation_key="balance",
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement=CURRENCY_EURO,
        suggested_display_precision=2,
        value_fn=lambda a: a.balance_eur,
        attrs_fn=lambda a: {
            "ledgers": {
                ledger.ledger_type or ledger.number or "": float(ledger.balance)
                for ledger in a.ledgers
                if ledger.balance is not None
            }
        },
    ),
    AccountSensorDescription(
        key="payment_amount",
        translation_key="payment_amount",
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement=CURRENCY_EURO,
        suggested_display_precision=2,
        value_fn=lambda a: (
            s.amount_eur if (s := a.current_payment_schedule(dt_util.now().date())) else None
        ),
        attrs_fn=_schedule_attrs,
    ),
    AccountSensorDescription(
        key="latest_bill_amount",
        translation_key="latest_bill_amount",
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement=CURRENCY_EURO,
        suggested_display_precision=2,
        value_fn=lambda a: b.total_gross_eur if (b := a.latest_bill) else None,
        attrs_fn=_bill_attrs,
    ),
    AccountSensorDescription(
        key="latest_bill_date",
        translation_key="latest_bill_date",
        device_class=SensorDeviceClass.DATE,
        value_fn=lambda a: b.issued_date if (b := a.latest_bill) else None,
    ),
)


# ------------------------------------------------------------------------------ tariff


@dataclass(frozen=True, kw_only=True)
class TariffSensorDescription(SensorEntityDescription):
    """Sensor bound to a market location's active agreement."""

    value_fn: Callable[[MarketLocation, Agreement | None, datetime], SensorValue]
    attrs_fn: Callable[[MarketLocation, Agreement | None, datetime], dict[str, Any]] | None = None
    utilities: frozenset[Utility] = frozenset(Utility)


def _rate_attrs(_: MarketLocation, agreement: Agreement | None, now: datetime) -> dict[str, Any]:
    if agreement is None:
        return {}
    attrs: dict[str, Any] = {
        "net_rate": float(agreement.net_eur_per_kwh)
        if agreement.net_eur_per_kwh is not None
        else None,
        "timeslot": agreement.current_timeslot(now),
    }
    if agreement.tou_rates:
        attrs["timeslots"] = [
            {
                "name": rate.name,
                "rate": float(rate.gross_eur_per_kwh)
                if rate.gross_eur_per_kwh is not None
                else None,
                "windows": [f"{s:%H:%M}-{e:%H:%M}" for s, e in rate.windows],
            }
            for rate in agreement.tou_rates
        ]
    if agreement.forecast:
        attrs["forecast"] = [
            {
                "start": slot.start.isoformat(),
                "end": slot.end.isoformat(),
                "rate": float(slot.gross_eur_per_kwh),
            }
            for slot in agreement.forecast
            if slot.end > now
        ]
    return attrs


def _standing_charge_attrs(agreement: Agreement | None) -> dict[str, Any]:
    """Net value and which price the state shows (gross, or net as fallback; as value_fn)."""
    if agreement is None:
        return {}
    net = agreement.standing_charge_net_eur_month
    if agreement.standing_charge_gross_eur_month:
        price_type: str | None = "gross"
    elif net is not None:
        price_type = "net"
    else:
        price_type = None
    return {"net": float(net) if net is not None else None, "price_type": price_type}


TARIFF_SENSORS: tuple[TariffSensorDescription, ...] = (
    TariffSensorDescription(
        key="unit_rate",
        translation_key="unit_rate",
        native_unit_of_measurement=f"{CURRENCY_EURO}/{UnitOfEnergy.KILO_WATT_HOUR}",
        suggested_display_precision=4,
        value_fn=lambda _m, a, now: a.current_unit_rate(now) if a else None,
        attrs_fn=_rate_attrs,
    ),
    TariffSensorDescription(
        key="standing_charge",
        translation_key="standing_charge",
        native_unit_of_measurement=f"{CURRENCY_EURO}/Monat",
        suggested_display_precision=2,
        value_fn=lambda _m, a, _n: (
            (a.standing_charge_gross_eur_month or a.standing_charge_net_eur_month) if a else None
        ),
        attrs_fn=lambda _m, a, _n: _standing_charge_attrs(a),
    ),
    TariffSensorDescription(
        key="tariff",
        translation_key="tariff",
        value_fn=lambda _m, a, _n: a.product_name or a.product_code if a else None,
        attrs_fn=lambda _m, a, _n: (
            {
                "product_code": a.product_code,
                "valid_from": _iso(a.valid_from),
                "valid_to": _iso(a.valid_to),
                "is_time_of_use": a.is_time_of_use,
            }
            if a
            else {}
        ),
    ),
    TariffSensorDescription(
        key="reference_consumption",
        translation_key="reference_consumption",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda m, _a, _n: m.reference_consumption,
    ),
    TariffSensorDescription(
        key="meter_number",
        translation_key="meter_number",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda m, _a, _n: next((x.number for x in m.meters if x.number), None),
        attrs_fn=lambda m, _a, _n: {
            "melo": next((x.melo_number for x in m.meters if x.melo_number), None),
            "smart_meter": m.has_smart_meter,
        },
    ),
)


# ------------------------------------------------------------------------- consumption


@dataclass(frozen=True, kw_only=True)
class ConsumptionSensorDescription(SensorEntityDescription):
    """Sensor bound to aggregated interval consumption."""

    value_fn: Callable[[ConsumptionSummary], SensorValue]
    is_quantity: bool = True


CONSUMPTION_SENSORS: tuple[ConsumptionSensorDescription, ...] = (
    ConsumptionSensorDescription(
        key="consumption_today",
        translation_key="consumption_today",
        suggested_display_precision=2,
        value_fn=lambda s: s.today,
    ),
    ConsumptionSensorDescription(
        key="consumption_yesterday",
        translation_key="consumption_yesterday",
        suggested_display_precision=2,
        value_fn=lambda s: s.yesterday,
    ),
    ConsumptionSensorDescription(
        key="last_reading",
        translation_key="last_reading",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: s.last_interval_end,
        is_quantity=False,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OctopusConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up sensors from a config entry."""
    data = entry.runtime_data
    entities: list[SensorEntity] = []
    for number, account in data.account.data.items():
        entities.extend(
            OctopusAccountSensor(data.account, number, description)
            for description in ACCOUNT_SENSORS
        )
        for malo in account.market_locations:
            entities.extend(
                OctopusTariffSensor(data.account, number, malo, description)
                for description in TARIFF_SENSORS
                if malo.utility in description.utilities
            )
            if malo.has_smart_meter or not malo.meters:
                entities.extend(
                    OctopusConsumptionSensor(data.consumption, number, malo, description)
                    for description in CONSUMPTION_SENSORS
                )
            registers = [(meter, r.obis_code) for meter in malo.meters for r in meter.readings]
            entities.extend(
                sensor_cls(
                    data.account,
                    number,
                    malo,
                    meter,
                    obis,
                    single=len(registers) == 1,
                    with_meter=len({meter.id for meter, _ in registers}) > 1,
                )
                for meter, obis in registers
                for sensor_cls in (OctopusMeterReadingSensor, OctopusMeterReadingDateSensor)
            )
    async_add_entities(entities)


class OctopusAccountSensor(OctopusEntity[OctopusAccountCoordinator], SensorEntity):
    """Account level sensor."""

    entity_description: AccountSensorDescription

    def __init__(
        self,
        coordinator: OctopusAccountCoordinator,
        account_number: str,
        description: AccountSensorDescription,
    ) -> None:
        """Initialise the sensor."""
        super().__init__(coordinator, account_number, description.key)
        self.entity_description = description

    @property
    def available(self) -> bool:
        """Available while the account is part of the data."""
        return super().available and self._account(self.coordinator.data) is not None

    @property
    def native_value(self) -> SensorValue:
        """Return the state."""
        account = self._account(self.coordinator.data)
        return self.entity_description.value_fn(account) if account else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return extra attributes."""
        account = self._account(self.coordinator.data)
        if account is None or self.entity_description.attrs_fn is None:
            return None
        return self.entity_description.attrs_fn(account)


class OctopusTariffSensor(OctopusEntity[OctopusAccountCoordinator], SensorEntity):
    """Tariff/price sensor of a market location."""

    entity_description: TariffSensorDescription

    def __init__(
        self,
        coordinator: OctopusAccountCoordinator,
        account_number: str,
        malo: MarketLocation,
        description: TariffSensorDescription,
    ) -> None:
        """Initialise the sensor."""
        super().__init__(coordinator, account_number, description.key, malo)
        self.entity_description = description

    def _malo(self) -> MarketLocation | None:
        account = self._account(self.coordinator.data)
        if account is None:
            return None
        return next(
            (m for m in account.market_locations if m.malo_number == self.malo_number), None
        )

    @property
    def available(self) -> bool:
        """Available while the market location is part of the data."""
        return super().available and self._malo() is not None

    @property
    def native_value(self) -> SensorValue:
        """Return the state."""
        if (malo := self._malo()) is None:
            return None
        now = dt_util.now()
        return self.entity_description.value_fn(malo, malo.active_agreement(now), now)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return extra attributes."""
        if (malo := self._malo()) is None or self.entity_description.attrs_fn is None:
            return None
        now = dt_util.now()
        return self.entity_description.attrs_fn(malo, malo.active_agreement(now), now)


class OctopusConsumptionSensor(OctopusEntity[OctopusConsumptionCoordinator], SensorEntity):
    """Consumption derived from smart-meter interval data."""

    entity_description: ConsumptionSensorDescription

    def __init__(
        self,
        coordinator: OctopusConsumptionCoordinator,
        account_number: str,
        malo: MarketLocation,
        description: ConsumptionSensorDescription,
    ) -> None:
        """Initialise the sensor."""
        super().__init__(coordinator, account_number, description.key, malo)
        self.entity_description = description
        self._utility = malo.utility

    def _summary(self) -> ConsumptionSummary | None:
        return (self.coordinator.data or {}).get(self.malo_number or "")

    @property
    def available(self) -> bool:
        """Available once interval data has been received."""
        return super().available and self._summary() is not None

    @property
    def native_value(self) -> SensorValue:
        """Return the state."""
        summary = self._summary()
        return self.entity_description.value_fn(summary) if summary else None

    @property
    def native_unit_of_measurement(self) -> str | None:
        """Unit depends on the meter (kWh or m³)."""
        if not self.entity_description.is_quantity:
            return None
        summary = self._summary()
        unit, _ = normalize_unit(summary.unit if summary else None, self._utility)
        return unit

    @property
    def device_class(self) -> SensorDeviceClass | None:
        """Energy for kWh, gas for m³."""
        if not self.entity_description.is_quantity:
            return self.entity_description.device_class
        unit = self.native_unit_of_measurement
        return (
            SensorDeviceClass.GAS if unit == UnitOfVolume.CUBIC_METERS else SensorDeviceClass.ENERGY
        )


# ------------------------------------------------------------------- meter readings

# Common German names of the time-of-use registers (convention, not reported by the API).
_REGISTER_NAMES = {"1.8.1": "HT", "1.8.2": "NT"}


def sanitize_obis(obis_code: str) -> str:
    """Make an OBIS code usable in a unique id (``1-0:1.8.0`` -> ``1_0_1_8_0``)."""
    return "".join(char if char.isalnum() else "_" for char in obis_code)


def register_label(obis_code: str) -> str:
    """Short register name for entity names (``1-0:1.8.1`` -> ``1.8.1 (HT)``)."""
    short = obis_code.rsplit(":", 1)[-1].split("*", 1)[0] or obis_code
    name = _REGISTER_NAMES.get(short)
    return f"{short} ({name})" if name else short


class OctopusMeterReadingSensor(OctopusEntity[OctopusAccountCoordinator], SensorEntity):
    """Latest register reading (Zählerstand) of a meter, also for non-smart meters."""

    _attr_state_class: SensorStateClass | None = SensorStateClass.TOTAL_INCREASING
    _attr_suggested_display_precision: int | None = 1

    def __init__(
        self,
        coordinator: OctopusAccountCoordinator,
        account_number: str,
        malo: MarketLocation,
        meter: Meter,
        obis_code: str,
        *,
        single: bool,
        with_meter: bool,
    ) -> None:
        """Initialise the sensor for one register of one meter."""
        super().__init__(
            coordinator, account_number, f"{meter.id}_{sanitize_obis(obis_code)}_reading", malo
        )
        self._meter_id = meter.id
        self._obis_code = obis_code
        if single:
            self._attr_translation_key = "meter_reading_single"
        else:
            label = register_label(obis_code)
            if with_meter:
                label = f"{label} {meter.number or meter.id}"
            self._attr_translation_key = "meter_reading"
            self._attr_translation_placeholders = {"register": label}
        if malo.utility is Utility.GAS:
            self._attr_device_class = SensorDeviceClass.GAS
            self._attr_native_unit_of_measurement = UnitOfVolume.CUBIC_METERS
        else:
            self._attr_device_class = SensorDeviceClass.ENERGY
            self._attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR

    def _meter_and_reading(self) -> tuple[Meter | None, MeterReading | None]:
        account = self._account(self.coordinator.data)
        malo = (
            next((m for m in account.market_locations if m.malo_number == self.malo_number), None)
            if account
            else None
        )
        meter = next((m for m in malo.meters if m.id == self._meter_id), None) if malo else None
        return meter, meter.reading(self._obis_code) if meter else None

    @property
    def available(self) -> bool:
        """Available while the register has a reading."""
        return super().available and self._meter_and_reading()[1] is not None

    @property
    def native_value(self) -> SensorValue:
        """Return the latest reading."""
        reading = self._meter_and_reading()[1]
        return reading.value if reading else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return details of the reading."""
        meter, reading = self._meter_and_reading()
        if meter is None or reading is None:
            return None
        return {
            "read_at": _iso(reading.read_at),
            "type_of_read": reading.type_of_read,
            "origin": reading.origin,
            "obis_code": reading.obis_code,
            "register_type": reading.register_type,
            "meter_number": meter.number,
        }


class OctopusMeterReadingDateSensor(OctopusMeterReadingSensor):
    """Timestamp of the latest register reading (Datum letzter Zählerstand)."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_state_class = None
    _attr_suggested_display_precision = None
    _attr_native_unit_of_measurement = None

    def __init__(
        self,
        coordinator: OctopusAccountCoordinator,
        account_number: str,
        malo: MarketLocation,
        meter: Meter,
        obis_code: str,
        *,
        single: bool,
        with_meter: bool,
    ) -> None:
        """Initialise the sensor for one register of one meter."""
        super().__init__(
            coordinator,
            account_number,
            malo,
            meter,
            obis_code,
            single=single,
            with_meter=with_meter,
        )
        self._attr_unique_id = f"{self._attr_unique_id}_date"
        self._attr_translation_key = f"{self._attr_translation_key}_date"
        # The parent sets energy/gas specifics; a timestamp has neither.
        self._attr_device_class = SensorDeviceClass.TIMESTAMP
        self._attr_native_unit_of_measurement = None

    @property
    def native_value(self) -> SensorValue:
        """Return when the latest reading was taken."""
        reading = self._meter_and_reading()[1]
        return reading.read_at if reading else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return the origin of the reading."""
        meter, reading = self._meter_and_reading()
        if meter is None or reading is None:
            return None
        return {
            "type_of_read": reading.type_of_read,
            "origin": reading.origin,
            "obis_code": reading.obis_code,
        }
