# Tuya LIDAR Vacuum — Home Assistant Integration

<p align="center">
  <img src="images/logo.png" alt="Tuya LIDAR Vacuum" width="360">
</p>

Home Assistant integration for Tuya LIDAR robot vacuums (category `sd`).

The integration uses a generic `tuya_lidar_vacuum` domain because support is based on Tuya data points and product profiles, not on a single brand. Philips Dustin 7100 / XU7100 is the validated reference device.

**Tested on:** Philips Dustin 7100 (model XU7100, product_id `gdp2ihyaiciy0f21`)  
**Experimental compatibility:** other OEM rebrands using similar Tuya LIDAR firmware may work through product profiles (Neatsvor, Cecotec Conga, iLife, etc.)

Other Tuya LIDAR vacuums may work when their firmware exposes compatible data points and map formats.

---

## Features

| Feature | Channel | Note |
|---|---|---|
| Start / Pause / Stop / Return to dock | 🏠 Local | Low latency |
| Battery level | 🏠 Local | |
| Robot status (human-readable text) | 🏠 Local | 20+ states |
| Vacuum power / Mode / Mop water | 🏠 Local | Select entity |
| Do Not Disturb / Auto-empty / Carpet boost | 🏠 Local | Switch entity |
| Volume / Number of passes | 🏠 Local | Number entity |
| Reset consumables / Find robot | 🏠 Local | Button entity |
| Maintenance sensors (brushes, filter, mop) | 🏠 Local | Remaining hours |
| Total statistics (area, count, time) | 🏠 Local | |
| **Map with colored rooms** | ☁️ Cloud | Camera entity |
| **Specific room cleaning** | ☁️ Cloud | HA service |
| Cloud fallback when local access is unavailable | ☁️ Cloud | Automatic |

---

## Installation

### Via HACS (recommended)

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Edsol&repository=tuya_lidar_vacuum&category=integration)

1. Open HACS → Integrations → Menu (three dots) → Custom repositories
2. Add: `https://github.com/edsol/hacs-tuya-lidar-vacuum`
3. Category: Integration
4. Install "Tuya LIDAR Vacuum"
5. Restart Home Assistant

### Manual

1. Copy the folder `custom_components/tuya_lidar_vacuum/` inside your Home Assistant configuration directory.
2. Restart Home Assistant

### Python dependencies

```bash
pip install tuya-vacuum pillow numpy scipy tinytuya
```

HA installs them automatically through `manifest.json`.

---

## Configuration

### Prerequisites

You need:
- **Device ID** and **Local Key** for the robot (available in LocalTuya or the Tuya IoT Platform)
- The robot's **local IP** (assign a static IP in your router)
- **Access ID** and **Access Secret** for the project on [iot.tuya.com](https://iot.tuya.com) (for the map)

### Setup

1. HA → Settings → Integrations → Add integration → "Tuya LIDAR Vacuum"
2. If you have **LocalTuya** installed, the Device ID, Local Key, and IP fields are **filled in automatically**
3. Enter the Access ID and Access Secret for your Tuya IoT project
4. Save

### Tuya IoT Platform (for the map)

1. Go to [iot.tuya.com](https://iot.tuya.com) → create a project
2. Enable the **"Sweeping Robot Open Service"**
3. Link your Tuya app account (Devices → Link App Account → QR code)
4. Copy the Access ID and Access Secret into the config flow

> ⚠️ The free plan expires every 6 months. Go to iot.tuya.com → Service → Extend to renew it.

---

## Usage

### Created entities

The following entities are created for each configured robot:

- `vacuum.<name>` — Main vacuum entity
- `camera.<name>_map` — Map with colored rooms
- `sensor.<name>_battery` — Battery level
- `sensor.<name>_status` — Text status
- `sensor.<name>_clean_time` — Current cleaning time
- `sensor.<name>_clean_area` — Current cleaning area
- `sensor.<name>_total_clean_time` — Total cleaning time
- `sensor.<name>_total_clean_area` — Total cleaned area
- `sensor.<name>_total_clean_count` — Total cleaning count
- `sensor.<name>_edge_brush_life` — Remaining side brush hours
- `sensor.<name>_roll_brush_life` — Remaining main brush hours
- `sensor.<name>_filter_life` — Remaining filter hours
- `sensor.<name>_rag_life` — Remaining mop hours
- `sensor.<name>_fault` — Active error description
- `sensor.<name>_remaining_charge_time` — Remaining charge time
- `sensor.<name>_current_room` — Current room being cleaned
- `select.<name>_mode` — Cleaning mode
- `select.<name>_suction` — Vacuum power
- `select.<name>_cistern` — Mop water flow
- `select.<name>_work_mode` — Sweep / Mop / Both
- `switch.<name>_do_not_disturb` — Do Not Disturb
- `switch.<name>_dust_collection` — Dock auto-empty
- `switch.<name>_break_clean` — Resume interrupted cleaning
- `switch.<name>_auto_boost` — Automatic carpet boost
- `switch.<name>_child_lock` — Child lock
- `switch.<name>_y_mop` — Y-pattern mopping
- `switch.<name>_vibration` — Mop vibration
- `switch.<name>_customize_mode` — Custom mode
- `number.<name>_volume` — Voice volume
- `number.<name>_sweep_count` — Number of passes per area
- `button.<name>_seek` — Makes the robot beep
- `button.<name>_reset_edge_brush` — Reset side brush counter
- `button.<name>_reset_roll_brush` — Reset main brush counter
- `button.<name>_reset_filter` — Reset filter counter
- `button.<name>_reset_rag` — Reset mop counter

### Map example

The integration recreates the cloud map with colored rooms, no-go zones, and the cleaning path when map data is available.

<p align="center">
  <img src="images/map_example.jpg" alt="Tuya LIDAR Vacuum recreated map with cleaning path" width="720">
</p>

Path tracking is not real-time. Tuya exposes the usable map/path data only after the robot uploads a cleaning snapshot, usually at the end of a cleaning run or after a manual `tuya_lidar_vacuum.refresh_map` service call.

### Custom services

Entity IDs are generated by Home Assistant from the configured device name and may differ if you rename the device or any entity.

#### `tuya_lidar_vacuum.clean_room`

Starts cleaning one or more specific rooms.

```yaml
service: tuya_lidar_vacuum.clean_room
target:
  entity_id: vacuum.dustin_7100
data:
  room_id:
    - 0   # Room1
    - 2   # Room3
  clean_times: 1  # number of passes (1 or 2)
```

> ℹ️ Room IDs match the room order in the map (0=first room, 1=second room, etc.).
> You can find them in the `rooms_data` attribute of `vacuum.<name>`.

#### `tuya_lidar_vacuum.refresh_map`

Forces an immediate map update from the cloud.

```yaml
service: tuya_lidar_vacuum.refresh_map
target:
  entity_id: vacuum.dustin_7100
```

### Example automation: clean the kitchen every day at 10:00

```yaml
automation:
  - alias: "Dustin - Daily kitchen cleaning"
    trigger:
      - platform: time
        at: "10:00:00"
    condition:
      - condition: state
        entity_id: vacuum.dustin_7100
        state: docked
    action:
      - service: tuya_lidar_vacuum.clean_room
        target:
          entity_id: vacuum.dustin_7100
        data:
          room_id: [3]  # Kitchen (Room4 in this example)
          clean_times: 1
```

### Dashboard Lovelace

Add the map to your dashboard:

```yaml
type: picture-entity
entity: camera.dustin_7100_map
show_state: false
show_name: false
```

For full controls, install [vacuum-card](https://github.com/denysdovhan/vacuum-card) from HACS:

```yaml
type: custom:vacuum-card
entity: vacuum.dustin_7100
map: camera.dustin_7100_map
```

---

## Options

After setup, you can edit credentials and LAN settings from HA → Integrations → Configure:

| Option | Default | Description |
|---|---|---|
| Access Secret | Existing value | Tuya IoT project secret |
| Host | Existing value | Robot LAN IP for local polling |
| Local Key | Existing value | Robot Local Key |
| Protocol Version | `3.3` | Tuya local protocol version (`3.1`, `3.3`, `3.4`, or `3.5`) |

---

## Troubleshooting

### "Cannot connect" during setup

- Make sure the robot IP is correct and static
- Check the Local Key (available in LocalTuya or the Tuya IoT Platform)
- Make sure the robot is on the same LAN as HA
- Try reaching the robot with `ping <IP>`

### The map does not update

- Start a full cleaning run — the map is updated only after cleaning runs
- Use the `tuya_lidar_vacuum.refresh_map` service to force an update
- Make sure the cloud credentials are valid
- Check that the Tuya IoT plan has not expired (renew it on iot.tuya.com)

### "Missing room" in the map

- The room may not have been cleaned yet after the latest remapping
- Clean that room, then use `tuya_lidar_vacuum.refresh_map`

### The robot does not respond to the clean_room command

- The `command_trans` payload for select_room is derived from reverse engineering
- It may not be 100% correct — see `docs/REVERSE_ENGINEERING.md`
- As a workaround, use `vacuum.send_command` with `command: clean_room`

---

## Device Compatibility

| Device | Product ID | Firmware | Status |
|---|---|---|---|
| Philips Dustin 7100 (XU7100) | `gdp2ihyaiciy0f21` | 4.6.49.40.22R | ✅ Tested reference device |

Untested devices may require a product-specific profile, especially for map rendering and room cleaning commands.

> Do you have another working Tuya LIDAR vacuum? Open a PR with the product ID, firmware version, and any required profile changes.

---

## Development

```bash
git clone https://github.com/edsol/hacs-tuya-lidar-vacuum
pip install -r requirements-dev.txt
```

See `docs/DEVELOPMENT.md` for architecture details and how to contribute.

Brand assets for HACS/Home Assistant live in `custom_components/tuya_lidar_vacuum/brand/`.

---

## License

GNU Affero General Public License v3.0 (AGPL-3.0) — see [LICENSE](LICENSE).

Modified versions that are distributed or made available over a network must keep the same license and provide the corresponding source code.

---

## Credits

- [tuya-vacuum](https://github.com/jaidenlabelle/tuya-vacuum) — map format parsing library
- [tinytuya](https://github.com/jasonacox/tinytuya) — local Tuya protocol
- Protocol reverse engineering: personal analysis of the Dustin 7100 firmware
