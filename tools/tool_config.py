"""Shared configuration for local Tuya test tools."""

from pathlib import Path
import os


def _iter_env_paths():
    tools_dir = Path(__file__).resolve().parent
    root_dir = tools_dir.parent
    seen = set()

    for path in (Path.cwd() / ".env", tools_dir / ".env", root_dir / ".env"):
        resolved = path.resolve()
        if resolved not in seen:
            seen.add(resolved)
            yield resolved


def _strip_quotes(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        return value[1:-1]
    return value


def _load_dotenv():
    for path in _iter_env_paths():
        if not path.exists():
            continue

        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue

            key, value = line.split("=", 1)
            key = key.strip()
            value = _strip_quotes(value.strip())
            if key:
                os.environ.setdefault(key, value)


def _get(name: str, *aliases: str, default: str | None = None) -> str | None:
    for key in (name, *aliases):
        value = os.environ.get(key)
        if value:
            return value
    return default


def _require(name: str, *aliases: str) -> str:
    value = _get(name, *aliases)
    if value:
        return value

    accepted = ", ".join((name, *aliases))
    raise RuntimeError(f"Missing configuration value. Set one of: {accepted}")


_load_dotenv()

ACCESS_ID = _get("ACCESS_ID", "TUYA_ACCESS_ID")
ACCESS_SECRET = _get("ACCESS_SECRET", "TUYA_ACCESS_SECRET")
DEVICE_ID = _get("DEVICE_ID", "TUYA_DEVICE_ID")
ENDPOINT = _get("ENDPOINT", "TUYA_ENDPOINT", default="https://openapi.tuyaeu.com")
IP = _get("IP", "TUYA_IP")
LOCAL_KEY = _get("LOCAL_KEY", "TUYA_LOCAL_KEY")
UID = _get("UID", "TUYA_UID")
PROTO = float(_get("PROTO", "TUYA_PROTO", default="3.3"))


def require_cloud():
    """Return cloud API settings used by signed Tuya OpenAPI calls."""
    return (
        _require("ACCESS_ID", "TUYA_ACCESS_ID"),
        _require("ACCESS_SECRET", "TUYA_ACCESS_SECRET"),
        _require("DEVICE_ID", "TUYA_DEVICE_ID"),
        ENDPOINT,
    )


def require_local_device():
    """Return local device settings used by tinytuya LAN tests."""
    device_id = _require("DEVICE_ID", "TUYA_DEVICE_ID")
    if not IP:
        raise RuntimeError("Missing configuration value. Set IP or TUYA_IP")
    if not LOCAL_KEY:
        raise RuntimeError("Missing configuration value. Set LOCAL_KEY or TUYA_LOCAL_KEY")
    return device_id, IP, LOCAL_KEY


def require_uid() -> str:
    """Return the Tuya user id required by API exploration endpoints."""
    if not UID:
        raise RuntimeError("Missing configuration value. Set UID or TUYA_UID")
    return UID
