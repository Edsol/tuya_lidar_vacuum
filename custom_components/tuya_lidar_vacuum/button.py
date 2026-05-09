"""
Tuya LIDAR Vacuum — Button Platform
=====================================
Momentary actions: locate robot, reset consumables.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import slugify

from .const import DOMAIN
from .coordinator import TuyaVacuumCoordinator

_LOGGER = logging.getLogger(__name__)


@dataclass
class TuyaButtonDescription(ButtonEntityDescription):
    dp_code: str = ""
    dp_value: Any = True


BUTTON_DESCRIPTIONS: tuple[TuyaButtonDescription, ...] = (
    TuyaButtonDescription(
        key="seek",
        dp_code="seek",
        dp_value=True,
        name="Locate Robot",
        icon="mdi:map-marker-radius",
    ),
    TuyaButtonDescription(
        key="reset_edge_brush",
        dp_code="edge_brush_life_reset",
        dp_value=True,
        name="Reset Side Brush",
        icon="mdi:brush",
    ),
    TuyaButtonDescription(
        key="reset_roll_brush",
        dp_code="roll_brush_life_reset",
        dp_value=True,
        name="Reset Main Brush",
        icon="mdi:brush-variant",
    ),
    TuyaButtonDescription(
        key="reset_filter",
        dp_code="filter_reset",
        dp_value=True,
        name="Reset Filter",
        icon="mdi:air-filter",
    ),
    TuyaButtonDescription(
        key="reset_rag",
        dp_code="rag_life_reset",
        dp_value=True,
        name="Reset Mop",
        icon="mdi:water-outline",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: TuyaVacuumCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([
        TuyaVacuumButton(coordinator, entry, desc)
        for desc in BUTTON_DESCRIPTIONS
    ])


class TuyaVacuumButton(CoordinatorEntity, ButtonEntity):
    """A button entity that sends a single DP command when pressed."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: TuyaVacuumCoordinator,
        entry: ConfigEntry,
        description: TuyaButtonDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{DOMAIN}_{coordinator._device_id}_{description.key}"
        self._attr_suggested_object_id = f"{slugify(entry.title)}_{description.key}"

    @property
    def device_info(self) -> dict:
        return {"identifiers": {(DOMAIN, self.coordinator._device_id)}}

    async def async_press(self) -> None:
        desc = self.entity_description
        await self.coordinator.async_send_local_command(desc.dp_code, desc.dp_value)
