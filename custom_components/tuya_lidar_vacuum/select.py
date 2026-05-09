"""
Tuya LIDAR Vacuum — Select Platform
=====================================
Exposes enum DP values as HA select entities.
Options are loaded from the device profile at runtime.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import slugify

from .const import DOMAIN
from .coordinator import TuyaVacuumCoordinator

_LOGGER = logging.getLogger(__name__)


@dataclass
class TuyaSelectDescription(SelectEntityDescription):
    dp_code: str = ""


SELECT_DESCRIPTIONS: tuple[TuyaSelectDescription, ...] = (
    TuyaSelectDescription(
        key="mode",
        dp_code="mode",
        name="Cleaning Mode",
        icon="mdi:robot-vacuum",
    ),
    TuyaSelectDescription(
        key="suction",
        dp_code="suction",
        name="Suction Level",
        icon="mdi:fan",
    ),
    TuyaSelectDescription(
        key="cistern",
        dp_code="cistern",
        name="Water Level",
        icon="mdi:water",
    ),
    TuyaSelectDescription(
        key="work_mode",
        dp_code="work_mode",
        name="Work Mode",
        icon="mdi:broom",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: TuyaVacuumCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([
        TuyaVacuumSelect(coordinator, entry, desc)
        for desc in SELECT_DESCRIPTIONS
    ])


class TuyaVacuumSelect(CoordinatorEntity, SelectEntity):
    """A select entity backed by an enum Tuya DP."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: TuyaVacuumCoordinator,
        entry: ConfigEntry,
        description: TuyaSelectDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{DOMAIN}_{coordinator._device_id}_{description.key}"
        self._attr_suggested_object_id = f"{slugify(entry.title)}_{description.key}"
        # Build options from profile at construction time
        self._update_options_from_profile()

    def _update_options_from_profile(self) -> None:
        """Rebuild options and reverse map from the current coordinator profile."""
        # selects maps are {tuya_value: display_label}
        raw_map: dict[str, str] = self.coordinator.profile.selects.get(
            self.entity_description.key, {}
        )
        # _options_map: display_label → tuya_value  (for async_select_option)
        self._options_map: dict[str, str] = {label: tuya for tuya, label in raw_map.items()}
        # _reverse_map: tuya_value → display_label  (for current_option)
        self._reverse_map: dict[str, str] = dict(raw_map)
        self._attr_options = list(self._options_map.keys())

    def _handle_coordinator_update(self) -> None:
        """Called on every coordinator update; refresh options if profile changed."""
        self._update_options_from_profile()
        super()._handle_coordinator_update()

    @property
    def device_info(self) -> dict:
        return {"identifiers": {(DOMAIN, self.coordinator._device_id)}}

    @property
    def current_option(self) -> Optional[str]:
        raw = self.coordinator.dp_state.get(self.entity_description.dp_code)
        return self._reverse_map.get(raw)

    async def async_select_option(self, option: str) -> None:
        tuya_val = self._options_map.get(option)
        if tuya_val is None:
            _LOGGER.warning(
                "Unknown option %s for %s", option, self.entity_description.dp_code
            )
            return
        await self.coordinator.async_send_local_command(
            self.entity_description.dp_code, tuya_val
        )
