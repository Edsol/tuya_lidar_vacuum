# Reverse Engineering Notes — Tuya LIDAR Vacuum

## select_room Command — ✅ SOLVED

The `command_trans` payload for room selection has been reverse-engineered
by physical testing on Philips XU7100 / Dustin 7100 (firmware 4.6.49.40.22R).

### How it works

The selection does NOT travel over LAN. The app sends the command via Tuya
Cloud MQTT, and the robot acknowledges it locally with a `0x530101 flag=0xFF`
broadcast on DP 15. This is why tinytuya passive sniffing cannot capture the
app→robot direction.

The correct approach is to send via `POST /v1.0/devices/{id}/commands` with
`code="command_trans"` and the binary payload below.

### Confirmed payload format

```
AA 00 0C 53 01 01  [body 12b]  [checksum_xor]

body[0]   = room_id (0-based: 0=Stanza1 … 5=Stanza6)
body[1]   = 0x01  (constant)
body[2]   = 0x00  (pad)
body[3]   = 0x01  (constant)
body[4]   = 0x00  (pad)
body[5]   = 0x00  (pad)
body[6]   = 0x02  (clean type: 0x02=sweep+mop, 0x01=sweep only — untested)
body[7-9] = 0x00  (pad)
body[10]  = 0xFF  (active flag: activates the room)
body[11]  = clean_times (1 or 2 passes)
```

### Example payloads

| Room    | room_id | Base64                         |
|---------|---------|-------------------------------|
| Stanza1 | 0       | `qgAMUwEBAAEAAQAAAgAAAP8BCQ==` |
| Stanza2 | 1       | `qgAMUwEBAQEAAQAAAgAAAP8BCA==` |
| Stanza3 | 2       | `qgAMUwEBAgEAAQAAAgAAAP8BCw==` |
| Stanza4 | 3       | `qgAMUwEBAwEAAQAAAgAAAP8BCg==` |
| Stanza5 | 4       | `qgAMUwEBBAEAAQAAAgAAAP8BDQ==` |
| Stanza6 | 5       | `qgAMUwEBBQEAAQAAAgAAAP8BDA==` |

### Command sequence

```python
# 1. Set mode
POST /commands  {"commands": [{"code": "mode", "value": "select_room"}]}

# 2. Select room (send payload above)
POST /commands  {"commands": [{"code": "command_trans", "value": "<base64>"}]}

# 3. Start
POST /commands  {"commands": [{"code": "switch_go", "value": True}]}
```

### Implementation

See `TuyaCloudClient.clean_rooms()` and `_build_select_room_payload()`
in `map/cloud.py`.

### Open questions

1. **Multiple rooms**: sending payloads sequentially before `switch_go` —
   does the robot queue them or honour only the last? Needs physical test.
2. **clean_type byte[6]**: `0x02`=sweep+mop confirmed. Does `0x01`=sweep only
   work? Untested.
3. **clean_times byte[11]**: value `1` confirmed. Does `2` work? Untested.

---

## Map File Format

### Header (24 bytes)

| Offset | Size | Field              | Notes                    |
|--------|------|--------------------|--------------------------|
| 0      | 1    | version            | always 1                 |
| 1-2    | 2    | map_id             | uint16 BE                |
| 3      | 1    | map_type           | 0=layout, 1=path         |
| 4-5    | 2    | width              | pixels, uint16 BE        |
| 6-7    | 2    | height             | pixels, uint16 BE        |
| 8-9    | 2    | origin_x           | mm, uint16 BE            |
| 10-11  | 2    | origin_y           | mm, uint16 BE            |
| 12-13  | 2    | resolution         | mm/pixel, uint16 BE      |
| 14-15  | 2    | pile_x             | dock X, mm, uint16 BE    |
| 16-17  | 2    | pile_y             | dock Y, mm, uint16 BE    |
| 18-19  | 2    | total_count        | uint16 BE                |
| 20-21  | 2    | reserved           |                          |
| 22-23  | 2    | len_compressed     | LZ4 data length          |

### Pixel encoding

Each pixel = 1 byte:
- `bits[7:2]` = room_id
  - 0 = unclassified floor (explored but no room assigned)
  - 1-N = room N (room.id + 1)
  - 61 = internal boundary / wall
  - 62 = generic swept floor (0xF9)
  - 63 = wall/obstacle (0xFF)
- `bits[1:0]` = pixel type
  - 0 = not swept
  - 1 = swept
  - 3 = obstacle

### map_room_array (after pixel data)

Parsed by `tuya_vacuum.map.room.Room.parse_rooms()`. Each room contains:
- `id` (0-based), `name`, `color_order` (1-6)
- `fan`, `water_level`, `sweep_count`, `mop_count`
- `sweep_forbidden`, `mop_forbidden`
- Polygon vertices (world coordinates in mm)

**Key mapping**: `pixel room_id = room.id + 1`

---

## DP 15 Protocol (command_trans)

Observed opcodes from robot → app responses:

| Opcode (3 bytes) | Meaning                   |
|------------------|---------------------------|
| `53 01 06`       | Room list (6 rooms)       |
| `39 01 03`       | No-go zones (3 zones)     |
| `4D 01 3B`       | ACK / heartbeat           |
| `13 xx xx`       | Heartbeat variant         |
| `55 xx xx`       | Trigger / status          |

### Room list format (opcode 0x53)

```
AA [len_hi] [len_lo] 53 01 [n_rooms]
  [room_0: 12 bytes]
  [room_1: 12 bytes]
  ...
  [checksum: 1 byte]
```

Room entry (12 bytes):
- `[0-1]`  room_id uint16 BE
- `[2-9]`  name (ASCII, null-padded)
- `[10]`   fan level
- `[11]`   water level

### No-go zone format (opcode 0x39)

```
AA [len_hi] [len_lo] 39 01 [n_zones]
  [zone_0: 8 bytes — x1 y1 x2 y2 as int16 BE]
  ...
  [checksum: 1 byte]
```

---

## Known Device Variants

| Brand    | Model   | product_id           | firmware       |
|----------|---------|----------------------|----------------|
| Philips  | XU7100  | gdp2ihyaiciy0f21     | 4.6.49.40.22R  |
| Dustin   | 7100    | gdp2ihyaiciy0f21     | 4.6.49.40.22R  |

Other Tuya OEM LIDAR vacuums with the same product_id should work identically.
