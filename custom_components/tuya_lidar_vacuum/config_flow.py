"""
Tuya LIDAR Vacuum — Config Flow
================================
Setup wizard shown in HA Settings → Integrations → Add Integration.

Steps:
  1. Cloud credentials (Access ID + Secret + Region)
  2. Device selection (auto-discovered from cloud, or manual entry)
  3. Local connection (optional — IP + local_key for LAN polling)

LocalTuya detection:
  The flow checks if LocalTuya is installed and if the same device_id
  is already configured there. If so, it pre-fills the IP and local_key
  to avoid asking the user twice.
  NOTE: We cannot read LocalTuya's Access ID/Secret — those must be entered.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import FlowResult
import homeassistant.helpers.config_validation as cv

from .const import (
    DOMAIN,
    CONF_ACCESS_ID, CONF_ACCESS_SECRET, CONF_DEVICE_ID,
    CONF_LOCAL_KEY, CONF_PROTOCOL, CONF_CLOUD_REGION,
    CLOUD_ENDPOINTS,
)
from .map.cloud import TuyaCloudClient

_LOGGER = logging.getLogger(__name__)

REGIONS = list(CLOUD_ENDPOINTS.keys())


class TuyaVacuumConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle config flow for Tuya LIDAR Vacuum."""

    VERSION = 1

    def __init__(self) -> None:
        self._cloud_data: dict[str, Any] = {}
        self._devices: list[dict] = []

    # ── Step 1: Cloud credentials ──────────────────────────────────────────────

    async def async_step_user(
        self, user_input: Optional[dict[str, Any]] = None
    ) -> FlowResult:
        """Step 1 — collect Tuya Cloud API credentials."""
        errors: dict[str, str] = {}

        if user_input is not None:
            client = TuyaCloudClient(
                access_id     = user_input[CONF_ACCESS_ID],
                access_secret = user_input[CONF_ACCESS_SECRET],
                region        = user_input[CONF_CLOUD_REGION],
            )
            try:
                # Validate credentials by fetching a token
                token = await client._ensure_token()
                if token:
                    self._cloud_data = user_input
                    return await self.async_step_device()
                else:
                    errors["base"] = "invalid_auth"
            except Exception:
                errors["base"] = "cannot_connect"

        # Pre-fill region if LocalTuya is configured
        default_region = _detect_localtuya_region(self.hass)

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({
                vol.Required(CONF_ACCESS_ID):
                    cv.string,
                vol.Required(CONF_ACCESS_SECRET):
                    cv.string,
                vol.Required(CONF_CLOUD_REGION, default=default_region):
                    vol.In(REGIONS),
            }),
            description_placeholders={
                "tuya_platform_url": "https://iot.tuya.com",
            },
            errors=errors,
        )

    # ── Step 2: Device selection ───────────────────────────────────────────────

    async def async_step_device(
        self, user_input: Optional[dict[str, Any]] = None
    ) -> FlowResult:
        """Step 2 — select or enter the vacuum device."""
        errors: dict[str, str] = {}

        if user_input is not None:
            device_id = user_input[CONF_DEVICE_ID].strip()

            # Check not already configured
            await self.async_set_unique_id(device_id)
            self._abort_if_unique_id_configured()

            # Merge and go to local step
            self._cloud_data[CONF_DEVICE_ID] = device_id
            self._cloud_data[CONF_NAME] = user_input.get(CONF_NAME, f"Vacuum {device_id[:8]}")
            return await self.async_step_local()

        # Try to pre-fill device_id from LocalTuya
        suggested_device_id = _detect_localtuya_device_id(self.hass)

        return self.async_show_form(
            step_id="device",
            data_schema=vol.Schema({
                vol.Required(CONF_DEVICE_ID, default=suggested_device_id or ""):
                    cv.string,
                vol.Optional(CONF_NAME, default="Tuya LIDAR Vacuum"):
                    cv.string,
            }),
            description_placeholders={
                "hint": (
                    "You can find the device ID in the Tuya IoT Platform "
                    "under Cloud → Devices."
                ),
            },
            errors=errors,
        )

    # ── Step 3: Local connection (optional) ────────────────────────────────────

    async def async_step_local(
        self, user_input: Optional[dict[str, Any]] = None
    ) -> FlowResult:
        """
        Step 3 — optional LAN configuration for faster local polling.

        The local_key is available in:
          - LocalTuya config (if already installed for the same device)
          - Tuya IoT Platform → Cloud → Devices → device_id → Device Info
        """
        errors: dict[str, str] = {}

        if user_input is not None:
            host      = user_input.get(CONF_HOST, "").strip()
            local_key = user_input.get(CONF_LOCAL_KEY, "").strip()
            protocol  = user_input.get(CONF_PROTOCOL, "3.3")

            entry_data = {
                **self._cloud_data,
                CONF_HOST:      host,
                CONF_LOCAL_KEY: local_key,
                CONF_PROTOCOL:  protocol,
            }
            return self.async_create_entry(
                title=self._cloud_data.get(CONF_NAME, "Tuya LIDAR Vacuum"),
                data=entry_data,
            )

        # Try to pre-fill from LocalTuya entry for the same device
        device_id = self._cloud_data.get(CONF_DEVICE_ID, "")
        lt_host, lt_key, lt_proto = _get_localtuya_device_data(self.hass, device_id)

        return self.async_show_form(
            step_id="local",
            data_schema=vol.Schema({
                vol.Optional(CONF_HOST, default=lt_host or ""):
                    cv.string,
                vol.Optional(CONF_LOCAL_KEY, default=lt_key or ""):
                    cv.string,
                vol.Optional(CONF_PROTOCOL, default=lt_proto or "3.3"):
                    vol.In(["3.1", "3.3", "3.4", "3.5"]),
            }),
            description_placeholders={
                "hint": (
                    "Local connection is optional but provides faster response times. "
                    "Leave blank to use cloud-only mode."
                ),
            },
            errors=errors,
        )

    # ── Options flow ───────────────────────────────────────────────────────────

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return TuyaVacuumOptionsFlow(config_entry)


class TuyaVacuumOptionsFlow(config_entries.OptionsFlow):
    """Handle option updates (e.g. change IP, update credentials)."""

    def __init__(self, config_entry) -> None:
        self.config_entry = config_entry

    async def async_step_init(
        self, user_input: Optional[dict[str, Any]] = None
    ) -> FlowResult:
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        data = self.config_entry.data

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema({
                vol.Optional(CONF_ACCESS_SECRET,
                             default=data.get(CONF_ACCESS_SECRET, "")):
                    cv.string,
                vol.Optional(CONF_HOST,
                             default=data.get(CONF_HOST, "")):
                    cv.string,
                vol.Optional(CONF_LOCAL_KEY,
                             default=data.get(CONF_LOCAL_KEY, "")):
                    cv.string,
                vol.Optional(CONF_PROTOCOL,
                             default=data.get(CONF_PROTOCOL, "3.3")):
                    vol.In(["3.1", "3.3", "3.4", "3.5"]),
            }),
        )


# ── LocalTuya detection helpers ────────────────────────────────────────────────

def _detect_localtuya_region(hass: HomeAssistant) -> str:
    """
    Try to detect the cloud region from an existing LocalTuya integration.
    Returns "eu" as default.
    """
    try:
        from homeassistant.loader import async_get_integration  # noqa
        entries = hass.config_entries.async_entries("localtuya")
        for entry in entries:
            region = entry.data.get("region", "")
            if region in CLOUD_ENDPOINTS:
                return region
    except Exception:
        pass
    return "eu"


def _detect_localtuya_device_id(hass: HomeAssistant) -> Optional[str]:
    """
    If LocalTuya has exactly one vacuum device configured, return its device_id.
    This avoids asking the user to re-enter data they already entered.
    """
    try:
        entries = hass.config_entries.async_entries("localtuya")
        for entry in entries:
            devices = entry.data.get("devices", [])
            for dev in devices:
                # LocalTuya stores device category — try to find vacuums
                if dev.get("category") in ("sd", "vacuum"):
                    return dev.get("device_id")
    except Exception:
        pass
    return None


def _get_localtuya_device_data(
    hass: HomeAssistant,
    device_id: str,
) -> tuple[Optional[str], Optional[str], Optional[str]]:
    """
    Look up host, local_key, and protocol_version for a device_id
    already configured in LocalTuya.

    Returns (host, local_key, protocol) or (None, None, None).

    NOTE: We can read these because they are stored in the config entry data
    (not secrets/passwords in the credential store). Access ID and Secret
    are NOT available here and must be entered by the user.
    """
    try:
        entries = hass.config_entries.async_entries("localtuya")
        for entry in entries:
            devices = entry.data.get("devices", [])
            for dev in devices:
                if dev.get("device_id") == device_id:
                    return (
                        dev.get("host"),
                        dev.get("local_key"),
                        str(dev.get("protocol_version", "3.3")),
                    )
    except Exception as exc:
        _LOGGER.debug("LocalTuya lookup failed: %s", exc)
    return None, None, None
