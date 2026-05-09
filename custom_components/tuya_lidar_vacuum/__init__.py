"""
Tuya LIDAR Vacuum — Home Assistant Integration
================================================
Provides full integration for Tuya-based LIDAR robot vacuums (category: sd).

Tested devices:
  - Philips Homerun XU7100 / Dustin 7100 (firmware 4.6.49.40.22R)

Should work with other Tuya OEM LIDAR vacuums sharing the same firmware
(product_id: gdp2ihyaiciy0f21 or compatible).

Architecture:
  - Local polling via tinytuya (primary, fast, LAN-only)
  - Cloud polling via Tuya API (fallback, also used for map + commands)
  - Map rendered from cloud-downloaded binary file (MRPT format)

Platforms:
  vacuum  — main entity (start/stop/pause/return/locate/fan_speed)
  camera  — live map image (updated every 60s from cloud)
  sensor  — battery, status, clean time, clean area, consumables, fault
  select  — cleaning mode, suction level, water level, work mode
  switch  — do not disturb, auto-empty, mop, auto-boost, y-mop, vibration
  button  — locate, reset consumables
  number  — volume
"""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ConfigEntryNotReady
import homeassistant.helpers.config_validation as cv
import homeassistant.helpers.device_registry as dr
import voluptuous as vol

from .const import (
    DOMAIN, PLATFORMS,
    CONF_DEVICE_ID,
    SERVICE_CLEAN_ROOM, SERVICE_REFRESH_MAP,
    ATTR_ROOM_ID, ATTR_CLEAN_TIMES,
)
from .coordinator import TuyaVacuumCoordinator

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Set up the integration from YAML (not supported — config flow only)."""
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up a config entry (called when integration is added or HA restarts)."""
    hass.data.setdefault(DOMAIN, {})

    coordinator = TuyaVacuumCoordinator(hass, entry)

    # Load persisted DP mapping so local polling works even without internet
    await coordinator.async_load_dp_mapping()

    # Initial data fetch — raises ConfigEntryNotReady if both local and cloud fail
    try:
        await coordinator.async_config_entry_first_refresh()
    except Exception as exc:
        raise ConfigEntryNotReady(f"Could not fetch initial data: {exc}") from exc

    hass.data[DOMAIN][entry.entry_id] = coordinator

    # Forward setup to all platforms
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # Register integration-level services
    _register_services(hass, coordinator)

    # Start background push listener after HA has finished booting, so it does
    # not block the bootstrap task tracker.
    async def _start_listener_after_boot(_event=None) -> None:
        await coordinator.async_start_listener()

    if hass.is_running:
        await coordinator.async_start_listener()
    else:
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, _start_listener_after_boot)

    # Reload entry when options change
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    coordinator: TuyaVacuumCoordinator = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    if coordinator:
        await coordinator.async_stop_listener()

    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        hass.data[DOMAIN].pop(entry.entry_id, None)
        # Remove services if no more entries
        if not hass.data[DOMAIN]:
            _unregister_services(hass)
    return unloaded


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload the entry when options are updated."""
    await hass.config_entries.async_reload(entry.entry_id)


# ── Services ───────────────────────────────────────────────────────────────────

def _register_services(hass: HomeAssistant, coordinator: TuyaVacuumCoordinator) -> None:
    """Register custom services for the integration."""

    # ── clean_room ─────────────────────────────────────────────────────────────
    # ALLOW_EXTRA lets entity_id / device_id / area_id pass through schema
    # validation regardless of whether HA puts them in call.data or call.target.
    CLEAN_ROOM_SCHEMA = vol.Schema({
        vol.Required(ATTR_ROOM_ID): vol.All(
            vol.Any(int, [int]),
        ),
        vol.Optional(ATTR_CLEAN_TIMES, default=1): vol.All(int, vol.Range(min=1, max=5)),
    }, extra=vol.ALLOW_EXTRA)

    async def handle_clean_room(call: ServiceCall) -> None:
        entry_id = _entry_id_from_target(hass, call)
        if not entry_id:
            _LOGGER.error("clean_room: could not resolve target to a config entry")
            return
        coord: TuyaVacuumCoordinator = hass.data[DOMAIN].get(entry_id)
        if not coord:
            return
        room_id = call.data[ATTR_ROOM_ID]
        room_ids = room_id if isinstance(room_id, list) else [room_id]
        clean_times = call.data.get(ATTR_CLEAN_TIMES, 1)
        _LOGGER.info("clean_room: rooms=%s times=%d", room_ids, clean_times)
        await coord._cloud.clean_rooms(coord._device_id, room_ids, clean_times)

    # ── refresh_map ────────────────────────────────────────────────────────────
    # ALLOW_EXTRA: HA may inject entity_id / device_id into call.data
    REFRESH_MAP_SCHEMA = vol.Schema({}, extra=vol.ALLOW_EXTRA)

    async def handle_refresh_map(call: ServiceCall) -> None:
        entry_id = _entry_id_from_target(hass, call)
        if not entry_id:
            _LOGGER.error("refresh_map: could not resolve target to a config entry")
            return
        coord: TuyaVacuumCoordinator = hass.data[DOMAIN].get(entry_id)
        if coord:
            await coord.async_force_map_refresh()

    if not hass.services.has_service(DOMAIN, SERVICE_CLEAN_ROOM):
        hass.services.async_register(
            DOMAIN, SERVICE_CLEAN_ROOM, handle_clean_room, schema=CLEAN_ROOM_SCHEMA
        )

    if not hass.services.has_service(DOMAIN, SERVICE_REFRESH_MAP):
        hass.services.async_register(
            DOMAIN, SERVICE_REFRESH_MAP, handle_refresh_map, schema=REFRESH_MAP_SCHEMA
        )


def _unregister_services(hass: HomeAssistant) -> None:
    """Remove services when the last entry is removed."""
    for service in (SERVICE_CLEAN_ROOM, SERVICE_REFRESH_MAP):
        if hass.services.has_service(DOMAIN, service):
            hass.services.async_remove(DOMAIN, service)


def _entry_id_from_target(hass: HomeAssistant, call: ServiceCall) -> str | None:
    """
    Resolve a service call target to a config entry_id.

    HA versions differ on whether targeting fields end up in call.target or
    call.data, so we check both sources.
    """
    # Modern HA: targets in call.target
    target = getattr(call, "target", None) or {}
    # Older / alternative: targets may also appear in call.data
    data = getattr(call, "data", {}) or {}

    def _as_list(val):
        if not val:
            return []
        return val if isinstance(val, list) else [val]

    entity_ids = _as_list(target.get("entity_id") or data.get("entity_id"))
    device_ids  = _as_list(target.get("device_id") or data.get("device_id"))

    for eid in entity_ids:
        entry_id = _entry_id_from_entity(hass, eid)
        if entry_id:
            return entry_id

    for did in device_ids:
        entry_id = _entry_id_from_device(hass, did)
        if entry_id:
            return entry_id

    # Last resort: return the first (and usually only) coordinator registered
    entries = hass.data.get(DOMAIN, {})
    if len(entries) == 1:
        return next(iter(entries))

    return None


def _entry_id_from_entity(hass: HomeAssistant, entity_id: str) -> str | None:
    """Resolve a vacuum entity_id to a config entry_id."""
    from homeassistant.helpers import entity_registry as er
    registry = er.async_get(hass)
    entry = registry.async_get(entity_id)
    return entry.config_entry_id if entry else None


def _entry_id_from_device(hass: HomeAssistant, device_id: str) -> str | None:
    """Resolve a device_id to a config entry_id belonging to this integration."""
    registry = dr.async_get(hass)
    device = registry.async_get(device_id)
    if device:
        for entry_id in device.config_entries:
            if entry_id in hass.data.get(DOMAIN, {}):
                return entry_id
    return None
