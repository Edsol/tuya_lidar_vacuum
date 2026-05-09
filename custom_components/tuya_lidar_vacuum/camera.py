"""
Tuya LIDAR Vacuum — Camera Platform
=====================================
Exposes the rendered map PNG as a HA camera entity.
The image is refreshed every MAP_UPDATE_INTERVAL_SECONDS (default 60s).
"""

from __future__ import annotations

import logging
from typing import Optional

from homeassistant.components.camera import Camera, CameraEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import slugify

from .const import DOMAIN
from .coordinator import TuyaVacuumCoordinator
from .map.renderer import _render_error_image

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: TuyaVacuumCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([TuyaVacuumMapCamera(coordinator, entry)])


class TuyaVacuumMapCamera(CoordinatorEntity, Camera):
    """Camera entity showing the vacuum map image."""

    _attr_has_entity_name = True
    _attr_name = "Map"
    _attr_is_recording = False
    _attr_is_streaming = False
    _attr_brand = "Tuya"
    _attr_motion_detection_enabled = False
    _attr_frame_interval = 0.5  # max 2 frame/s (evita chiamate continue alla camera)

    def __init__(self, coordinator: TuyaVacuumCoordinator, entry: ConfigEntry) -> None:
        CoordinatorEntity.__init__(self, coordinator)
        Camera.__init__(self)
        self._entry = entry
        self._attr_unique_id = f"{DOMAIN}_{coordinator._device_id}_map"
        self._attr_suggested_object_id = f"{slugify(entry.title)}_map"
        self._last_image: Optional[bytes] = None

    @property
    def device_info(self) -> dict:
        return {
            "identifiers": {(DOMAIN, self.coordinator._device_id)},
        }

    @property
    def extra_state_attributes(self) -> dict:
        attrs = {}
        if self.coordinator.map_data:
            md = self.coordinator.map_data
            attrs["map_width_px"]    = md.width
            attrs["map_height_px"]   = md.height
            attrs["resolution_mm"]   = md.resolution_mm
            attrs["rooms"]           = [r.name for r in md.active_rooms]
        if self.coordinator.map_updated_at:
            import datetime
            attrs["last_updated"] = datetime.datetime.fromtimestamp(
                self.coordinator.map_updated_at
            ).isoformat()
        return attrs

    async def async_camera_image(
        self,
        width: Optional[int] = None,
        height: Optional[int] = None,
    ) -> Optional[bytes]:
        """Return current map image as PNG bytes."""
        if self.coordinator.map_image:
            return self.coordinator.map_image
        # Return placeholder if no map available yet
        return _render_error_image(scale=3)
