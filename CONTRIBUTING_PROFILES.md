# Contributing Device Profiles

This integration uses per-product JSON profiles to support different robot vacuum models without hardcoding values. If your robot works but uses different status strings or select options, you can contribute a profile.

---

## Step 1 — Find your product_id

The `product_id` is a Tuya identifier for your specific robot model (e.g. `gdp2ihyaiciy0f21` for the Philips XU7100 / Dustin 7100).

**Method A — Home Assistant logs**

After setting up the integration, search the HA log for lines like:

```
No profile found for product_id=XXXX, using default fallback
```

or

```
Device profile loaded: product_id=XXXX
```

The value after `product_id=` is what you need.

**Method B — Tuya IoT Platform**

1. Log in to [iot.tuya.com](https://iot.tuya.com)
2. Go to Cloud > Development > your project > Devices
3. Find your device and click it
4. The product ID is shown in the device details panel

**Method C — discover_device.py (most complete)**

See Step 2 below. The script prints `product_id` in its output.

---

## Step 2 — Run the discover script

The `tools/discover_device.py` script queries the Tuya Cloud API and prints a ready-to-use profile JSON with all observed DP values and function schemas.

### Requirements

```bash
pip install aiohttp
pip install tinytuya  # optional, for local polling
```

### Run it

```bash
python tools/discover_device.py \
    --device-id YOUR_DEVICE_ID \
    --access-id YOUR_ACCESS_ID \
    --access-secret YOUR_ACCESS_SECRET \
    --region eu \
    --host 192.168.1.100 \
    --local-key YOUR_LOCAL_KEY
```

- `--host` and `--local-key` are optional; omit them if you only want cloud data.
- `--region` must match the region you selected when creating your Tuya developer project (`eu`, `us`, `cn`, or `in`).

### Output

The script prints a JSON object to stdout. Redirect it to a file:

```bash
python tools/discover_device.py ... > my_device.json
```

The JSON contains:
- `_discovery_info` — raw device info from the cloud (name, firmware, online status)
- `_observed_dp_values` — all DP codes with their current values
- `_function_schema` — each DP code with its type and allowed values
- `_local_raw_dps` — raw numeric DP IDs from local polling (if `--host` was used)
- Pre-filled `status` and `selects` blocks based on defaults

---

## Step 3 — Create the profile file

1. Open the JSON output from the script.
2. Check `_function_schema` for the `status` DP — it lists all possible enum values your robot can report.
3. Edit the `status` block to accurately reflect which values mean cleaning/docked/returning for your model.
4. Check `_function_schema` for `suction`, `mode`, `cistern`, `work_mode` and update the `selects` block.
5. Remove all keys starting with `_` (they are for reference only).
6. Set `display_name` to a human-readable model name.
7. Save the file as:

```
custom_components/tuya_lidar_vacuum/profiles/<product_id>.json
```

### Minimal profile example

```json
{
  "product_id": "YOUR_PRODUCT_ID",
  "display_name": "Your Robot Model Name",
  "map_format": "tuya_lidar_v1",
  "tested_firmware": ["x.x.x.x.xxR"],
  "notes": "Brief description of the device.",
  "status": {
    "cleaning": ["cleaning", "smart", "zone_clean", "part_clean", "select_room", "mapping"],
    "docked": ["charging", "charge_done", "sleep", "standby"],
    "returning": ["goto_charge", "collecting_dust"]
  },
  "selects": {
    "suction": {"gentle": "Quiet", "normal": "Normal", "strong": "Strong", "max": "Max"},
    "mode": {"smart": "Smart", "zone": "Zone", "part": "Spot", "select_room": "Select Room"},
    "cistern": {"off": "Off", "low": "Low", "middle": "Medium", "high": "High"},
    "work_mode": {"both_work": "Sweep & Mop", "only_sweep": "Sweep only", "only_mop": "Mop only"}
  }
}
```

**`selects` format**: keys are Tuya DP values, values are human-readable labels shown in Home Assistant.

**`map_format`**: use `"tuya_lidar_v1"` if your robot produces LZ4-compressed raster maps via the Sweeping Robot Open Service. Use `"unknown"` if unsure.

---

## Step 4 — Test it

Restart Home Assistant and check the logs for:

```
Device profile loaded: product_id=YOUR_PRODUCT_ID display_name=Your Robot Model Name
```

Verify that:
- The vacuum entity shows the correct state (cleaning/docked/returning)
- The select entities show the correct options
- All options can be changed without errors in the log

---

## Step 5 — Open a Pull Request

1. Fork the repository on GitHub.
2. Create a branch: `profile/YOUR_PRODUCT_ID`
3. Add your profile file at `custom_components/tuya_lidar_vacuum/profiles/<product_id>.json`
4. Open a PR with the title: `Add profile: <display_name> (<product_id>)`

### PR checklist

- [ ] Profile file is named exactly `<product_id>.json`
- [ ] `product_id` field matches the filename
- [ ] `display_name` is human-readable (brand + model number)
- [ ] `tested_firmware` lists the firmware version(s) you tested
- [ ] `status` lists accurate cleaning/docked/returning values (verified against real device)
- [ ] `selects` maps all valid Tuya DP values to display labels
- [ ] No `_`-prefixed discovery keys remain in the file
- [ ] Tested with a real device running HA

---

## Profile JSON schema reference

| Field | Type | Required | Description |
|---|---|---|---|
| `product_id` | string | yes | Tuya product identifier — must match filename |
| `display_name` | string | yes | Human-readable device name |
| `map_format` | string | yes | `"tuya_lidar_v1"` or `"unknown"` |
| `tested_firmware` | array of strings | recommended | Firmware versions confirmed working |
| `notes` | string | no | Any useful notes about the device |
| `status.cleaning` | array | yes | DP `status` values that mean the robot is cleaning |
| `status.docked` | array | yes | DP `status` values that mean the robot is docked/charging |
| `status.returning` | array | yes | DP `status` values that mean the robot is returning to dock |
| `selects.suction` | object | yes | `{tuya_value: display_label}` for fan speed |
| `selects.mode` | object | yes | `{tuya_value: display_label}` for cleaning mode |
| `selects.cistern` | object | yes | `{tuya_value: display_label}` for water level |
| `selects.work_mode` | object | yes | `{tuya_value: display_label}` for sweep/mop mode |

---

## Questions?

Open an issue on GitHub describing your device model, product_id, and the behaviour you are seeing. Include the relevant lines from your HA log.
