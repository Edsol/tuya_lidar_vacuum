"""
Tuya LIDAR Vacuum — Vacuum Platform
=====================================
Implements the HA VacuumEntity with all standard features.
"""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.vacuum import (
    StateVacuumEntity,
    VacuumActivity,
    VacuumEntityFeature,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import slugify

from .const import (
    DOMAIN,
    DP_SWITCH_GO, DP_PAUSE, DP_SWITCH_CHARGE, DP_MODE, DP_SUCTION,
    DP_STATUS, DP_CLEAN_TIME, DP_CLEAN_AREA,
    DP_FAULT, DP_WORK_MODE, DP_MOP_STATE,
    FAN_SPEED_MAP, FAN_SPEED_MAP_REVERSE,
    FAULT_LABELS,
    ATTR_FAULT_CODE, ATTR_FAULT_DESC, ATTR_MOP_INSTALLED,
    ATTR_WORK_MODE, ATTR_ROOMS_DATA, ATTR_MAP_UPDATED,
)
from .coordinator import TuyaVacuumCoordinator

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the vacuum entity from a config entry."""
    coordinator: TuyaVacuumCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([TuyaLidarVacuum(coordinator, entry)], update_before_add=True)


class TuyaLidarVacuum(CoordinatorEntity, StateVacuumEntity):
    """Tuya LIDAR Vacuum entity."""

    _attr_has_entity_name = True
    _attr_name = None   # uses device name as entity name

    _attr_supported_features = (
        VacuumEntityFeature.START
        | VacuumEntityFeature.STOP
        | VacuumEntityFeature.PAUSE
        | VacuumEntityFeature.RETURN_HOME
        | VacuumEntityFeature.LOCATE
        | VacuumEntityFeature.FAN_SPEED
        | VacuumEntityFeature.STATE
    )

    def __init__(self, coordinator: TuyaVacuumCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self._attr_unique_id = f"{DOMAIN}_{coordinator._device_id}_vacuum"
        self._attr_suggested_object_id = slugify(entry.title)
        self._attr_fan_speed_list = list(FAN_SPEED_MAP.keys())

    # ── Device info ────────────────────────────────────────────────────────────

    @property
    def device_info(self) -> dict:
        return {
            "identifiers": {(DOMAIN, self.coordinator._device_id)},
            "name": self._entry.title,
            "manufacturer": "Tuya / Philips",
            "model": "LIDAR Robot Vacuum",
        }

    # ── State ──────────────────────────────────────────────────────────────────

    @property
    def activity(self) -> VacuumActivity:
        profile = self.coordinator.profile
        status = self.coordinator.dp_state.get(DP_STATUS, "")
        if status in profile.status_cleaning:
            return VacuumActivity.CLEANING
        if status in profile.status_returning:
            return VacuumActivity.RETURNING
        if status in profile.status_docked:
            return VacuumActivity.DOCKED
        if status == "paused":
            return VacuumActivity.PAUSED
        fault = int(self.coordinator.dp_state.get(DP_FAULT, 0))
        if fault:
            return VacuumActivity.ERROR
        return VacuumActivity.IDLE

    @property
    def fan_speed(self) -> str:
        raw = self.coordinator.dp_state.get(DP_SUCTION, "normal")
        return FAN_SPEED_MAP_REVERSE.get(raw, "Normal")

    @property
    def status(self) -> str:
        return self.coordinator.dp_state.get(DP_STATUS, "unknown")

    # ── Extra state attributes ─────────────────────────────────────────────────

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        dp  = self.coordinator.dp_state
        attrs: dict[str, Any] = {}

        # Current session stats
        attrs["clean_time_min"]  = dp.get(DP_CLEAN_TIME, 0)
        attrs["clean_area_m2"]   = dp.get(DP_CLEAN_AREA, 0)

        # Fault info
        fault = int(dp.get(DP_FAULT, 0))
        attrs[ATTR_FAULT_CODE] = fault
        attrs[ATTR_FAULT_DESC] = _decode_fault(fault)

        # Mop state
        attrs[ATTR_MOP_INSTALLED] = dp.get(DP_MOP_STATE, "none") == "installed"
        attrs[ATTR_WORK_MODE]     = dp.get(DP_WORK_MODE, "both_work")

        # Rooms list (for automation use)
        if self.coordinator.map_data:
            attrs[ATTR_ROOMS_DATA] = [
                {
                    "id":   r.id,
                    "name": r.name,
                    "color": "#%02x%02x%02x" % r.color_rgb,
                }
                for r in self.coordinator.map_data.rooms
            ]
            import datetime
            if self.coordinator.map_updated_at:
                attrs[ATTR_MAP_UPDATED] = datetime.datetime.fromtimestamp(
                    self.coordinator.map_updated_at
                ).isoformat()

        return attrs

    # ── Commands ───────────────────────────────────────────────────────────────

    async def async_start(self) -> None:
        """Start or resume cleaning."""
        await self.coordinator.async_send_local_command(DP_SWITCH_GO, True)

    async def async_stop(self, **kwargs) -> None:
        """Stop cleaning (send to pause state)."""
        await self.coordinator.async_send_local_command(DP_SWITCH_GO, False)

    async def async_pause(self) -> None:
        """Pause cleaning."""
        await self.coordinator.async_send_local_command(DP_PAUSE, True)

    async def async_return_to_base(self, **kwargs) -> None:
        """Send robot back to charging dock."""
        await self.coordinator.async_send_local_command(DP_SWITCH_CHARGE, True)

    async def async_locate(self, **kwargs) -> None:
        """Play sound to locate the robot."""
        await self.coordinator.async_send_local_command("seek", True)

    async def async_set_fan_speed(self, fan_speed: str, **kwargs) -> None:
        """Set fan/suction speed."""
        tuya_value = FAN_SPEED_MAP.get(fan_speed, "normal")
        await self.coordinator.async_send_local_command(DP_SUCTION, tuya_value)


def _decode_fault(fault_code: int) -> str:
    """Decode a fault bitmap into a human-readable description."""
    if fault_code == 0:
        return "OK"
    active = [
        label for bit, label in FAULT_LABELS.items()
        if fault_code & (1 << bit)
    ]
    return ", ".join(active) if active else f"Unknown fault ({fault_code})"
