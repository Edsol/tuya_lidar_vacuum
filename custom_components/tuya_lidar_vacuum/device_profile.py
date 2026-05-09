"""
Tuya LIDAR Vacuum — Device Profile Loader
==========================================
Loads per-product JSON profiles that define device-specific status values,
select options, and map format.  Falls back to the generic default profile
when no product-specific file exists.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

_LOGGER = logging.getLogger(__name__)

_PROFILES_DIR = Path(__file__).parent / "profiles"


@dataclass
class DeviceProfile:
    """Per-product device profile loaded from a JSON file."""

    product_id: str
    display_name: str
    map_format: str

    status_cleaning: frozenset[str]
    status_docked: frozenset[str]
    status_returning: frozenset[str]

    # {select_key: {tuya_value: display_label}}
    selects: dict[str, dict[str, str]] = field(default_factory=dict)


# Built-in fallback used at coordinator __init__ time (no file I/O).
# Replaced immediately on the first async update by the real profile.
DEFAULT_PROFILE = DeviceProfile(
    product_id="default",
    display_name="Tuya Vacuum",
    map_format="unknown",
    status_cleaning=frozenset([
        "cleaning", "smart", "auto", "zone_clean", "part_clean",
        "select_room", "mapping", "mop_clean",
    ]),
    status_docked=frozenset(["charging", "charge_done", "sleep", "standby", "docked"]),
    status_returning=frozenset(["goto_charge", "collecting_dust", "returning"]),
    selects={},
)


def load_profile(product_id: str) -> DeviceProfile:
    """
    Load a DeviceProfile for the given product_id.

    Looks for ``profiles/{product_id}.json`` next to this file.
    Falls back to ``profiles/default.json`` if not found.

    Args:
        product_id: Tuya product identifier (e.g. "gdp2ihyaiciy0f21").

    Returns:
        A populated DeviceProfile instance.
    """
    profile_path = _PROFILES_DIR / f"{product_id}.json"
    if profile_path.is_file():
        _LOGGER.info(
            "Loading device profile for product_id=%s from %s",
            product_id, profile_path.name,
        )
        raw = _load_json(profile_path)
    else:
        default_path = _PROFILES_DIR / "default.json"
        _LOGGER.info(
            "No profile found for product_id=%s, using default fallback",
            product_id,
        )
        raw = _load_json(default_path)

    return _parse_profile(raw)


def _load_json(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def _parse_profile(raw: dict) -> DeviceProfile:
    status = raw.get("status", {})
    selects_raw = raw.get("selects", {})

    return DeviceProfile(
        product_id=raw.get("product_id", "default"),
        display_name=raw.get("display_name", "Tuya Vacuum"),
        map_format=raw.get("map_format", "unknown"),
        status_cleaning=frozenset(status.get("cleaning", [])),
        status_docked=frozenset(status.get("docked", [])),
        status_returning=frozenset(status.get("returning", [])),
        selects=selects_raw,
    )
