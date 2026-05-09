"""
Tuya LIDAR Vacuum — Number Platform
=====================================
Numeric DP values: volume, sweep count.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from homeassistant.components.number import (
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import slugify

from .const import DOMAIN
from .coordinator import TuyaVacuumCoordinator

_LOGGER = logging.getLogger(__name__)


@dataclass
class TuyaNumberDescription(NumberEntityDescription):
    dp_code: str = ""


NUMBER_DESCRIPTIONS: tuple[TuyaNumberDescription, ...] = (
    TuyaNumberDescription(
        key="volume",
        dp_code="volume_set",
        name="Volume",
        icon="mdi:volume-high",
        native_min_value=0,
        native_max_value=100,
        native_step=10,
        mode=NumberMode.SLIDER,
    ),
    TuyaNumberDescription(
        key="sweep_count",
        dp_code="sweep_count",
        name="Sweep Passes",
        icon="mdi:repeat",
        native_min_value=1,
        native_max_value=5,
        native_step=1,
        mode=NumberMode.BOX,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: TuyaVacuumCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([
        TuyaVacuumNumber(coordinator, entry, desc)
        for desc in NUMBER_DESCRIPTIONS
    ])


class TuyaVacuumNumber(CoordinatorEntity, NumberEntity):
    """A number entity backed by a numeric Tuya DP."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: TuyaVacuumCoordinator,
        entry: ConfigEntry,
        description: TuyaNumberDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{DOMAIN}_{coordinator._device_id}_{description.key}"
        self._attr_suggested_object_id = f"{slugify(entry.title)}_{description.key}"

    @property
    def device_info(self) -> dict:
        return {"identifiers": {(DOMAIN, self.coordinator._device_id)}}

    @property
    def native_value(self) -> float | None:
        val = self.coordinator.dp_state.get(self.entity_description.dp_code)
        return float(val) if val is not None else None

    @property
    def available(self) -> bool:
        return (
            super().available
            and self.entity_description.dp_code in self.coordinator.dp_state
        )

    async def async_set_native_value(self, value: float) -> None:
        await self.coordinator.async_send_local_command(
            self.entity_description.dp_code, int(value)
        )
