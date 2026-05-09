"""
Tuya LIDAR Vacuum — Switch Platform
=====================================
Exposes boolean DP values as HA switch entities.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import slugify

from .const import DOMAIN
from .coordinator import TuyaVacuumCoordinator

_LOGGER = logging.getLogger(__name__)


@dataclass
class TuyaSwitchDescription(SwitchEntityDescription):
    dp_code: str = ""


SWITCH_DESCRIPTIONS: tuple[TuyaSwitchDescription, ...] = (
    TuyaSwitchDescription(
        key="do_not_disturb",
        dp_code="do_not_disturb",
        name="Do Not Disturb",
        icon="mdi:bell-off-outline",
    ),
    TuyaSwitchDescription(
        key="dust_collection",
        dp_code="dust_collection_switch",
        name="Auto Empty Dock",
        icon="mdi:delete-circle-outline",
    ),
    TuyaSwitchDescription(
        key="break_clean",
        dp_code="break_clean",
        name="Resume Interrupted Clean",
        icon="mdi:play-pause",
    ),
    TuyaSwitchDescription(
        key="auto_boost",
        dp_code="auto_boost",
        name="Carpet Boost",
        icon="mdi:rug",
    ),
    TuyaSwitchDescription(
        key="child_lock",
        dp_code="child_lock",
        name="Child Lock",
        icon="mdi:lock-outline",
    ),
    TuyaSwitchDescription(
        key="y_mop",
        dp_code="y_mop",
        name="Y-Pattern Mopping",
        icon="mdi:vector-line",
    ),
    TuyaSwitchDescription(
        key="vibration",
        dp_code="vibration_switch",
        name="Mop Vibration",
        icon="mdi:vibrate",
    ),
    TuyaSwitchDescription(
        key="customize_mode",
        dp_code="customize_mode_switch",
        name="Custom Mode",
        icon="mdi:tune",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: TuyaVacuumCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([
        TuyaVacuumSwitch(coordinator, entry, desc)
        for desc in SWITCH_DESCRIPTIONS
    ])


class TuyaVacuumSwitch(CoordinatorEntity, SwitchEntity):
    """A switch entity backed by a boolean Tuya DP."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: TuyaVacuumCoordinator,
        entry: ConfigEntry,
        description: TuyaSwitchDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{DOMAIN}_{coordinator._device_id}_{description.key}"
        self._attr_suggested_object_id = f"{slugify(entry.title)}_{description.key}"

    @property
    def device_info(self) -> dict:
        return {"identifiers": {(DOMAIN, self.coordinator._device_id)}}

    @property
    def is_on(self) -> bool:
        return bool(self.coordinator.dp_state.get(self.entity_description.dp_code, False))

    async def async_turn_on(self, **kwargs) -> None:
        await self.coordinator.async_send_local_command(
            self.entity_description.dp_code, True
        )

    async def async_turn_off(self, **kwargs) -> None:
        await self.coordinator.async_send_local_command(
            self.entity_description.dp_code, False
        )
