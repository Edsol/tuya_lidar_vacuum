"""
Tuya LIDAR Vacuum — Cloud API client
======================================
Handles authentication and all Tuya Cloud API calls.

Authentication uses HMAC-SHA256 signing as per Tuya Open API specification.
All requests are made against the regional endpoint (eu/us/cn/in).

Local polling (tinytuya) is the primary data source.
Cloud API is used for:
  1. Map image download   (Sweeping Robot Open Service)
  2. Device status        (fallback when local is unavailable)
  3. Sending commands     (select_room, zone_clean, etc.)
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import struct
import time
from typing import Any, Optional

import aiohttp

from ..const import CLOUD_ENDPOINTS

_LOGGER = logging.getLogger(__name__)

# Token valid for 7200 seconds; refresh 60s before expiry
_TOKEN_REFRESH_BUFFER = 60


class TuyaCloudClient:
    """Async Tuya Cloud API client."""

    def __init__(
        self,
        access_id: str,
        access_secret: str,
        region: str = "eu",
        session: Optional[aiohttp.ClientSession] = None,
    ) -> None:
        self._access_id     = access_id
        self._access_secret = access_secret
        self._endpoint      = CLOUD_ENDPOINTS.get(region, CLOUD_ENDPOINTS["eu"])
        self._session       = session
        self._token: Optional[str] = None
        self._token_expiry: float  = 0.0

    # ── Authentication ─────────────────────────────────────────────────────────

    async def _ensure_token(self) -> str:
        """Return a valid access token, refreshing if necessary."""
        if self._token and time.time() < self._token_expiry - _TOKEN_REFRESH_BUFFER:
            return self._token

        path = "/v1.0/token?grant_type=1"
        t    = str(int(time.time() * 1000))
        sts  = (
            self._access_id + t
            + "GET\n"
            + hashlib.sha256(b"").hexdigest()
            + "\n\n"
            + path
        )
        sign = hmac.new(
            self._access_secret.encode(),
            sts.encode(),
            hashlib.sha256,
        ).hexdigest().upper()

        headers = {
            "client_id":   self._access_id,
            "sign":        sign,
            "t":           t,
            "sign_method": "HMAC-SHA256",
        }
        data = await self._get_raw(path, headers)
        if not data.get("success"):
            raise RuntimeError(f"Token request failed: {data}")

        result = data["result"]
        self._token        = result["access_token"]
        self._token_expiry = time.time() + result.get("expire_time", 7200)
        _LOGGER.debug("Tuya token refreshed, expires in %ds", result.get("expire_time", 7200))
        return self._token

    # ── Low-level HTTP ─────────────────────────────────────────────────────────

    async def _get_raw(self, path: str, headers: dict) -> dict:
        """Perform a GET request, creating a session if needed."""
        url = self._endpoint + path
        own_session = False
        if self._session is None:
            self._session = aiohttp.ClientSession()
            own_session = True
        try:
            async with self._session.get(url, headers=headers, timeout=aiohttp.ClientTimeout(total=15)) as resp:
                return await resp.json(content_type=None)
        finally:
            if own_session:
                await self._session.close()
                self._session = None

    def _build_get_headers(self, path: str, token: str) -> tuple[str, dict]:
        """Build signed GET headers. Returns (full_path, headers)."""
        # Sort query params alphabetically (Tuya requirement)
        if "?" in path:
            bp, q = path.split("?", 1)
            params  = dict(p.split("=", 1) for p in q.split("&") if "=" in p)
            fp = bp + "?" + "&".join(f"{k}={v}" for k, v in sorted(params.items()))
        else:
            fp = path

        t    = str(int(time.time() * 1000))
        sts  = (
            self._access_id + token + t
            + "GET\n"
            + hashlib.sha256(b"").hexdigest()
            + "\n\n"
            + fp
        )
        sign = hmac.new(
            self._access_secret.encode(),
            sts.encode(),
            hashlib.sha256,
        ).hexdigest().upper()

        return fp, {
            "client_id":    self._access_id,
            "access_token": token,
            "sign":         sign,
            "t":            t,
            "sign_method":  "HMAC-SHA256",
        }

    def _build_post_headers(self, path: str, body: dict, token: str) -> tuple[str, dict]:
        """Build signed POST headers. Returns (body_str, headers)."""
        body_str  = json.dumps(body, separators=(",", ":"))
        body_hash = hashlib.sha256(body_str.encode()).hexdigest()
        t         = str(int(time.time() * 1000))
        sts       = (
            self._access_id + token + t
            + "POST\n"
            + body_hash
            + "\n\n"
            + path
        )
        sign = hmac.new(
            self._access_secret.encode(),
            sts.encode(),
            hashlib.sha256,
        ).hexdigest().upper()

        headers = {
            "client_id":    self._access_id,
            "access_token": token,
            "sign":         sign,
            "t":            t,
            "sign_method":  "HMAC-SHA256",
            "Content-Type": "application/json",
        }
        return body_str, headers

    async def _get(self, path: str) -> dict:
        """Authenticated GET request."""
        token    = await self._ensure_token()
        fp, hdrs = self._build_get_headers(path, token)
        url      = self._endpoint + fp
        own_session = False
        if self._session is None:
            self._session = aiohttp.ClientSession()
            own_session = True
        try:
            async with self._session.get(url, headers=hdrs, timeout=aiohttp.ClientTimeout(total=15)) as resp:
                return await resp.json(content_type=None)
        finally:
            if own_session:
                await self._session.close()
                self._session = None

    async def _post(self, path: str, body: dict) -> dict:
        """Authenticated POST request."""
        token          = await self._ensure_token()
        body_str, hdrs = self._build_post_headers(path, body, token)
        url            = self._endpoint + path
        own_session    = False
        if self._session is None:
            self._session = aiohttp.ClientSession()
            own_session = True
        try:
            async with self._session.post(
                url, headers=hdrs, data=body_str,
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                return await resp.json(content_type=None)
        finally:
            if own_session:
                await self._session.close()
                self._session = None

    # ── Device API ─────────────────────────────────────────────────────────────

    async def get_device_functions(self, device_id: str) -> list[dict]:
        """
        Get DP function schema for the device.
        Returns list of {"id": int, "code": str, "type": str, ...}.
        Used to build the numeric DP ID → code name mapping for local polling.
        """
        res = await self._get(f"/v1.0/devices/{device_id}/functions")
        if not res.get("success"):
            _LOGGER.warning("get_device_functions failed: %s", res.get("msg"))
            return []
        return res.get("result", {}).get("functions", [])

    async def get_device_status(self, device_id: str) -> list[dict]:
        """
        Get all DP values for a device via cloud.
        Used as fallback when local polling is unavailable.

        Returns list of {"code": str, "value": Any}
        """
        res = await self._get(f"/v1.0/devices/{device_id}/status")
        if not res.get("success"):
            _LOGGER.warning("get_device_status failed: %s", res.get("msg"))
            return []
        return res.get("result", [])

    async def send_commands(self, device_id: str, commands: list[dict]) -> bool:
        """
        Send one or more DP commands to the device via cloud.

        Args:
            device_id: Tuya device ID.
            commands:  List of {"code": str, "value": Any}

        Returns True on success.

        Example:
            await client.send_commands(device_id, [
                {"code": "switch_go", "value": True}
            ])
        """
        res = await self._post(
            f"/v1.0/devices/{device_id}/commands",
            {"commands": commands},
        )
        if not res.get("success"):
            _LOGGER.error(
                "send_commands failed: code=%s msg=%s commands=%s",
                res.get("code"), res.get("msg"), commands,
            )
            return False
        _LOGGER.debug("Commands sent successfully: %s", commands)
        return True

    async def get_device_info(self, device_id: str) -> dict:
        """Get basic device information (name, model, online status, firmware)."""
        res = await self._get(f"/v1.0/devices/{device_id}")
        if not res.get("success"):
            return {}
        return res.get("result", {})

    async def get_device_logs(
        self,
        device_id: str,
        size: int = 20,
        dp_type: int = 1,
    ) -> list[dict]:
        """
        Get recent device event logs (DP changes).

        Args:
            device_id: Tuya device ID.
            size:      Max number of log entries to return.
            dp_type:   1 = DP changes (default).

        Returns list of log entries with event_time, code, value.
        """
        res = await self._get(
            f"/v1.0/devices/{device_id}/logs?type={dp_type}&size={size}"
        )
        if not res.get("success"):
            return []
        return res.get("result", {}).get("logs", [])

    async def get_timers(self, device_id: str) -> list[dict]:
        """Get scheduled timers for the device."""
        res = await self._get(f"/v1.0/devices/{device_id}/timers")
        if not res.get("success"):
            return []
        return res.get("result", [])

    async def get_no_go_zones(
        self,
        device_id: str,
        zone_urls: Optional[dict[str, str]] = None,
    ) -> list[tuple[int, int, int, int]]:
        """
        Fetch no-go zones for the device.

        Strategy:
          1. Download and parse any planning/zone map URLs discovered alongside
             the layout map (e.g. realtime type 3, or extra download fields).
          2. Cloud API /users/{uid}/devices/{id}/map/no-go-zones (often 1108).
          3. Device logs: scan command_trans entries for DP15 opcode 0x39.

        Returns list of (x1_mm, y1_mm, x2_mm, y2_mm) in world coordinates.
        """
        # ── Strategy 1: extra URLs from map download (plan_map, realtime type 3)
        if zone_urls:
            _LOGGER.debug("get_no_go_zones: extra urls = %s", list(zone_urls.keys()))
            for url_key, url in zone_urls.items():
                try:
                    _LOGGER.debug("Trying zone URL: %s", url_key)
                    raw = await self._download(url)
                    if raw:
                        _LOGGER.debug(
                            "Zone URL %s returned %d bytes — first 64: %s",
                            url_key, len(raw), raw[:64].hex(),
                        )
                        zones = self._parse_zone_binary(raw)
                        if zones:
                            _LOGGER.debug(
                                "No-go zones from %s: %d zones", url_key, len(zones)
                            )
                            return zones
                except Exception as exc:
                    _LOGGER.debug("Zone URL %s failed: %s", url_key, exc)

        # ── Strategy 2: cloud API ─────────────────────────────────────────────
        try:
            info = await self.get_device_info(device_id)
            uid = info.get("uid")
            if uid:
                res = await self._get(
                    f"/v1.0/users/{uid}/devices/{device_id}/map/no-go-zones"
                )
                _LOGGER.debug("no-go-zones API response: %s", res)
                if res.get("success"):
                    zones = self._parse_cloud_nogo_result(res.get("result"))
                    if zones:
                        return zones
        except Exception as exc:
            _LOGGER.debug("Cloud no-go zones API unavailable: %s", exc)

        # ── Strategy 3: device logs ───────────────────────────────────────────
        try:
            logs = await self.get_device_logs(device_id, size=100)
            ct_entries = [e for e in logs if e.get("code") == "command_trans"]
            _LOGGER.debug(
                "get_no_go_zones: %d total logs, %d command_trans entries",
                len(logs), len(ct_entries),
            )
            for entry in ct_entries:
                raw_val = entry.get("value", "")
                zones = self._parse_dp15_nogo(raw_val)
                if zones is not None:
                    _LOGGER.debug("No-go zones from device logs: %d zones", len(zones))
                    return zones
        except Exception as exc:
            _LOGGER.debug("No-go zones from logs failed: %s", exc)

        _LOGGER.debug("get_no_go_zones: no zones found from any source")
        return []

    @staticmethod
    def _parse_zone_binary(data: bytes) -> list[tuple[int, int, int, int]]:
        """
        Attempt to parse no-go zones from a downloaded binary zone/plan map.
        Tuya planning map files may embed zone rectangles as int16 BE pairs.
        Returns empty list if the format is unrecognised.
        """
        import struct as _struct
        if not data or len(data) < 7:
            return []
        # Try DP15-style AA framing first (opcode 0x39)
        if data[0] == 0xAA and len(data) >= 7:
            if data[3] == 0x39:
                n = data[5]
                zones = []
                for i in range(n):
                    off = 6 + i * 8
                    if off + 8 > len(data) - 1:
                        break
                    x1, y1, x2, y2 = _struct.unpack_from(">hhhh", data, off)
                    zones.append((x1, y1, x2, y2))
                return zones
        return []

    # ── No-go zone parsing helpers ─────────────────────────────────────────────

    @staticmethod
    def _parse_dp15_nogo(
        b64_value: str,
    ) -> list[tuple[int, int, int, int]] | None:
        """
        Decode a base64 DP15 payload.
        Returns zone list if opcode byte == 0x39, otherwise None.
        Frame format:  AA [len_hi] [len_lo] 0x39 0x01 [n_zones]
                       [zone_0: x1 y1 x2 y2 as int16 BE × 4]  ...  [checksum]
        """
        if not b64_value:
            return None
        try:
            data = base64.b64decode(b64_value)
        except Exception:
            return None
        if len(data) < 7 or data[0] != 0xAA or data[3] != 0x39:
            return None
        n_zones = data[5]
        zones: list[tuple[int, int, int, int]] = []
        for i in range(n_zones):
            offset = 6 + i * 8
            if offset + 8 > len(data) - 1:
                break
            x1, y1, x2, y2 = struct.unpack_from(">hhhh", data, offset)
            zones.append((x1, y1, x2, y2))
        return zones

    @staticmethod
    def _parse_cloud_nogo_result(
        result: Any,
    ) -> list[tuple[int, int, int, int]]:
        """
        Parse the JSON result from the cloud no-go zones endpoint.
        Tuya uses several field-name conventions; we try the most common ones.
        """
        if not isinstance(result, list):
            return []
        zones: list[tuple[int, int, int, int]] = []
        for zone in result:
            if not isinstance(zone, dict):
                continue
            try:
                x1 = int(zone.get("startX") or zone.get("x1") or zone.get("left",  0))
                y1 = int(zone.get("startY") or zone.get("y1") or zone.get("top",   0))
                x2 = int(zone.get("endX")   or zone.get("x2") or zone.get("right", 0))
                y2 = int(zone.get("endY")   or zone.get("y2") or zone.get("bottom",0))
                zones.append((x1, y1, x2, y2))
            except (TypeError, ValueError):
                continue
        return zones

    # ── Map API (Sweeping Robot Open Service) ──────────────────────────────────

    async def get_realtime_map_urls(self, device_id: str) -> dict[int, str]:
        """
        Get real-time map URLs (available during/after cleaning).

        Returns dict of {map_type: url}:
          0 = layout map  (stanze colorate)
          1 = path map    (traiettoria)
          2 = incremental path
          3 = planning map

        Returns empty dict if no real-time map is available
        (e.g. robot is docked and idle).
        """
        res = await self._get(
            f"/v1.0/users/sweepers/file/{device_id}/realtime-map"
        )
        if not res.get("success"):
            return {}
        result = res.get("result", [])
        if not result:
            return {}
        return {item["map_type"]: item["map_url"] for item in result}

    async def get_map_file_list(
        self,
        device_id: str,
        file_type: str = "pic",
        page_no: int = 1,
        page_size: int = 1,
    ) -> list[dict]:
        """
        List saved map files.

        Args:
            file_type: "pic" (single map sessions) or "collect_recode" (multi-map).
            page_no:   Page number (1-based).
            page_size: Items per page.

        Returns list of {"id": int, "time": int, "extend": str}
        """
        res = await self._get(
            f"/v1.0/users/sweepers/file/{device_id}/list"
            f"?device_id={device_id}&file_type={file_type}"
            f"&page_no={page_no}&page_size={page_size}"
        )
        if not res.get("success"):
            _LOGGER.debug("get_map_file_list failed: %s", res.get("msg"))
            return []
        return res.get("result", {}).get("datas", [])

    async def get_map_download_url(
        self,
        device_id: str,
        map_id: int,
    ) -> tuple[Optional[str], dict]:
        """
        Get the download URL for a specific map file.
        Returns (app_map_url, full_result_dict).
        """
        res = await self._get(
            f"/v1.0/users/sweepers/file/{device_id}/download?id={map_id}"
        )
        if not res.get("success"):
            _LOGGER.debug("get_map_download_url failed: %s", res.get("msg"))
            return None, {}
        result = res.get("result", {})
        return result.get("app_map"), result

    async def get_latest_map_bytes(self, device_id: str) -> Optional[bytes]:
        """
        Download the most recent map binary.

        Returns the raw bytes of the .bin file, or None if unavailable.

        The saved .bin format embeds the cleaning path in its tail section —
        parse_map() handles path extraction automatically.  The realtime-map
        endpoint (which would provide a fresher layout during cleaning) returns
        result=[] on this device/tier, so only the saved pic file is used.
        """
        # 1. Try real-time map (returns result=[] on this device/tier — kept for
        #    future compatibility, currently always falls through to saved file).
        rt_urls = await self.get_realtime_map_urls(device_id)
        if 0 in rt_urls:
            layout = await self._download(rt_urls[0])
            if layout:
                _LOGGER.debug("Using realtime map layout")
                return layout

        # 2. Fallback: latest saved pic file
        files = await self.get_map_file_list(device_id, file_type="pic", page_size=1)
        if not files:
            _LOGGER.debug("No saved map files found")
            return None

        app_map_url, _ = await self.get_map_download_url(device_id, files[0]["id"])
        if not app_map_url:
            return None

        _LOGGER.debug("Using saved map file id=%s", files[0]["id"])
        return await self._download(app_map_url)

    async def _download(self, url: str) -> Optional[bytes]:
        """Download raw bytes from a pre-signed S3 URL."""
        own_session = False
        if self._session is None:
            self._session = aiohttp.ClientSession()
            own_session = True
        try:
            async with self._session.get(url, timeout=aiohttp.ClientTimeout(total=30)) as resp:
                if resp.status != 200:
                    _LOGGER.warning("Map download returned HTTP %s", resp.status)
                    return None
                return await resp.read()
        except Exception as exc:
            _LOGGER.error("Map download failed: %s", exc)
            return None
        finally:
            if own_session:
                await self._session.close()
                self._session = None

    # ── Vacuum-specific commands ───────────────────────────────────────────────

    async def start_clean(self, device_id: str) -> bool:
        """Start a full automatic clean."""
        return await self.send_commands(device_id, [
            {"code": "switch_go", "value": True},
        ])

    async def pause_clean(self, device_id: str) -> bool:
        """Pause current cleaning session."""
        return await self.send_commands(device_id, [
            {"code": "pause", "value": True},
        ])

    async def return_to_dock(self, device_id: str) -> bool:
        """Send robot back to charging dock."""
        return await self.send_commands(device_id, [
            {"code": "switch_charge", "value": True},
        ])

    async def locate(self, device_id: str) -> bool:
        """Play a sound to locate the robot."""
        return await self.send_commands(device_id, [
            {"code": "seek", "value": True},
        ])

    async def set_fan_speed(self, device_id: str, speed: str) -> bool:
        """
        Set fan/suction speed.

        Args:
            speed: One of "gentle", "normal", "strong", "max".
        """
        return await self.send_commands(device_id, [
            {"code": "suction", "value": speed},
        ])

    @staticmethod
    def _build_select_room_payload(room_id: int, clean_times: int = 1) -> bytes:
        """
        Build the binary command_trans payload to select a specific room.

        Format confirmed by physical testing on Philips XU7100 / Dustin 7100
        (firmware 4.6.49.40.22R, product_id gdp2ihyaiciy0f21).

        Test procedure:
          1. POST mode=select_room
          2. POST command_trans with this payload  ← robot moves to the room
          3. POST switch_go=True

        Payload structure (opcode 0x53 0x01 0x01, body 12 bytes):
          [0xAA][0x00][0x0C][0x53][0x01][0x01]  — header (6b)
          [room_id ]  room.id (0-based)
          [0x01    ]  constant
          [0x00    ]  pad
          [0x01    ]  constant
          [0x00    ]  pad
          [0x00    ]  pad
          [0x02    ]  clean type: 0x02=sweep+mop, 0x01=sweep only
          [0x00    ]  pad
          [0x00    ]  pad
          [0x00    ]  pad
          [0xFF    ]  active flag: 0xFF = select/activate this room
          [clean_times]  number of passes (1 or 2)
          [checksum]  XOR of all preceding bytes

        Args:
            room_id:     room.id (0-based integer, NOT pixel_id).
                         0=Stanza1, 1=Stanza2, ..., 5=Stanza6
            clean_times: Number of cleaning passes (1 or 2).
        """
        body = bytes([
            room_id,      # [0]  room to clean
            0x01,         # [1]  constant
            0x00,         # [2]  pad
            0x01,         # [3]  constant
            0x00,         # [4]  pad
            0x00,         # [5]  pad
            0x02,         # [6]  clean type (sweep+mop)
            0x00,         # [7]  pad
            0x00,         # [8]  pad
            0x00,         # [9]  pad
            0xFF,         # [10] active flag
            clean_times,  # [11] passes
        ])
        header = bytes([0xAA, 0x00, len(body), 0x53, 0x01, 0x01])
        raw = header + body
        checksum = 0
        for b in raw:
            checksum ^= b
        return raw + bytes([checksum])

    async def clean_rooms(
        self,
        device_id: str,
        room_ids: list[int],
        clean_times: int = 1,
    ) -> bool:
        """
        Start cleaning specific rooms.

        Args:
            device_id:   Tuya device ID.
            room_ids:    List of room.id values (0-based, from RoomInfo.id).
                         NOT pixel_id — use RoomInfo.id directly.
                         Example: [0] = Stanza1, [0, 2] = Stanza1 + Stanza3
            clean_times: Number of cleaning passes (1 or 2).

        Returns True on success.

        Implementation:
            Step 1 — mode=select_room  (puts robot in room-selection mode)
            Step 2 — command_trans with binary room payload for each room
                     (confirmed working on Philips XU7100 / Dustin 7100)
            Step 3 — switch_go=True  (starts cleaning)

        Note on multiple rooms:
            The payload format sends one room at a time. For multiple rooms,
            we send them sequentially before switch_go. Whether the robot
            queues them or only honours the last one needs further testing.
            TODO: test multi-room behaviour.
        """
        import base64 as _b64
        _LOGGER.debug("clean_rooms called: room_ids=%s, times=%d", room_ids, clean_times)

        if not room_ids:
            _LOGGER.warning("clean_rooms: empty room_ids list")
            return False

        # Step 1: set mode to select_room
        ok = await self.send_commands(device_id, [
            {"code": "mode", "value": "select_room"},
        ])
        if not ok:
            _LOGGER.error("clean_rooms: failed to set mode=select_room")
            return False

        # Small delay to let the robot acknowledge the mode change
        import asyncio
        await asyncio.sleep(0.5)

        # Step 2: send room selection payload for each room
        for room_id in room_ids:
            payload = self._build_select_room_payload(room_id, clean_times)
            payload_b64 = _b64.b64encode(payload).decode()
            _LOGGER.debug(
                "clean_rooms: sending room %d payload: %s", room_id, payload.hex()
            )
            ok = await self.send_commands(device_id, [
                {"code": "command_trans", "value": payload_b64},
            ])
            if not ok:
                _LOGGER.warning("clean_rooms: command_trans failed for room %d", room_id)
            await asyncio.sleep(0.3)

        # Step 3: start cleaning
        return await self.send_commands(device_id, [
            {"code": "switch_go", "value": True},
        ])
