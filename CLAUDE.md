# CLAUDE.md — hacs-tuya-lidar-vacuum

Context file for AI assistants working on this codebase.
Read this before making any changes.

---

## What this project is

A Home Assistant custom integration (HACS-compatible) for Tuya-based LIDAR robot
vacuums. Tested on the Philips XU7100 / Dustin 7100 (Tuya product_id `gdp2ihyaiciy0f21`,
firmware 4.6.49.40.22R). Should work on any Tuya OEM LIDAR vacuum in category `sd`.

The integration is **local-first**: all robot commands (start/stop/pause/fan speed/etc.)
go through tinytuya over LAN. The Tuya Cloud API is used only for two things that
cannot be done locally:
1. Downloading the map image
2. Sending commands that require cloud (fallback when LAN is unavailable)

---

## Architecture

```
coordinator.py          Central DataUpdateCoordinator
  └── polls tinytuya every 10s (local, LAN)
  └── falls back to /devices/{id}/status every 30s (cloud)
  └── downloads + renders map every 60s (cloud only)

map/
  parser.py             Parses binary app_map files → MapData dataclass
  renderer.py           Renders MapData → PNG bytes (PIL/numpy)
  cloud.py              TuyaCloudClient — async aiohttp, HMAC-SHA256 signed

Platform files (each sets up entities from the coordinator):
  vacuum.py             StateVacuumEntity
  camera.py             CameraEntity (serves PNG from coordinator.map_image)
  sensor.py             13 read-only sensors
  select.py             4 enum selects
  switch.py             8 boolean switches
  button.py             5 momentary buttons
  number.py             2 numeric inputs

__init__.py             async_setup_entry, async_unload_entry, services
config_flow.py          3-step UI wizard + LocalTuya auto-detect
const.py                All constants — DP codes, colors, states, intervals
```

---

## Map format (critical knowledge)

The map comes from `GET /v1.0/users/sweepers/file/{device_id}/list?file_type=pic`
followed by `GET /v1.0/users/sweepers/file/{device_id}/download?id={id}`.
The `app_map` URL points to a binary file with this structure:

```
[0-23]   Header (24 bytes, uint16 BE pairs)
           vals[2]=width, vals[3]=height (pixels)
           vals[4]=origin_x, vals[5]=origin_y (mm)
           vals[6]=resolution (mm/pixel)
           vals[7]=pile_x, vals[8]=pile_y (dock position, mm)
           vals[11]=len_compressed (LZ4 data length)

[24 → 24+len_compressed]
         LZ4-compressed raster:
           width*height bytes, each pixel:
             bits[7:2] = room_id
               0  = unclassified floor
               1-N = room N  (room.id + 1)
               61 = internal boundary (0xF4)
               62 = generic swept floor (0xF9)
               63 = wall/obstacle (0xFF)
             bits[1:0] = pixel type (0=not swept, 1=swept, 3=obstacle)

[24+len_compressed → EOF]
         map_room_array (hex string) + path data
           Parsed by tuya_vacuum.map.room.Room.parse_rooms()
           Each Room has: id, name, color_order (1-6), fan, water_level,
                          sweep_count, mop_count, sweep_forbidden, mop_forbidden
```

**Key mapping**: `pixel room_id = room.id + 1`

**Room 6 / bedroom problem**: Some map files (from before the room was labelled)
have the bedroom pixels coded as `0xF9` (room_id=62, generic floor) instead of
`pixel_id=6`. The parser applies a heuristic: assign top-left `0xF9` pixels to
any room with 0 raster pixels. This is resolved automatically once the robot
cleans that room again.

---

## Tuya Cloud API

Base URL: `https://openapi.tuyaeu.com` (EU region — change for other regions).

Authentication: HMAC-SHA256. Every request signs:
```
{access_id}{token}{timestamp}METHOD\n{body_sha256}\n\n{path_with_sorted_params}
```
Token endpoint: `GET /v1.0/token?grant_type=1` (no token in header, signs with
`access_id + timestamp + ...`). Token valid 7200s.

**Available endpoints for this device (category `sd`):**

| Endpoint | Used for |
|---|---|
| `GET /v1.0/devices/{id}` | device info |
| `GET /v1.0/devices/{id}/status` | all DP values (cloud fallback) |
| `GET /v1.0/devices/{id}/functions` | DP schema |
| `GET /v1.0/devices/{id}/logs` | event history |
| `GET /v1.0/devices/{id}/timers` | schedules |
| `POST /v1.0/devices/{id}/commands` | send DP commands ✅ confirmed working |
| `GET /v1.0/users/sweepers/file/{id}/realtime-map` | live map (during cleaning) |
| `GET /v1.0/users/sweepers/file/{id}/list` | list saved maps |
| `GET /v1.0/users/sweepers/file/{id}/download` | download map by id |

All other endpoints under `/users/{uid}/devices/...` return `code=1108` (not available
on the free tier / this device category).

---

## DP code reference

All DP codes are in `const.py`. The most important ones:

| Code | Type | Notes |
|---|---|---|
| `switch_go` | bool | start cleaning |
| `pause` | bool | pause/resume |
| `switch_charge` | bool | return to dock |
| `mode` | enum | smart/zone/part/select_room/goto_charge |
| `status` | enum | standby/cleaning/charging/charge_done/paused/... |
| `battery_percentage` | int | 0-100 |
| `suction` | enum | gentle/normal/strong/max |
| `cistern` | enum | off/low/middle/high |
| `seek` | bool | locate robot (plays sound) |
| `command_trans` | raw | binary protocol DP — see below |
| `request` | enum | get_map/get_path/get_both |

---

## DP 15 binary protocol (command_trans)

The robot communicates room/zone data over DP 15 using a custom binary framing:

```
AA [len_hi] [len_lo] [opcode_1] [opcode_2] [opcode_3] [body...] [checksum_xor]
```

Observed opcodes (robot → app direction):
- `53 01 06` — room list (6 rooms)
- `39 01 03` — no-go zones
- `4D 01 3B` — ACK

**App → robot (select_room) is implemented and confirmed working** in
`map/cloud.py:_build_select_room_payload()`. Checksum is XOR of all preceding
bytes (header + body). Single-room physically tested on Dustin 7100.

---

## LocalTuya integration (optional dependency)

The config flow checks `hass.config_entries.async_entries("localtuya")` to
pre-fill device fields. Specifically:

- **Region**: read from LocalTuya entry data (key `"region"`)
- **device_id**: first vacuum-category device found in LocalTuya entries
- **host, local_key, protocol**: read from the matching device dict

**What we CANNOT read from LocalTuya**: Access ID and Secret. These are
credentials entered once in the LocalTuya config and not re-exposed. The user
must enter them again in our config flow.

LocalTuya device dicts are nested inside config entry data as `data["devices"]`,
each with keys: `device_id`, `host`, `local_key`, `protocol_version`, `category`.

---

## How the coordinator works

```
async_config_entry_first_refresh()
  → _async_update_data()
      1. _poll_local()  — tinytuya.status() in executor
         success → updates dp_state, sets _local_available=True
         failure → falls through to cloud
      2. _poll_cloud()  — GET /devices/{id}/status
         success → updates dp_state
      3. _maybe_refresh_map()
         if MAP_UPDATE_INTERVAL_SECONDS elapsed:
           → get_latest_map_bytes() (realtime-map or latest pic)
           → parse_map() in executor
           → render_map() in executor
           → stores PNG in coordinator.map_image
```

All entities inherit `CoordinatorEntity` and read from `coordinator.dp_state`.

---

## Adding a new entity

1. Add the DP code to `const.py` if not already there
2. Add a description to the appropriate platform file (`sensor.py`, `switch.py`, etc.)
3. No changes needed to coordinator or `__init__.py`

Example — adding a new sensor:
```python
# In sensor.py, add to SENSOR_DESCRIPTIONS:
TuyaSensorDescription(
    key="my_new_sensor",
    dp_code="my_dp_code",        # must match a key in const.py
    name="My New Sensor",
    icon="mdi:some-icon",
    # optional: value_fn=lambda v: some_transform(v)
),
```

---

## Testing locally (without a real device)

The coordinator gracefully handles missing local/cloud data — `dp_state` stays
populated with the last known values. For development you can mock the coordinator:

```python
# In a test or dev script:
coordinator.dp_state = {
    "status": "cleaning",
    "battery_percentage": 85,
    "suction": "normal",
    # ... etc
}
```

To test map rendering without cloud access:
```python
from custom_components.tuya_lidar_vacuum.map.parser import parse_map
from custom_components.tuya_lidar_vacuum.map.renderer import render_map

with open("time_1763208264_mapid_20716.bin", "rb") as f:
    raw = f.read()

map_data = parse_map(raw)
png = render_map(map_data, scale=3)
with open("test_map.png", "wb") as f:
    f.write(png)
```

---

## Known issues and TODOs

### High priority

- **Multi-room behaviour untested** (`map/cloud.py` `clean_rooms()`):
  Single-room selection is confirmed working (physically tested on Dustin 7100).
  When `room_ids` has more than one entry, payloads are sent sequentially before
  `switch_go`. Whether the robot queues them or only honours the last one is
  unknown. TODO: test with `room_ids=[0, 2]` and observe which rooms get cleaned.

### Medium priority

- **tinytuya DP name mapping — partially solved**: tinytuya returns numeric DP IDs
  (e.g. `{"1": true}`). The coordinator cross-references them with cloud code names
  by matching unique values (`_extend_dp_mapping()`), persisting the result to disk.
  On the Dustin 7100 this resolves ~16/32 DPs; the remaining ~16 have non-unique
  values (all `False` or `0`) and cannot be matched this way.
  **Dead end investigated**: `GET /v1.0/devices/{id}/functions` returns 37 codes but
  the `id` field is always `null` on our API tier — unusable for direct mapping.
  No other API endpoint exposes the numeric DP id → code name table.
  **Consequence**: those ~16 unmapped DPs are read by entities via cloud poll
  (which already returns code names), so in practice nothing is broken — local
  polling just doesn't update them between cloud polls.

- **Room 6 / 0xF9 heuristic**: works for the tested device but may misfire on
  devices where `0xF9` pixels appear in non-bedroom zones. A better fix would be
  to use the polygon vertices from `map_room_array` (available in `Room.vertices`)
  to do a point-in-polygon test instead of the top-left bbox heuristic.

### Low priority

- No Italian translation (`translations/it.json`) — only English exists.
- No tests directory — unit tests for parser and renderer would be valuable.
- `config_flow.py` step `device` could auto-discover devices via
  `GET /v1.0/devices/schema?type=vacuum` if the user has many devices.

---

## Path/traiettoria (IMPLEMENTATO ✓)

La traiettoria è completamente implementata e funzionante.

### Come funziona

Il path è embedded nella sezione tail del file `.bin` salvato (file_type=pic), subito dopo
il blocco LZ4 raster:

```
[raster LZ4 block]  [path header (13 bytes)]  [path LZ4 body (la bytes)]  [DP15 zone frame]
```

**Path header (13 bytes, big-endian):**
- [0]     version (0)
- [1:3]   map_id
- [3]     force_update
- [4]     type
- [5:9]   total_count (uint32)
- [9:11]  theta (uint16)
- [11:13] length_after_compression / `la` (uint16)

**Decompressione**: `uncompress(tail[13:13+la])` → `n_pts × 4 bytes`

**Ogni punto** = 2× BE uint16 → signed via deal_pl:
```python
x_s = rx - 65536 if rx > 32768 else rx
y_s = ry - 65536 if ry > 32768 else ry
```

**Conversione pixel** (derivata dal sorgente tuya_vacuum Layout + Path):
```python
# layout.origin_x = origin_x_mm / 10  (shrink_number in tuya_vacuum)
# point["x"]      = x_signed / 10
# col = point["x"] + layout.origin_x = (x_signed + origin_x_mm) / 10
# row = -point["y"] + layout.origin_y = (-y_signed + origin_y_mm) / 10
col = int((x_s + origin_x_mm) / 10)
row = int((-y_s + origin_y_mm) / 10)
```

Testato su tutti i file di esempio → 100% punti in bounds.

### Dove è implementato

- `map/parser.py` → `_parse_embedded_path()` — chiamata da `_parse_map_internal()`
- `map/renderer.py` → disegna linea bianca se `len(md.path_points) >= 2`
- `coordinator.py` → intervallo di refresh: **15s durante pulizia**, 60s a riposo

### Limitazioni note

- La realtime-map API (`/v1.0/users/sweepers/file/{id}/realtime-map`) restituisce
  `result: []` su questo tier/dispositivo anche durante la pulizia.
  Il path si aggiorna solo quando il robot finisce e carica un nuovo file `.bin`.
- Il path embedded è l'ultima sessione di pulizia — se il robot è dockato mostra
  il percorso del cleaning precedente.

---

## Closed investigations (do not re-investigate)

### React Native mini-app panel (product gdp2ihyaiciy0f21)

The vacuum UI panel is a React Native bundle downloaded at runtime from Tuya CDN.
It is **not bundled in the Philips APK** — it's fetched per-product via the internal
`thing.m.miniprogram.info.get` SDK method.

**Cannot be downloaded via OpenAPI**: every REST endpoint under
`/v1.0/iot-03/products/{id}/panel/...` and `/v2.0/...` returns `code=1108`
(not available on the free/standard tier). Verified experimentally.

**What the panel contains that we care about**: the `colorsMaps` JSON (pixel byte
→ CSS color) and the `select_room` DP15 payload builder. Both are already solved:
- `select_room` payload: implemented and tested in `map/cloud.py:_build_select_room_payload()`
- `colorsMaps`: our renderer already reproduces the correct visual output

**To get the panel JS in the future** (if needed): MITM proxy (mitmproxy/Charles)
on the phone while opening the robot panel in the Philips app. The app will call
`thing.m.miniprogram.info.get` → returns CDN URL → download bundle.

### APK analysis (~/Downloads/philips_homerun_robot/)

Decompiled with apktool. Key findings:
- `VirtualWallView.smali` (smali_classes): no-go zone fill color = `#80F5A623`
  = RGBA(245, 166, 35, 128) semi-transparent orange. Already applied in `renderer.py`.
- `MapDataParseManager.smali`: confirms colorsMaps format is `{"f9": "#rrggbb"}` —
  2-char hex pixel byte as key, CSS color string as value.
- `TRCTLaserManager.smali`: methods heavily obfuscated with single-letter class `Tz`.
  Actual pixel rendering logic is inside the obfuscated native bridge — not readable.
- `smali_classes3/com/thingclips/reactnativesweeper/`: readable package, contains
  map state management but no DP15 command building (that's in the downloaded panel JS).

### No-go zone colors

Official app uses `#80F5A623` = RGBA(245, 166, 35, 128) for zone fill,
solid `#F5A623` for border, confirmed from `VirtualWallView.smali`.
Already implemented in `renderer.py` as `_NOGO_FILL / _NOGO_OUTLINE / _NOGO_X`.

### Room badge icons

Official app loads fan/water icons from CDN URLs (`suctionIconUrl`, `waterIconUrl`
in `RoomPropertyInfo`). Our renderer draws them with PIL primitives instead
(fan speed bars + water drops) — equivalent visual result, no CDN dependency.
Implemented in `renderer.py:_draw_fan_bars() / _draw_water_drops()`.

---

## File map (quick reference)

```
const.py          ← look here for DP codes and state values
coordinator.py    ← polling logic, map refresh, command helpers
map/cloud.py      ← all Tuya API calls, TuyaCloudClient class
map/parser.py     ← MapData dataclass, parse_map(), room heuristic
map/renderer.py   ← render_map(), color constants, PIL drawing
config_flow.py    ← LocalTuya detection helpers at bottom of file
vacuum.py         ← state machine mapping (status → HA state)
sensor.py         ← SENSOR_DESCRIPTIONS tuple, value transformers
__init__.py       ← service handlers (clean_room, refresh_map)
```
