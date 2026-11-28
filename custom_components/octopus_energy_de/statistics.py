"""Long-term statistics (Energy dashboard) for Octopus Energy Deutschland.

Interval consumption from the smart meter arrives with a delay of hours to days, so it is
imported as *external statistics* with the correct historic timestamps instead of being
derived from a sensor state.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from homeassistant.components.recorder.models import (
    StatisticData,
    StatisticMeanType,
    StatisticMetaData,
)
from homeassistant.components.recorder.statistics import (
    async_add_external_statistics,
    get_last_statistics,
)
from homeassistant.const import UnitOfEnergy, UnitOfVolume
from homeassistant.core import HomeAssistant
from homeassistant.helpers.recorder import get_instance
from homeassistant.util import dt as dt_util

from .api import MarketLocation, Measurement, Utility
from .const import DOMAIN


def normalize_unit(unit: str | None, utility: Utility) -> tuple[str, str]:
    """Map the API unit to a HA unit and unit class."""
    text = (unit or "").lower().replace("³", "3")
    if text in {"m3", "cubic_metres", "cubic_meters"}:
        return UnitOfVolume.CUBIC_METERS, "volume"
    return UnitOfEnergy.KILO_WATT_HOUR, "energy"


def statistic_id(malo: MarketLocation, kind: str) -> str:
    """Return the external statistic id, e.g. ``octopus_energy_de:electricity_123_consumption``."""
    return f"{DOMAIN}:{malo.utility.value}_{malo.malo_number.lower()}_{kind}"


async def async_last_statistic(hass: HomeAssistant, stat_id: str) -> tuple[datetime, float] | None:
    """Return ``(start, sum)`` of the newest stored statistic row."""
    rows = await get_instance(hass).async_add_executor_job(
        get_last_statistics, hass, 1, stat_id, True, {"sum"}
    )
    if not rows.get(stat_id):
        return None
    row = rows[stat_id][0]
    return dt_util.utc_from_timestamp(row["start"]), float(row.get("sum") or 0.0)


async def async_last_statistic_start(hass: HomeAssistant, malo: MarketLocation) -> datetime | None:
    """Return the start of the newest consumption statistic for ``malo``."""
    last = await async_last_statistic(hass, statistic_id(malo, "consumption"))
    return last[0] if last else None


async def async_import_consumption_statistics(
    hass: HomeAssistant,
    malo: MarketLocation,
    hourly: list[Measurement],
    last_start: datetime | None,
) -> None:
    """Append new hourly consumption and cost values to the external statistics."""
    new = [item for item in hourly if last_start is None or item.start > last_start]
    if not new:
        return
    unit, unit_class = normalize_unit(new[-1].unit, malo.utility)
    label = "Strom" if malo.utility is Utility.ELECTRICITY else "Gas"

    consumption_id = statistic_id(malo, "consumption")
    last = await async_last_statistic(hass, consumption_id)
    total = last[1] if last else 0.0
    consumption_rows: list[StatisticData] = []
    for item in new:
        total += float(item.value)
        consumption_rows.append(StatisticData(start=item.start, state=float(item.value), sum=total))
    async_add_external_statistics(
        hass,
        StatisticMetaData(
            mean_type=StatisticMeanType.NONE,
            has_sum=True,
            name=f"Octopus {label} {malo.malo_number} Verbrauch",
            source=DOMAIN,
            statistic_id=consumption_id,
            unit_class=unit_class,
            unit_of_measurement=unit,
        ),
        consumption_rows,
    )

    if unit_class != "energy":
        return  # prices are per kWh; cannot price m³ without the calorific value
    cost_id = statistic_id(malo, "cost")
    last_cost = await async_last_statistic(hass, cost_id)
    cost_total = last_cost[1] if last_cost else 0.0
    cost_rows: list[StatisticData] = []
    for item in new:
        if last_cost and item.start <= last_cost[0]:
            continue
        agreement = malo.active_agreement(item.start)
        rate = agreement.current_unit_rate(dt_util.as_local(item.start)) if agreement else None
        if rate is None:
            continue
        cost = float(item.value * Decimal(rate))
        cost_total += cost
        cost_rows.append(StatisticData(start=item.start, state=cost, sum=cost_total))
    if cost_rows:
        async_add_external_statistics(
            hass,
            StatisticMetaData(
                mean_type=StatisticMeanType.NONE,
                has_sum=True,
                name=f"Octopus {label} {malo.malo_number} Kosten",
                source=DOMAIN,
                statistic_id=cost_id,
                unit_class=None,
                unit_of_measurement="EUR",
            ),
            cost_rows,
        )
