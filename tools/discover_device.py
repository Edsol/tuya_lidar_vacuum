#!/usr/bin/env python3
"""
discover_device.py — Tuya device discovery tool
=================================================
Queries the Tuya Cloud API for device info, DP status, and function schema.
Optionally polls the device locally with tinytuya.
Outputs a JSON profile ready to drop into profiles/.

Usage:
    python discover_device.py \\
        --device-id YOUR_DEVICE_ID \\
        --access-id YOUR_ACCESS_ID \\
        --access-secret YOUR_ACCESS_SECRET \\
        [--region eu] \\
        [--host 192.168.1.x] \\
        [--local-key YOUR_LOCAL_KEY] \\
        [--protocol 3.3]
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import hmac
import json
import sys
import time
from typing import Any, Optional

try:
    import aiohttp
except ImportError:
    print("ERROR: aiohttp is required. Install with: pip install aiohttp", file=sys.stderr)
    sys.exit(1)

# ── Cloud endpoints ────────────────────────────────────────────────────────────

CLOUD_ENDPOINTS = {
    "eu": "https://openapi.tuyaeu.com",
    "us": "https://openapi.tuyaus.com",
    "cn": "https://openapi.tuyacn.com",
    "in": "https://openapi.tuyain.com",
}

_TOKEN_REFRESH_BUFFER = 60


# ── Minimal cloud client ───────────────────────────────────────────────────────

class _CloudClient:
    def __init__(self, access_id: str, access_secret: str, region: str = "eu") -> None:
        self._access_id = access_id
        self._access_secret = access_secret
        self._endpoint = CLOUD_ENDPOINTS.get(region, CLOUD_ENDPOINTS["eu"])
        self._token: Optional[str] = None
        self._token_expiry: float = 0.0
        self._session: Optional[aiohttp.ClientSession] = None

    async def __aenter__(self):
        self._session = aiohttp.ClientSession()
        return self

    async def __aexit__(self, *_):
        if self._session:
            await self._session.close()

    async def _ensure_token(self) -> str:
        if self._token and time.time() < self._token_expiry - _TOKEN_REFRESH_BUFFER:
            return self._token

        path = "/v1.0/token?grant_type=1"
        t = str(int(time.time() * 1000))
        sts = (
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
            "client_id": self._access_id,
            "sign": sign,
            "t": t,
            "sign_method": "HMAC-SHA256",
        }
        data = await self._raw_get(path, headers)
        if not data.get("success"):
            raise RuntimeError(f"Token request failed: {data}")

        result = data["result"]
        self._token = result["access_token"]
        self._token_expiry = time.time() + result.get("expire_time", 7200)
        print(f"[cloud] Token obtained, expires in {result.get('expire_time', 7200)}s",
              file=sys.stderr)
        return self._token

    def _build_signed_headers(self, path: str, token: str) -> tuple[str, dict]:
        if "?" in path:
            bp, q = path.split("?", 1)
            params = dict(p.split("=", 1) for p in q.split("&") if "=" in p)
            fp = bp + "?" + "&".join(f"{k}={v}" for k, v in sorted(params.items()))
        else:
            fp = path

        t = str(int(time.time() * 1000))
        sts = (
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
            "client_id": self._access_id,
            "access_token": token,
            "sign": sign,
            "t": t,
            "sign_method": "HMAC-SHA256",
        }

    async def _raw_get(self, path: str, headers: dict) -> dict:
        url = self._endpoint + path
        async with self._session.get(
            url, headers=headers, timeout=aiohttp.ClientTimeout(total=15)
        ) as resp:
            return await resp.json(content_type=None)

    async def get(self, path: str) -> dict:
        token = await self._ensure_token()
        fp, hdrs = self._build_signed_headers(path, token)
        url = self._endpoint + fp
        async with self._session.get(
            url, headers=hdrs, timeout=aiohttp.ClientTimeout(total=15)
        ) as resp:
            return await resp.json(content_type=None)

    async def get_device_info(self, device_id: str) -> dict:
        res = await self.get(f"/v1.0/devices/{device_id}")
        if not res.get("success"):
            print(f"[cloud] get_device_info failed: {res.get('msg')}", file=sys.stderr)
            return {}
        return res.get("result", {})

    async def get_device_status(self, device_id: str) -> list[dict]:
        res = await self.get(f"/v1.0/devices/{device_id}/status")
        if not res.get("success"):
            print(f"[cloud] get_device_status failed: {res.get('msg')}", file=sys.stderr)
            return []
        return res.get("result", [])

    async def get_device_functions(self, device_id: str) -> list[dict]:
        res = await self.get(f"/v1.0/devices/{device_id}/functions")
        if not res.get("success"):
            print(f"[cloud] get_device_functions failed: {res.get('msg')}", file=sys.stderr)
            return []
        return res.get("result", {}).get("functions", [])


# ── Local polling via tinytuya ────────────────────────────────────────────────

def poll_local(
    device_id: str,
    host: str,
    local_key: str,
    protocol: str = "3.3",
) -> dict[str, Any]:
    """Poll device locally using tinytuya. Returns raw {dp_id: value} dict."""
    try:
        import tinytuya  # noqa: PLC0415
    except ImportError:
        print(
            "[local] tinytuya not installed — skipping local poll.\n"
            "        Install with: pip install tinytuya",
            file=sys.stderr,
        )
        return {}

    print(f"[local] Connecting to {host} ...", file=sys.stderr)
    try:
        dev = tinytuya.Device(device_id, host, local_key)
        dev.set_version(float(protocol))
        dev.set_socketPersistent(False)
        dev.set_socketTimeout(5)
        result = dev.status()
        if result and "dps" in result:
            print(f"[local] Got {len(result['dps'])} DPs", file=sys.stderr)
            return {str(k): v for k, v in result["dps"].items()}
        else:
            print(f"[local] Unexpected response: {result}", file=sys.stderr)
            return {}
    except Exception as exc:
        print(f"[local] Error: {exc}", file=sys.stderr)
        return {}


# ── Main ───────────────────────────────────────────────────────────────────────

async def discover(args: argparse.Namespace) -> None:
    async with _CloudClient(args.access_id, args.access_secret, args.region) as cloud:

        # Phase 1 — Cloud
        print("[cloud] Fetching device info ...", file=sys.stderr)
        info = await cloud.get_device_info(args.device_id)

        print("[cloud] Fetching device status (DP values) ...", file=sys.stderr)
        status_list = await cloud.get_device_status(args.device_id)

        print("[cloud] Fetching device functions (schema) ...", file=sys.stderr)
        functions = await cloud.get_device_functions(args.device_id)

    # Phase 2 — Local (optional)
    local_dps: dict[str, Any] = {}
    if args.host and args.local_key:
        local_dps = poll_local(args.device_id, args.host, args.local_key, args.protocol)

    # Build observed status map: {code: value}
    observed_status: dict[str, Any] = {dp["code"]: dp["value"] for dp in status_list}

    # Build function schema summary: {code: {type, values}}
    function_schema: dict[str, Any] = {}
    for fn in functions:
        code = fn.get("code", "")
        fn_type = fn.get("type", "")
        values_raw = fn.get("values", "{}")
        try:
            values = json.loads(values_raw) if isinstance(values_raw, str) else values_raw
        except Exception:
            values = values_raw
        function_schema[code] = {"type": fn_type, "values": values}

    # Assemble profile JSON
    product_id = info.get("product_id", args.device_id)
    profile = {
        "product_id": product_id,
        "display_name": info.get("name", "Unknown Device"),
        "map_format": "tuya_lidar_v1",
        "_discovery_info": {
            "device_name": info.get("name"),
            "product_name": info.get("product_name"),
            "model": info.get("model"),
            "category": info.get("category"),
            "firmware_version": info.get("firmware_ver"),
            "online": info.get("online"),
            "ip": info.get("ip"),
        },
        "status": {
            "cleaning": ["cleaning", "smart", "auto", "zone_clean", "part_clean",
                         "select_room", "mapping", "mop_clean"],
            "docked": ["charging", "charge_done", "sleep", "standby", "docked"],
            "returning": ["goto_charge", "collecting_dust", "returning"],
            "_note": "Edit these lists based on what your device actually reports in 'status' DP.",
        },
        "selects": {
            "suction": {"gentle": "Quiet", "normal": "Normal", "strong": "Strong", "max": "Max"},
            "mode": {"smart": "Smart", "zone": "Zone", "part": "Spot", "select_room": "Select Room"},
            "cistern": {"off": "Off", "low": "Low", "middle": "Medium", "high": "High"},
            "work_mode": {"both_work": "Sweep & Mop", "only_sweep": "Sweep only", "only_mop": "Mop only"},
            "_note": "Edit these maps based on the 'values' in _function_schema for each DP.",
        },
        "_observed_dp_values": observed_status,
        "_function_schema": function_schema,
    }

    if local_dps:
        profile["_local_raw_dps"] = local_dps

    print(json.dumps(profile, indent=2, ensure_ascii=False))


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Discover a Tuya vacuum device and generate a profile JSON.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--device-id", required=True, help="Tuya device ID")
    parser.add_argument("--access-id", required=True, help="Tuya Open API Access ID")
    parser.add_argument("--access-secret", required=True, help="Tuya Open API Access Secret")
    parser.add_argument("--region", default="eu",
                        choices=["eu", "us", "cn", "in"],
                        help="Tuya API region (default: eu)")
    parser.add_argument("--host", default="", help="Device LAN IP for local polling (optional)")
    parser.add_argument("--local-key", default="", dest="local_key",
                        help="Device local key for tinytuya (optional)")
    parser.add_argument("--protocol", default="3.3",
                        help="tinytuya protocol version (default: 3.3)")

    args = parser.parse_args()
    asyncio.run(discover(args))


if __name__ == "__main__":
    main()
