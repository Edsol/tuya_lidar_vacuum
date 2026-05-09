"""
Tuya LIDAR Vacuum — Data Update Coordinator
=============================================
Central hub that collects data from both local (tinytuya) and cloud sources
and makes it available to all platform entities.

Architecture:
  ┌─────────────────────────────────────────┐
  │           DataUpdateCoordinator          │
  │                                         │
  │  Primary:  tinytuya (LAN, fast ~10s)    │
  │  Fallback: Tuya Cloud API  (~30s)       │
  │  Map:      Cloud API       (~60s)       │
  │  Push:     tinytuya listen (LAN, async) │
  └─────────────────────────────────────────┘

The coordinator owns:
  - dp_state:   dict of {dp_code: value} from the most recent poll
  - map_data:   MapData from the last successful map download
  - map_image:  PNG bytes ready for the camera entity
  - rooms:      List[RoomInfo] from the last parsed map
"""

from __future__ import annotations

import asyncio
import base64
import logging
import struct
import time
from datetime import timedelta
from typing import Any, Optional

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    DOMAIN,
    CONF_DEVICE_ID, CONF_HOST, CONF_LOCAL_KEY, CONF_PROTOCOL,
    CONF_ACCESS_ID, CONF_ACCESS_SECRET, CONF_CLOUD_REGION,
    SCAN_INTERVAL_LOCAL_SECONDS, SCAN_INTERVAL_CLOUD_SECONDS,
    MAP_UPDATE_INTERVAL_SECONDS,
    DP_STATUS, DP_BATTERY, DP_CLEAN_AREA, DP_CLEAN_TIME,
    DP_REQUEST,
    CLEANING_STATUSES,
)
from .device_profile import DeviceProfile, load_profile, DEFAULT_PROFILE
from .map import MapData, RoomInfo, parse_map, render_map, TuyaCloudClient

_LOGGER = logging.getLogger(__name__)


class TuyaVacuumCoordinator(DataUpdateCoordinator):
    """Manages data fetching for a single Tuya LIDAR vacuum device."""

    def __init__(self, hass: HomeAssistant, config_entry) -> None:
        self.hass         = hass
        self.entry        = config_entry
        self._device_id   = config_entry.data[CONF_DEVICE_ID]
        self._host        = config_entry.data.get(CONF_HOST, "")
        self._local_key   = config_entry.data.get(CONF_LOCAL_KEY, "")
        self._protocol    = config_entry.data.get(CONF_PROTOCOL, "3.3")

        # Cloud client (used for map + command fallback)
        self._cloud = TuyaCloudClient(
            access_id     = config_entry.data[CONF_ACCESS_ID],
            access_secret = config_entry.data[CONF_ACCESS_SECRET],
            region        = config_entry.data.get(CONF_CLOUD_REGION, "eu"),
        )

        # Device profile — starts with the built-in default (no file I/O),
        # replaced by the real profile on the first async update.
        self.profile: DeviceProfile = DEFAULT_PROFILE

        # State
        self.dp_state:   dict[str, Any] = {}
        self.map_data:   Optional[MapData] = None
        self.map_image:  Optional[bytes]   = None
        self.map_updated_at: float         = 0.0
        # No-go zones: list of (x1_mm, y1_mm, x2_mm, y2_mm).
        # Parsed from DP15 opcode 0x39; persisted between map refreshes.
        self._no_go_zones: list[tuple[int,int,int,int]] = []
        # Room currently being cleaned, updated from DP15 opcode 0x53 push.
        # None = unknown/docked, int = room.id (0-based)
        self.current_room_id: Optional[int] = None
        self._local_available: bool        = False
        # Separate flag for command capability: a device may respond to status
        # polls but reject set_value() (e.g. older protocol, firewall rule).
        # Set False on command failure, True when poll succeeds (device reachable).
        self._local_cmd_available: bool    = True
        self._last_map_check: float        = 0.0
        self._last_cloud_poll: float       = 0.0
        self._tinytuya_device              = None
        # Background push listener (separate persistent connection)
        self._listener_device              = None
        self._listener_task: Optional[asyncio.Task] = None
        self._listener_stop: bool          = False
        # Maps numeric DP id (as str) → code name, built via cross-reference
        self._dp_id_to_code: dict[str, str] = {}
        # Persistent storage for the mapping (survives restarts without internet)
        self._store: Store = Store(
            hass, version=1,
            key=f"{DOMAIN}.dp_mapping.{self._device_id}",
        )

        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{self._device_id}",
            update_interval=timedelta(seconds=SCAN_INTERVAL_LOCAL_SECONDS),
        )

    # ── tinytuya setup ─────────────────────────────────────────────────────────

    def _get_tinytuya_device(self):
        """
        Lazily create a tinytuya Device instance.

        tinytuya is an optional local transport.  If unavailable or if the
        device IP is not configured, we fall back to cloud polling.
        """
        if self._tinytuya_device is not None:
            return self._tinytuya_device

        if not self._host or not self._local_key:
            return None

        try:
            import tinytuya  # pylint: disable=import-outside-toplevel
            dev = tinytuya.Device(self._device_id, self._host, self._local_key)
            dev.set_version(float(self._protocol))
            dev.set_socketPersistent(False)
            dev.set_socketTimeout(5)
            self._tinytuya_device = dev
            _LOGGER.debug("tinytuya device created for %s @ %s", self._device_id, self._host)
        except ImportError:
            _LOGGER.warning(
                "tinytuya not installed — local polling disabled. "
                "Install it: pip install tinytuya"
            )
        except Exception as exc:
            _LOGGER.warning("Could not create tinytuya device: %s", exc)

        return self._tinytuya_device

    # ── Push listener (tinytuya persistent connection) ────────────────────────

    def _get_listener_device(self):
        """Create a dedicated tinytuya Device for the push listener."""
        if self._listener_device is not None:
            return self._listener_device
        if not self._host or not self._local_key:
            return None
        try:
            import tinytuya
            dev = tinytuya.Device(self._device_id, self._host, self._local_key)
            dev.set_version(float(self._protocol))
            dev.set_socketPersistent(True)
            dev.set_socketTimeout(2)      # short timeout so receive() returns quickly
            dev.set_socketNODELAY(True)
            self._listener_device = dev
        except Exception as exc:
            _LOGGER.debug("Listener device creation failed: %s", exc)
        return self._listener_device

    async def async_start_listener(self) -> None:
        """Start the background push listener task."""
        if not self._host or not self._local_key:
            return
        self._listener_stop = False
        # Use create_task on the running loop directly so HA bootstrap does not
        # wait for this task to complete before finishing startup.
        self._listener_task = asyncio.get_event_loop().create_task(
            self._listener_loop(), name=f"tuya_vacuum_listener_{self._device_id}"
        )
        _LOGGER.debug("Push listener started")

    async def async_stop_listener(self) -> None:
        """Stop the background push listener task."""
        self._listener_stop = True
        if self._listener_task:
            self._listener_task.cancel()
            try:
                await self._listener_task
            except asyncio.CancelledError:
                pass
            self._listener_task = None
        if self._listener_device:
            try:
                self._listener_device.close()
            except Exception:
                pass
            self._listener_device = None
        _LOGGER.debug("Push listener stopped")

    async def _listener_loop(self) -> None:
        """
        Background loop that reads push messages from the robot via LAN.

        The robot sends unsolicited DP updates (status changes, command_trans
        payloads) as TCP frames on the tinytuya persistent connection.
        receive() blocks for up to socketTimeout seconds then returns None.
        We run it in an executor thread so the event loop stays unblocked.
        """
        consecutive_errors = 0
        while not self._listener_stop:
            dev = self._get_listener_device()
            if dev is None:
                await asyncio.sleep(30)
                continue
            try:
                msg = await self.hass.async_add_executor_job(dev.receive)
                consecutive_errors = 0
                if msg is None:
                    continue
                dps = getattr(msg, "dps", None)
                if not dps and isinstance(msg, dict):
                    dps = msg.get("dps")
                if not dps:
                    continue

                _LOGGER.debug("Push message received: %s", dps)
                await self._process_push_dps(dps)

            except asyncio.CancelledError:
                break
            except Exception as exc:
                consecutive_errors += 1
                _LOGGER.debug("Push listener error #%d: %s", consecutive_errors, exc)
                # Reset the listener device so next iteration reconnects
                if self._listener_device:
                    try:
                        self._listener_device.close()
                    except Exception:
                        pass
                    self._listener_device = None
                # Back off exponentially up to 60s
                backoff = min(2 ** consecutive_errors, 60)
                await asyncio.sleep(backoff)

    async def _process_push_dps(self, dps: dict) -> None:
        """
        Handle a dict of {numeric_id_or_code: value} from a push message.

        Translates numeric IDs using the existing mapping, updates dp_state,
        and triggers a map re-render if path-relevant DPs changed.
        """
        translated: dict[str, Any] = {}
        for dp_id_str, value in dps.items():
            code = self._dp_id_to_code.get(str(dp_id_str), str(dp_id_str))
            translated[code] = value

        if not translated:
            return

        self.dp_state.update(translated)

        # Check for command_trans — may contain no-go zones or room list
        ct_value = translated.get("command_trans")
        if ct_value:
            zones = self._parse_nogo_zones(ct_value)
            if zones is not None:
                self._no_go_zones = zones
                _LOGGER.debug("Push: updated no-go zones: %d zones", len(zones))
            active_room = self._parse_active_room(ct_value)
            if active_room is not None:
                if active_room != self.current_room_id:
                    _LOGGER.debug("Push: robot now cleaning room_id=%d", active_room)
                self.current_room_id = active_room
            elif not self.is_cleaning:
                self.current_room_id = None

        # Check for path_data push
        path_value = translated.get("path_data")
        if path_value:
            _LOGGER.warning("Push: path_data received! raw=%s",
                            str(path_value)[:120])

        # Notify entities of updated state
        self.async_update_listeners()

    # ── Room list parsing (DP15 opcode 0x53) ─────────────────────────────────

    @staticmethod
    def _parse_active_room(value: Any) -> Optional[int]:
        """
        Decode a DP15 (command_trans) value as a room list message (opcode 0x53).

        Each room entry is 12 bytes:
          [0]  room_id (0-based)
          [1]  active flag: 1 = currently being cleaned, 0 = idle
          ...  (remaining bytes are counters/config, not needed here)

        Returns the room_id of the active room, or None if no room is active
        or the payload is not a room list message.
        """
        if not isinstance(value, (str, bytes, bytearray)):
            return None
        try:
            data = base64.b64decode(value) if isinstance(value, str) else bytes(value)
        except Exception:
            return None
        if len(data) < 7 or data[0] != 0xAA or data[3] != 0x53:
            return None
        n_rooms = data[5]
        entry_size = 12
        body = data[6:-1]
        if len(body) < n_rooms * entry_size:
            return None
        for i in range(n_rooms):
            off = i * entry_size
            room_id = body[off]
            active  = body[off + 1]
            if active == 1:
                return int(room_id)
        return None

    # ── No-go zone parsing ────────────────────────────────────────────────────

    @staticmethod
    def _parse_nogo_zones(value: Any) -> Optional[list[tuple[int,int,int,int]]]:
        """
        Try to decode a DP15 (command_trans) value as a no-go zone message.

        Returns list of (x1_mm, y1_mm, x2_mm, y2_mm) if the payload has
        opcode 0x39, otherwise None.  Coordinates are signed int16 BE.
        """
        if not isinstance(value, (str, bytes, bytearray)):
            return None
        try:
            data = base64.b64decode(value) if isinstance(value, str) else bytes(value)
        except Exception:
            return None
        # Minimum: AA len_hi len_lo 0x39 0x01 n_zones + checksum = 7 bytes
        if len(data) < 7 or data[0] != 0xAA:
            return None
        if data[3] != 0x39:
            _LOGGER.debug(
                "DP15 opcode=0x%02X (expected 0x39 for no-go zones)", data[3]
            )
            return None
        n_zones = data[5]
        zones: list[tuple[int,int,int,int]] = []
        for i in range(n_zones):
            offset = 6 + i * 8
            if offset + 8 > len(data) - 1:
                break
            x1, y1, x2, y2 = struct.unpack_from(">hhhh", data, offset)
            zones.append((x1, y1, x2, y2))
        _LOGGER.debug("Parsed %d no-go zones from DP15", len(zones))
        return zones

    # ── DP id → code mapping (with persistence) ───────────────────────────────

    async def async_load_dp_mapping(self) -> None:
        """Load cached DP mapping from disk. Called once at startup."""
        data = await self._store.async_load()
        if data:
            self._dp_id_to_code = data
            _LOGGER.debug("DP mapping loaded from disk: %d entries", len(data))

    async def _save_dp_mapping(self) -> None:
        """Persist the current DP mapping to disk."""
        await self._store.async_save(self._dp_id_to_code)

    def _extend_dp_mapping(
        self, local_raw: dict[str, Any], cloud_data: dict[str, Any]
    ) -> None:
        """
        Cross-reference local numeric IDs with cloud code names by value.
        A match is accepted only when the value is unique in the local data,
        to avoid false positives on common values like False or 0.
        """
        # value_key → list of local DP ids that have that value
        value_to_ids: dict[tuple, list[str]] = {}
        for dp_id, value in local_raw.items():
            key = (type(value).__name__, repr(value))
            value_to_ids.setdefault(key, []).append(dp_id)

        already_mapped = set(self._dp_id_to_code.values())
        matched = 0
        for code, value in cloud_data.items():
            if code in already_mapped:
                continue
            key = (type(value).__name__, repr(value))
            ids = value_to_ids.get(key, [])
            if len(ids) == 1:  # unique value → safe to map
                self._dp_id_to_code[ids[0]] = code
                already_mapped.add(code)
                matched += 1

        if matched:
            _LOGGER.debug(
                "DP mapping extended: +%d → %d total", matched, len(self._dp_id_to_code)
            )
            self.hass.async_create_task(self._save_dp_mapping())

    # ── Core update ────────────────────────────────────────────────────────────

    async def _load_device_profile(self) -> None:
        """
        Fetch product_id from the cloud and load the matching profile.
        Called once from _async_update_data when profile is still default.
        """
        try:
            info = await self._cloud.get_device_info(self._device_id)
            product_id = info.get("product_id", "")
            if product_id:
                # load_profile reads from disk — run in executor to avoid
                # blocking the event loop (HA asyncio strict mode requirement).
                self.profile = await self.hass.async_add_executor_job(
                    load_profile, product_id
                )
                _LOGGER.info(
                    "Device profile loaded: product_id=%s display_name=%s",
                    self.profile.product_id, self.profile.display_name,
                )
            else:
                _LOGGER.warning(
                    "get_device_info returned no product_id — keeping default profile"
                )
        except Exception as exc:
            _LOGGER.warning("Could not load device profile: %s", exc)

    async def _async_update_data(self) -> dict[str, Any]:
        """
        Called by HA on every update_interval tick.

        Strategy:
          - Local (tinytuya) polled every tick for fresh values.
          - Cloud status polled every SCAN_INTERVAL_CLOUD_SECONDS to obtain
            code-named data; also used to build the numeric→code mapping.
          - Merged result: cloud data provides code names, local data provides
            the freshest values for every DP whose id has been mapped.
        """
        now = time.time()

        # Load device-specific profile once (only while still on the default)
        if self.profile.product_id == "default":
            await self._load_device_profile()

        # 1. Local poll — always (fast, LAN)
        local_raw = await self._poll_local_raw()  # {numeric_id_str: value}

        # 2. Cloud poll — periodically for code names + mapping construction
        cloud_data: dict[str, Any] = {}
        if now - self._last_cloud_poll >= SCAN_INTERVAL_CLOUD_SECONDS:
            cloud_data = await self._poll_cloud()   # {code_name: value}
            if cloud_data:
                self._last_cloud_poll = now

        # 3. Extend id→code mapping when both sources are available
        if local_raw and cloud_data:
            self._extend_dp_mapping(local_raw, cloud_data)

        # 4. Build merged dp_state:
        #    • start from cloud data (authoritative code names)
        #    • overlay translated local values (fresher)
        #    • keep untranslated numeric keys as fallback (won't be read by entities)
        merged: dict[str, Any] = dict(cloud_data)
        for dp_id_str, value in local_raw.items():
            code = self._dp_id_to_code.get(dp_id_str, dp_id_str)
            merged[code] = value

        if merged:
            self.dp_state.update(merged)

        # 4b. Extract no-go zones and active room from command_trans (DP15)
        ct_value = merged.get("command_trans") or self.dp_state.get("command_trans")
        if ct_value:
            zones = self._parse_nogo_zones(ct_value)
            if zones is not None:
                self._no_go_zones = zones
            active_room = self._parse_active_room(ct_value)
            if active_room is not None:
                self.current_room_id = active_room
            elif not self.is_cleaning:
                self.current_room_id = None

        # 5. Refresh map image if due
        await self._maybe_refresh_map()

        if not self.dp_state:
            raise UpdateFailed("No data received from local or cloud")

        return dict(self.dp_state)

    # ── Local polling ──────────────────────────────────────────────────────────

    async def _poll_local_raw(self) -> dict[str, Any]:
        """Poll device over LAN. Returns {numeric_id_str: value} or {}."""
        dev = self._get_tinytuya_device()
        if dev is None:
            return {}

        try:
            result = await self.hass.async_add_executor_job(self._tinytuya_status)
            if result and "dps" in result:
                raw = {str(k): v for k, v in result["dps"].items()}
                self._local_available = True
                # Device responded to a poll → assume it can accept commands too.
                # (Will be reset to False again if a command actually fails.)
                self._local_cmd_available = True
                _LOGGER.debug("Local poll OK: %d DPs", len(raw))
                return raw
        except Exception as exc:
            _LOGGER.debug("Local poll failed: %s", exc)
            self._local_available = False

        return {}

    def _tinytuya_status(self) -> dict:
        """Blocking tinytuya status call — run in executor."""
        dev = self._tinytuya_device
        if dev is None:
            return {}
        try:
            result = dev.status()
            return result or {}
        except Exception as exc:
            _LOGGER.debug("tinytuya.status() raised: %s", exc)
            return {}

    # ── Cloud polling ──────────────────────────────────────────────────────────

    async def _poll_cloud(self) -> dict[str, Any]:
        """
        Poll device status via Tuya Cloud API.
        Returns dict of {dp_code: value}.
        """
        try:
            dp_list = await self._cloud.get_device_status(self._device_id)
            if dp_list:
                result = {dp["code"]: dp["value"] for dp in dp_list}
                _LOGGER.debug("Cloud poll OK: %d DPs", len(result))
                return result
        except Exception as exc:
            _LOGGER.warning("Cloud poll failed: %s", exc)
        return {}

    # ── Map refresh ────────────────────────────────────────────────────────────

    async def _maybe_refresh_map(self) -> None:
        """Download and re-render the map if enough time has elapsed.

        Uses a shorter interval (15s) while the robot is actively cleaning so
        the new path appears quickly after cleaning finishes.  Falls back to
        MAP_UPDATE_INTERVAL_SECONDS (60s) when idle/docked.
        """
        now = time.time()
        is_cleaning = self.dp_state.get(DP_STATUS) in CLEANING_STATUSES
        interval = 15 if is_cleaning else MAP_UPDATE_INTERVAL_SECONDS
        if now - self._last_map_check < interval:
            return

        self._last_map_check = now
        await self._refresh_map()

    async def _refresh_map(self) -> None:
        """Download map bytes, parse, and render to PNG."""
        try:
            # During cleaning: ask the robot to upload a fresh map snapshot first.
            # This triggers the robot to push the current raster+path to the cloud
            # so the next download reflects the live state rather than the last
            # completed session.  We wait 3 s for the upload to land.
            if self.dp_state.get(DP_STATUS) in CLEANING_STATUSES:
                _LOGGER.warning("Map refresh: robot cleaning (status=%s), sending request=get_both", self.dp_state.get(DP_STATUS))
                await self.async_send_local_command(DP_REQUEST, "get_both")
                await asyncio.sleep(3)

            layout_raw = await self._cloud.get_latest_map_bytes(self._device_id)
            if not layout_raw:
                _LOGGER.debug("No map bytes available")
                return

            # parse_map extracts rooms, no-go zones AND cleaning path from the
            # embedded tail section of the binary — no separate path download needed.
            map_data = await self.hass.async_add_executor_job(parse_map, layout_raw)
            if map_data is None:
                return

            # Preserve previously seen zones when the current map has none.
            if map_data.no_go_zones:
                self._no_go_zones = map_data.no_go_zones
            else:
                map_data.no_go_zones = list(self._no_go_zones)

            self.map_data = map_data
            robot_pixel = self._estimate_robot_pixel(map_data)
            self.map_image = await self.hass.async_add_executor_job(
                render_map, map_data, 3, True, True, None, robot_pixel
            )
            self.map_updated_at = time.time()
            _LOGGER.debug(
                "Map refreshed: %dx%d px, %d rooms, %d no-go zones, %d path points",
                map_data.width, map_data.height,
                len(map_data.rooms), len(map_data.no_go_zones),
                len(map_data.path_points),
            )
        except Exception as exc:
            _LOGGER.warning("Map refresh failed: %s", exc)

    def _estimate_robot_pixel(self, map_data: "MapData") -> Optional[tuple[int, int]]:
        """
        Estimate the robot's current pixel position for the map marker.

        Priority:
          1. Last path point (most recent known position from previous clean)
          2. Center of the room currently being cleaned (from dp_state mode/status)
          3. None — no marker drawn
        """
        # Last path point is the best approximation: it's where the robot was
        # at the end of the last uploaded map snapshot.
        if map_data.path_points:
            return map_data.path_points[-1]

        # Fallback: centroid of the room being cleaned.
        # When mode=select_room we know which room; for smart mode we don't.
        # Use the first room with a non-zero pixel count as a rough guess.
        if self.is_cleaning and map_data.rooms:
            for room in map_data.rooms:
                if room.pixel_count > 0:
                    return room.center_pixel
        return None

    async def async_force_map_refresh(self) -> None:
        """Manually trigger a map refresh (called by the refresh_map service)."""
        self._last_map_check = 0.0
        await self._refresh_map()
        self.async_update_listeners()

    # ── Command helpers ────────────────────────────────────────────────────────

    async def async_send_local_command(self, dp_code: str, value: Any) -> bool:
        """
        Send a single DP command via local tinytuya.

        Falls back to cloud if local is unavailable.
        Returns True on success.
        """
        # Try local first — only if the device has been reachable via LAN AND
        # local commands have not previously failed (avoids 5s timeout on every
        # button press when set_value() doesn't work for this device).
        dev = self._get_tinytuya_device()
        ok = False
        if dev and self._local_available and self._local_cmd_available:
            try:
                # Use a short timeout for commands: we want snappy UI, and if
                # the device doesn't respond in 1.5 s we fall back to cloud.
                dev.set_socketTimeout(1.5)
                result = await self.hass.async_add_executor_job(
                    lambda: dev.set_value(dp_code, value)
                )
                dev.set_socketTimeout(5)  # restore poll timeout
                if result and result.get("success") is not False:
                    _LOGGER.debug("Local command OK: %s=%s", dp_code, value)
                    ok = True
                else:
                    _LOGGER.debug(
                        "Local command returned non-success (%s), disabling local "
                        "commands until next successful poll", result
                    )
                    self._local_cmd_available = False
            except Exception as exc:
                _LOGGER.debug(
                    "Local command failed (%s), disabling local commands until "
                    "next successful poll", exc
                )
                self._local_cmd_available = False
                dev.set_socketTimeout(5)  # restore poll timeout

        if not ok:
            ok = await self._cloud.send_commands(
                self._device_id,
                [{"code": dp_code, "value": value}],
            )

        if ok:
            # Optimistically update dp_state so the UI reflects the change
            # immediately without waiting for the next poll cycle.
            self.dp_state[dp_code] = value
            self.async_update_listeners()

        return ok

    async def async_send_commands(self, commands: list[dict]) -> bool:
        """
        Send multiple DP commands.
        Always uses cloud API (for reliability with multi-step commands).
        """
        ok = await self._cloud.send_commands(self._device_id, commands)
        if ok:
            for cmd in commands:
                self.dp_state[cmd["code"]] = cmd["value"]
            self.async_update_listeners()
        return ok

    # ── Convenience properties ─────────────────────────────────────────────────

    @property
    def status(self) -> str:
        return self.dp_state.get(DP_STATUS, "unknown")

    @property
    def battery(self) -> int:
        return int(self.dp_state.get(DP_BATTERY, 0))

    @property
    def is_cleaning(self) -> bool:
        return self.status in CLEANING_STATUSES

    @property
    def rooms(self) -> list[RoomInfo]:
        return self.map_data.rooms if self.map_data else []
