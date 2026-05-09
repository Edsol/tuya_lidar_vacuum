"""Constants for the Tuya LIDAR Vacuum integration."""

DOMAIN = "tuya_lidar_vacuum"
PLATFORMS = ["vacuum", "camera", "sensor", "select", "switch", "button", "number"]

# ── Config entry keys ──────────────────────────────────────────────────────────
CONF_ACCESS_ID      = "access_id"
CONF_ACCESS_SECRET  = "access_secret"
CONF_DEVICE_ID      = "device_id"
CONF_HOST           = "host"           # LAN IP for local polling
CONF_LOCAL_KEY      = "local_key"
CONF_PROTOCOL       = "protocol_version"
CONF_CLOUD_REGION   = "cloud_region"   # e.g. "eu"

# ── Tuya Cloud endpoints ───────────────────────────────────────────────────────
CLOUD_ENDPOINTS = {
    "eu":  "https://openapi.tuyaeu.com",
    "us":  "https://openapi.tuyaus.com",
    "cn":  "https://openapi.tuyacn.com",
    "in":  "https://openapi.tuyain.com",
}

# ── Update intervals ───────────────────────────────────────────────────────────
SCAN_INTERVAL_LOCAL_SECONDS  = 10   # local tinytuya polling
SCAN_INTERVAL_CLOUD_SECONDS  = 30   # cloud API polling (fallback)
MAP_UPDATE_INTERVAL_SECONDS  = 60   # map image refresh

# ── Tuya DP codes (canonical names from Cloud specification) ───────────────────
DP_SWITCH_GO          = "switch_go"         # Boolean  — start cleaning
DP_PAUSE              = "pause"             # Boolean  — pause/resume
DP_SWITCH_CHARGE      = "switch_charge"     # Boolean  — return to dock
DP_MODE               = "mode"              # Enum     — cleaning mode
DP_STATUS             = "status"            # Enum     — robot state
DP_CLEAN_TIME         = "clean_time"        # Integer  — minutes (current session)
DP_CLEAN_AREA         = "clean_area"        # Integer  — m² (current session)
DP_BATTERY            = "battery_percentage"# Integer  — %
DP_SUCTION            = "suction"           # Enum     — fan speed
DP_CISTERN            = "cistern"           # Enum     — water level
DP_SEEK               = "seek"              # Boolean  — locate robot (plays sound)
DP_DIRECTION          = "direction_control" # Enum     — manual drive
DP_EDGE_BRUSH_LIFE    = "edge_brush_life"   # Integer  — minutes remaining
DP_EDGE_BRUSH_RESET   = "edge_brush_life_reset"
DP_ROLL_BRUSH_LIFE    = "roll_brush_life"
DP_ROLL_BRUSH_RESET   = "roll_brush_life_reset"
DP_FILTER_LIFE        = "filter_life"
DP_FILTER_RESET       = "filter_reset"
DP_RAG_LIFE           = "rag_life"
DP_RAG_RESET          = "rag_life_reset"
DP_DO_NOT_DISTURB     = "do_not_disturb"    # Boolean
DP_VOLUME             = "volume_set"        # Integer  0-100 step 10
DP_BREAK_CLEAN        = "break_clean"       # Boolean  — resume interrupted clean
DP_FAULT              = "fault"             # Bitmap   — error codes
DP_CLEAN_AREA_TOTAL   = "clean_area_total"
DP_CLEAN_COUNT_TOTAL  = "clean_count_total"
DP_CLEAN_TIME_TOTAL   = "clean_time_total"
DP_LANGUAGE           = "language"
DP_DUST_COLLECTION    = "dust_collection_switch"
DP_CUSTOMIZE_MODE     = "customize_mode_switch"
DP_MOP_STATE          = "mop_state"         # Enum     — none/installed
DP_WORK_MODE          = "work_mode"         # Enum     — both_work/only_sweep/only_mop
DP_AUTO_BOOST         = "auto_boost"        # Boolean  — carpet boost
DP_CHILD_LOCK         = "child_lock"        # Boolean
DP_Y_MOP              = "y_mop"             # Boolean  — Y-pattern mopping
DP_VIBRATION          = "vibration_switch"  # Boolean  — mop vibration
DP_SWEEP_COUNT        = "sweep_count"       # Integer  1-5 passes
DP_REMAINING_CHARGE   = "remaining_charging_time"  # Integer  minutes
DP_MAP_NUM            = "map_num"           # Integer  — saved maps count
DP_COMMAND_TRANS      = "command_trans"     # Raw      — binary protocol
DP_REQUEST            = "request"           # Enum     — get_map/get_path/get_both

# ── Robot status values ────────────────────────────────────────────────────────
STATUS_STANDBY         = "standby"
STATUS_SMART           = "smart"
STATUS_ZONE_CLEAN      = "zone_clean"
STATUS_PART_CLEAN      = "part_clean"
STATUS_CLEANING        = "cleaning"
STATUS_PAUSED          = "paused"
STATUS_GOTO_CHARGE     = "goto_charge"
STATUS_CHARGING        = "charging"
STATUS_CHARGE_DONE     = "charge_done"
STATUS_SLEEP           = "sleep"
STATUS_SELECT_ROOM     = "select_room"
STATUS_COLLECTING_DUST = "collecting_dust"
STATUS_MAPPING         = "mapping"

CLEANING_STATUSES = {
    STATUS_SMART, STATUS_ZONE_CLEAN, STATUS_PART_CLEAN,
    STATUS_CLEANING, STATUS_SELECT_ROOM, STATUS_MAPPING,
}
DOCKED_STATUSES = {
    STATUS_CHARGING, STATUS_CHARGE_DONE, STATUS_SLEEP, STATUS_STANDBY,
}
RETURNING_STATUSES = {
    STATUS_GOTO_CHARGE, STATUS_COLLECTING_DUST,
}

# ── Mode values ────────────────────────────────────────────────────────────────
MODE_SMART       = "smart"
MODE_ZONE        = "zone"
MODE_POSE        = "pose"
MODE_PART        = "part"
MODE_SELECT_ROOM = "select_room"
MODE_GOTO_CHARGE = "goto_charge"

# ── Suction / fan speed ────────────────────────────────────────────────────────
SUCTION_GENTLE = "gentle"
SUCTION_NORMAL = "normal"
SUCTION_STRONG = "strong"
SUCTION_MAX    = "max"

FAN_SPEED_MAP = {
    # HA name → Tuya DP value
    "Quiet":  SUCTION_GENTLE,
    "Normal": SUCTION_NORMAL,
    "Strong": SUCTION_STRONG,
    "Max":    SUCTION_MAX,
}
FAN_SPEED_MAP_REVERSE = {v: k for k, v in FAN_SPEED_MAP.items()}

# ── Fault bitmap labels (bit positions) ───────────────────────────────────────
FAULT_LABELS = {
    0:  "lidar_shelter",
    1:  "wheel_up",
    2:  "low_battery",
    3:  "dust_water",
    4:  "ground_start",
    5:  "cliff_ir",
    6:  "co_sensor",
    7:  "go_dock",
    8:  "navigation",
    9:  "escape",
    10: "wait_charge",
    11: "auto_power",
    12: "auto_power_b",
    13: "side_brush",
    14: "follow_ir",
    15: "dustbox",
    16: "water_level",
    17: "collection_bag",
    18: "dust_bag",
    19: "collection",
    20: "dust_bag_in",
    21: "collection_f",
    22: "on_collector",
    23: "collecting_box",
    24: "dust_frequently",
    25: "water_level_mop",
}

# ── Map rendering ──────────────────────────────────────────────────────────────
MAP_OUTPUT_SIZE  = 400    # pixels (square output)
MAP_PIXEL_SCALE  = 3      # upscale factor from raw raster

# Map colors — light style matching Tuya app
MAP_COLOR_BG         = (238, 238, 242)   # unmapped outside: near-white
MAP_COLOR_WALL       = (80,  82,  90)    # obstacles/walls: medium dark gray
MAP_COLOR_FLOOR      = (185, 210, 230)   # generic swept floor (f9): light blue
MAP_COLOR_BOUNDARY   = (160, 175, 195)   # internal boundaries (f4)
MAP_COLOR_UNEXPLORED = (205, 215, 225)   # explored unclassified floor
MAP_COLOR_BORDER     = (55,  57,  65)    # room border lines: near-black (1 px)
MAP_COLOR_DOCK       = (65,  130, 220)   # charging dock marker: blue

# Room colors by color_order (1-6) — pastel palette matching Tuya app
ROOM_COLORS = {
    1: (255, 175, 150),   # salmon/peach
    2: (250, 215, 155),   # amber/yellow
    3: (155, 215, 160),   # green
    4: (150, 195, 240),   # blue
    5: (205, 165, 230),   # purple/lavender
    6: (135, 225, 215),   # teal
}

# ── Map file types ─────────────────────────────────────────────────────────────
MAP_FILE_TYPE_PIC            = "pic"
MAP_FILE_TYPE_COLLECT_RECODE = "collect_recode"

MAP_TYPE_LAYOUT    = 0
MAP_TYPE_PATH      = 1
MAP_TYPE_INCR_PATH = 2
MAP_TYPE_PLANNING  = 3

# ── Services ───────────────────────────────────────────────────────────────────
SERVICE_CLEAN_ROOM   = "clean_room"
SERVICE_ZONE_CLEAN   = "zone_clean"
SERVICE_GOTO_POS     = "goto_position"
SERVICE_REFRESH_MAP  = "refresh_map"

# ── Attributes ─────────────────────────────────────────────────────────────────
ATTR_ROOMS           = "rooms"
ATTR_ROOM_ID         = "room_id"
ATTR_CLEAN_TIMES     = "clean_times"
ATTR_FAULT_CODE      = "fault_code"
ATTR_FAULT_DESC      = "fault_description"
ATTR_MOP_INSTALLED   = "mop_installed"
ATTR_WORK_MODE       = "work_mode"
ATTR_ROOMS_DATA      = "rooms_data"
ATTR_MAP_UPDATED     = "map_last_updated"
