"""
Tuya LIDAR Vacuum — Sensor Platform
=====================================
Exposes read-only data points as HA sensor entities.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Callable, Optional

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    PERCENTAGE,
    UnitOfTime,
    UnitOfArea,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import slugify

from .const import (
    DOMAIN,
    DP_BATTERY, DP_STATUS, DP_CLEAN_TIME, DP_CLEAN_AREA,
    DP_CLEAN_TIME_TOTAL, DP_CLEAN_AREA_TOTAL, DP_CLEAN_COUNT_TOTAL,
    DP_EDGE_BRUSH_LIFE, DP_ROLL_BRUSH_LIFE, DP_FILTER_LIFE, DP_RAG_LIFE,
    DP_FAULT, DP_REMAINING_CHARGE,
    FAULT_LABELS,
)
from .coordinator import TuyaVacuumCoordinator
from .vacuum import _decode_fault

_LOGGER = logging.getLogger(__name__)


@dataclass
class TuyaSensorDescription(SensorEntityDescription):
    """Extended sensor description with value transformer."""
    dp_code: str = ""
    value_fn: Optional[Callable[[Any], Any]] = None


def _minutes_to_hours(v: Any) -> float:
    """Convert minutes integer to hours (1 decimal)."""
    try:
        return round(int(v) / 60, 1)
    except (TypeError, ValueError):
        return 0.0


SENSOR_DESCRIPTIONS: tuple[TuyaSensorDescription, ...] = (
    # ── Current session ────────────────────────────────────────────────────────
    TuyaSensorDescription(
        key="battery",
        dp_code=DP_BATTERY,
        name="Battery",
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        icon="mdi:battery",
    ),
    TuyaSensorDescription(
        key="status",
        dp_code=DP_STATUS,
        name="Status",
        icon="mdi:robot-vacuum",
    ),
    TuyaSensorDescription(
        key="clean_time",
        dp_code=DP_CLEAN_TIME,
        name="Current Clean Time",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        icon="mdi:timer-outline",
    ),
    TuyaSensorDescription(
        key="clean_area",
        dp_code=DP_CLEAN_AREA,
        name="Current Clean Area",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="m²",
        icon="mdi:floor-plan",
    ),
    # ── Totals ─────────────────────────────────────────────────────────────────
    TuyaSensorDescription(
        key="total_clean_time",
        dp_code=DP_CLEAN_TIME_TOTAL,
        name="Total Clean Time",
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        icon="mdi:timer-check-outline",
    ),
    TuyaSensorDescription(
        key="total_clean_area",
        dp_code=DP_CLEAN_AREA_TOTAL,
        name="Total Clean Area",
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement="m²",
        icon="mdi:map-check",
    ),
    TuyaSensorDescription(
        key="total_clean_count",
        dp_code=DP_CLEAN_COUNT_TOTAL,
        name="Total Clean Count",
        state_class=SensorStateClass.TOTAL_INCREASING,
        icon="mdi:counter",
    ),
    # ── Consumables (hours remaining) ─────────────────────────────────────────
    TuyaSensorDescription(
        key="edge_brush_life",
        dp_code=DP_EDGE_BRUSH_LIFE,
        name="Side Brush Life",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTime.HOURS,
        icon="mdi:brush",
        value_fn=_minutes_to_hours,
    ),
    TuyaSensorDescription(
        key="roll_brush_life",
        dp_code=DP_ROLL_BRUSH_LIFE,
        name="Main Brush Life",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTime.HOURS,
        icon="mdi:brush-variant",
        value_fn=_minutes_to_hours,
    ),
    TuyaSensorDescription(
        key="filter_life",
        dp_code=DP_FILTER_LIFE,
        name="Filter Life",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTime.HOURS,
        icon="mdi:air-filter",
        value_fn=_minutes_to_hours,
    ),
    TuyaSensorDescription(
        key="rag_life",
        dp_code=DP_RAG_LIFE,
        name="Mop Life",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTime.HOURS,
        icon="mdi:water-outline",
        value_fn=_minutes_to_hours,
    ),
    # ── Fault ──────────────────────────────────────────────────────────────────
    TuyaSensorDescription(
        key="fault",
        dp_code=DP_FAULT,
        name="Fault",
        icon="mdi:alert-circle-outline",
        value_fn=_decode_fault,
    ),
    # ── Charging ───────────────────────────────────────────────────────────────
    TuyaSensorDescription(
        key="remaining_charge_time",
        dp_code=DP_REMAINING_CHARGE,
        name="Remaining Charge Time",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        icon="mdi:battery-charging-outline",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: TuyaVacuumCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list = [
        TuyaVacuumSensor(coordinator, entry, desc)
        for desc in SENSOR_DESCRIPTIONS
        if desc.dp_code in coordinator.dp_state or True
    ]
    entities.append(CurrentRoomSensor(coordinator, entry))
    async_add_entities(entities)


class CurrentRoomSensor(CoordinatorEntity, SensorEntity):
    """Sensor showing the room currently being cleaned, derived from DP15 push."""

    _attr_has_entity_name = True
    _attr_icon = "mdi:map-marker"
    _attr_name = "Current Room"

    def __init__(self, coordinator: TuyaVacuumCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{DOMAIN}_{coordinator._device_id}_current_room"
        self._attr_suggested_object_id = f"{slugify(entry.title)}_current_room"

    @property
    def device_info(self) -> dict:
        return {"identifiers": {(DOMAIN, self.coordinator._device_id)}}

    @property
    def native_value(self) -> Optional[str]:
        room_id = self.coordinator.current_room_id
        if room_id is None:
            return None
        # Look up name from map_data rooms
        if self.coordinator.map_data:
            for room in self.coordinator.map_data.rooms:
                if room.id == room_id:
                    return room.name
        return f"Room {room_id + 1}"


class TuyaVacuumSensor(CoordinatorEntity, SensorEntity):
    """A sensor entity backed by a Tuya DP value."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: TuyaVacuumCoordinator,
        entry: ConfigEntry,
        description: TuyaSensorDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{DOMAIN}_{coordinator._device_id}_{description.key}"
        self._attr_suggested_object_id = f"{slugify(entry.title)}_{description.key}"

    @property
    def device_info(self) -> dict:
        return {"identifiers": {(DOMAIN, self.coordinator._device_id)}}

    @property
    def native_value(self) -> Any:
        desc = self.entity_description
        raw  = self.coordinator.dp_state.get(desc.dp_code)
        if raw is None:
            return None
        if desc.value_fn:
            return desc.value_fn(raw)
        return raw
