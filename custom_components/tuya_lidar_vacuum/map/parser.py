"""
Tuya LIDAR Vacuum — Map Parser
================================
Parses binary map files downloaded from the Tuya Cloud API.

File format (file_type=pic, app_map field):
  - Header: 24 bytes
      [0]      version (uint8)
      [1-2]    map_id  (uint16 BE)
      [3]      map_type: 0=layout, 1=path
      [4-5]    width   (uint16 BE, pixels)
      [6-7]    height  (uint16 BE, pixels)
      [8-9]    origin_x (uint16 BE, mm)
      [10-11]  origin_y (uint16 BE, mm)
      [12-13]  resolution (uint16 BE, mm/pixel)
      [14-15]  pile_x (uint16 BE, mm) — charging dock X
      [16-17]  pile_y (uint16 BE, mm) — charging dock Y
      [18-19]  total_count (uint16 BE)
      [20-21]  reserved
      [22-23]  length_after_compression (uint16 BE)

  - Raster data: LZ4 compressed, starting at byte 24
      Each pixel = 1 byte:
        bits[7:2] = room_id  (0=unclassified, 1-N=rooms, 61=boundary, 62=floor, 63=wall)
        bits[1:0] = pixel_type (0=not swept, 1=swept, 3=obstacle/wall)

  - Room metadata: appended after pixel array (uncompressed)
      Parsed by tuya_vacuum.map.room.Room

  - Path data: appended after room metadata
      (not currently used for rendering)

References:
  - https://developer.tuya.com/en/docs/cloud/sweeper-protocol
  - https://github.com/jaidenlabelle/tuya-vacuum (Lefant M1 format, same spec)
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Optional

import numpy as np

from ..const import (
    ROOM_COLORS,
    MAP_COLOR_BG, MAP_COLOR_WALL, MAP_COLOR_FLOOR,
    MAP_COLOR_BOUNDARY, MAP_COLOR_UNEXPLORED, MAP_COLOR_BORDER,
    MAP_COLOR_DOCK,
)

_LOGGER = logging.getLogger(__name__)

try:
    from tuya_vacuum.lz4 import uncompress
    from tuya_vacuum.utils import combine_high_low_to_int, hex_to_ints, chunks
    from tuya_vacuum.map.room import Room as TuyaRoom
    _TUYA_VACUUM_AVAILABLE = True
except ImportError:
    _LOGGER.error(
        "tuya-vacuum library not found. "
        "Install it with: pip install tuya-vacuum"
    )
    _TUYA_VACUUM_AVAILABLE = False


# ── Data classes ───────────────────────────────────────────────────────────────

@dataclass
class RoomInfo:
    """Metadata for a single room extracted from the map file."""
    id: int                    # room.id from map_room_array (0-based)
    pixel_id: int              # id + 1 — value stored in raster pixels
    name: str                  # e.g. "Stanza1", customizable in app
    color_order: int           # 1-6 — determines display color
    color_rgb: tuple           # (R, G, B) matching Tuya app palette
    fan: int                   # fan speed setting for this room
    water_level: int           # water level setting for this room
    sweep_count: int           # number of passes
    mop_count: int             # mop passes
    sweep_forbidden: bool
    mop_forbidden: bool
    center_pixel: tuple = (0, 0)   # (col, row) — computed from raster
    pixel_count: int = 0           # total pixels belonging to this room


@dataclass
class MapData:
    """Complete parsed map data ready for rendering."""
    # Raster
    pixels: np.ndarray          # shape (height, width), dtype uint8
    room_ids: np.ndarray        # pixels >> 2, shape (height, width)

    # Map geometry
    width: int
    height: int
    resolution_mm: int          # mm per pixel
    origin_x_mm: int            # world origin X in mm
    origin_y_mm: int            # world origin Y in mm

    # Charging dock
    pile_x_mm: int
    pile_y_mm: int
    pile_pixel: tuple = (0, 0)  # computed (col, row) in raster

    # Rooms
    rooms: list[RoomInfo] = field(default_factory=list)

    # No-go zones: list of (x1_mm, y1_mm, x2_mm, y2_mm) world coordinates
    no_go_zones: list = field(default_factory=list)

    # Path points: list of (col, row) raster coordinates in pixel space
    path_points: list = field(default_factory=list)

    @property
    def active_rooms(self) -> list[RoomInfo]:
        """Rooms that have at least one pixel in the raster."""
        return [r for r in self.rooms if r.pixel_count > 0]

    def world_to_pixel(self, x_mm: float, y_mm: float) -> tuple[int, int]:
        """Convert world coordinates (mm) to raster pixel (col, row)."""
        col = int((x_mm - self.origin_x_mm) / self.resolution_mm)
        row = self.height - 1 - int((y_mm - self.origin_y_mm) / self.resolution_mm)
        return col, row

    def pixel_to_world(self, col: int, row: int) -> tuple[float, float]:
        """Convert raster pixel (col, row) to world coordinates (mm)."""
        x = self.origin_x_mm + col * self.resolution_mm
        y = self.origin_y_mm + (self.height - 1 - row) * self.resolution_mm
        return x, y


# ── Parser ─────────────────────────────────────────────────────────────────────

def parse_map(data: bytes) -> Optional[MapData]:
    """
    Parse a Tuya vacuum map binary file.

    Args:
        data: Raw bytes of the app_map file downloaded from Tuya Cloud API.

    Returns:
        MapData instance, or None if parsing fails.
    """
    if not _TUYA_VACUUM_AVAILABLE:
        _LOGGER.error("Cannot parse map: tuya-vacuum library not installed")
        return None

    if len(data) < 24:
        _LOGGER.error("Map data too short: %d bytes", len(data))
        return None

    try:
        return _parse_map_internal(data)
    except Exception as exc:
        _LOGGER.exception("Failed to parse map data: %s", exc)
        return None


def _parse_map_internal(data: bytes) -> MapData:
    """Internal parser — may raise exceptions."""
    hx   = data.hex()
    vals = [
        combine_high_low_to_int(a, b)
        for a, b in chunks(hex_to_ints(hx[:48]), 2)
    ]

    # Header fields (each is a uint16 BE read as two-byte pair)
    # Index mapping: 0=version+id_hi, 1=id_lo+type, 2=width, 3=height,
    #                4=origin_x, 5=origin_y, 6=resolution,
    #                7=pile_x, 8=pile_y, 9=total_count,
    #                10=reserved, 11=len_compressed
    width           = vals[2]
    height          = vals[3]
    origin_x_mm     = vals[4]
    origin_y_mm     = vals[5]
    resolution_mm   = vals[6]
    pile_x_mm       = vals[7]
    pile_y_mm       = vals[8]
    len_compressed  = vals[11]

    _LOGGER.debug(
        "Map header: %dx%d px, res=%dmm, origin=(%d,%d)mm, pile=(%d,%d)mm, "
        "compressed=%d bytes",
        width, height, resolution_mm,
        origin_x_mm, origin_y_mm,
        pile_x_mm, pile_y_mm,
        len_compressed,
    )

    # Decompress raster
    compressed = data[24 : 24 + len_compressed]
    decompressed = uncompress(bytes(compressed))

    area   = width * height
    pixels = np.frombuffer(bytes(decompressed[:area]), dtype=np.uint8).reshape(height, width)
    room_ids = pixels >> 2

    # Trailing section (after the LZ4 raster block):
    #   [path section: 13-byte header + LZ4 body]  [DP15 zone frame: AA 00 LL 39 01 N ...]
    raw_tail = bytes(data[24 + len_compressed:])
    no_go_zones = _parse_trailing_zones(
        raw_tail, width, height, origin_x_mm, origin_y_mm, resolution_mm
    )
    path_points = _parse_embedded_path(raw_tail, origin_x_mm, origin_y_mm, width, height)

    # Parse room metadata from map_room_array (follows pixel data)
    rooms: list[RoomInfo] = []
    room_array_hex = decompressed[area:].hex()
    if len(room_array_hex) >= 4:
        try:
            tuya_rooms = TuyaRoom.parse_rooms(room_array_hex)
            for tr in tuya_rooms:
                pix_id = tr.id + 1
                mask   = room_ids == pix_id
                ys, xs = np.where(mask)

                color  = ROOM_COLORS.get(tr.color_order, (180, 180, 180))

                # Compute centroid, then snap to the nearest actual room pixel
                # so the label never lands on an empty/unclassified area.
                if len(xs):
                    cx = int(xs.mean())
                    cy = int(ys.mean())
                    if room_ids[cy, cx] != pix_id:
                        # centroid outside the room shape — find closest pixel
                        dists = (xs - cx) ** 2 + (ys - cy) ** 2
                        idx = int(dists.argmin())
                        cx, cy = int(xs[idx]), int(ys[idx])
                    center = (cx, cy)
                else:
                    center = (0, 0)

                rooms.append(RoomInfo(
                    id              = int(tr.id),
                    pixel_id        = pix_id,
                    name            = tr.name,
                    color_order     = int(tr.color_order),
                    color_rgb       = color,
                    fan             = int(tr.fan),
                    water_level     = int(tr.water_level),
                    sweep_count     = int(tr.sweep_count),
                    mop_count       = int(tr.mop_count),
                    sweep_forbidden = bool(tr.sweep_forbidden),
                    mop_forbidden   = bool(tr.mop_forbidden),
                    center_pixel    = center,
                    pixel_count     = int(mask.sum()),
                ))
            _LOGGER.debug("Parsed %d rooms from map_room_array", len(rooms))
        except Exception as exc:
            _LOGGER.warning("Could not parse room metadata: %s", exc)

    # Fix rooms with 0 pixels (e.g. a room added after last full clean)
    # Strategy: assign top-left f9 pixels (generic swept floor) to the
    # room without pixels — these are typically rooms near the dock that
    # the firmware doesn't yet tag with a room_id in the raster.
    room_ids_fixed = room_ids.copy()
    for r in rooms:
        if r.pixel_count == 0:
            _LOGGER.debug(
                "Room %s (pixel_id=%d) has 0 pixels — applying f9 fallback",
                r.name, r.pixel_id,
            )
            mask = (
                (pixels == 0xf9) &
                (np.arange(height)[:, None] < height // 2) &
                (np.arange(width)[None, :] < width // 2)
            )
            if mask.sum() > 10:
                room_ids_fixed[mask] = r.pixel_id
                ys, xs = np.where(room_ids_fixed == r.pixel_id)
                r.center_pixel = (int(xs.mean()), int(ys.mean()))
                r.pixel_count  = int(mask.sum())
                _LOGGER.debug("Assigned %d f9 pixels to %s", r.pixel_count, r.name)

    # Compute dock position in pixel space
    if resolution_mm > 0:
        pile_col = max(0, min(width  - 1, int((pile_x_mm - origin_x_mm) / resolution_mm)))
        pile_row = max(0, min(height - 1, height - 1 - int((pile_y_mm - origin_y_mm) / resolution_mm)))
    else:
        pile_col = pile_row = 0

    return MapData(
        pixels        = pixels,
        room_ids      = room_ids_fixed,
        width         = width,
        height        = height,
        resolution_mm = resolution_mm,
        origin_x_mm   = origin_x_mm,
        origin_y_mm   = origin_y_mm,
        pile_x_mm     = pile_x_mm,
        pile_y_mm     = pile_y_mm,
        pile_pixel    = (pile_col, pile_row),
        rooms         = rooms,
        no_go_zones   = no_go_zones,
        path_points   = path_points,
    )


# ── Embedded path parsing ──────────────────────────────────────────────────────

def _parse_embedded_path(
    raw_tail: bytes,
    origin_x_mm: int,
    origin_y_mm: int,
    width: int,
    height: int,
) -> list[tuple[int, int]]:
    """
    Decode the path section embedded at the start of the map binary's tail.

    Tail layout:  [path_header(13 bytes)][LZ4_body(len bytes)][DP15_zone_frame...]

    Path header (13 bytes, all big-endian):
      [0]      version
      [1:3]    map id
      [3]      force_update
      [4]      type
      [5:9]    total_count (uint32)
      [9:11]   theta (uint16)
      [11:13]  length_after_compression (uint16)

    Each decompressed point is 4 bytes: two BE uint16 → signed via deal_pl:
      x_signed = raw_x if raw_x <= 32768 else raw_x - 65536
      y_signed = raw_y if raw_y <= 32768 else raw_y - 65536

    Coordinate conversion (derived from tuya_vacuum Layout + Path source):
      layout.origin_x = origin_x_mm / 10  (shrink_number)
      point["x"]      = x_signed / 10      (shrink_number)
      point["y"]      = -(y_signed / 10)   (reverse_y=True)
      col = point["x"] + layout.origin_x  = (x_signed + origin_x_mm) / 10
      row = point["y"] + layout.origin_y  = (-y_signed + origin_y_mm) / 10

    Returns list of (col, row) integer tuples in raster pixel space.
    Returns [] if path section is missing, too short, or cannot be decompressed.
    """
    if not _TUYA_VACUUM_AVAILABLE:
        return []
    if len(raw_tail) < 13:
        return []
    try:
        import struct as _st
        la = _st.unpack_from(">H", raw_tail, 11)[0]  # length_after_compression
        if la == 0 or 13 + la > len(raw_tail):
            _LOGGER.debug("Embedded path: no compressed data (la=%d, tail=%d)", la, len(raw_tail))
            return []
        path_lz4 = raw_tail[13:13 + la]
        decompressed = uncompress(path_lz4)
        n_pts = len(decompressed) // 4
        if n_pts == 0:
            return []
        points: list[tuple[int, int]] = []
        for i in range(n_pts):
            rx, ry = _st.unpack_from(">HH", decompressed, i * 4)
            # deal_pl: convert unsigned uint16 → signed
            x_s = rx - 65536 if rx > 32768 else rx
            y_s = ry - 65536 if ry > 32768 else ry
            col = int((x_s + origin_x_mm) / 10)
            row = int((-y_s + origin_y_mm) / 10)
            if 0 <= col < width and 0 <= row < height:
                points.append((col, row))
        _LOGGER.debug(
            "Embedded path: %d/%d points in bounds, la=%d",
            len(points), n_pts, la,
        )
        return points
    except Exception as exc:
        _LOGGER.warning("Embedded path parsing failed: %s", exc)
        return []


# ── No-go zone parsing ──────────────────────────────────────────────────────────

def _parse_trailing_zones(
    raw_tail: bytes,
    width: int,
    height: int,
    origin_x_mm: int,
    origin_y_mm: int,
    resolution_mm: int,
) -> list:
    """
    Scan the trailing section of the map binary for a DP15 no-go-zone frame
    (opcode 0x39) and decode it into world-mm rectangles.

    The trailing section layout is:
        [path data ...]  [AA 00 LL 39 01 N  zone_0 ... zone_N-1  checksum]

    Zone coordinate units: resolution_mm/10 mm per unit (= 0.5 mm for 5 mm maps).
    x_raw is negative (measured from the right in height-relative sub-pixels).
    y_raw is positive (distance from the bottom, Y-up, in sub-pixels).

    Empirically calibrated conversion to world mm (Dustin 7100 / Philips XU7100):
        x_mm = origin_x_mm + (height - 8  + x_raw / 10.0) * resolution_mm
        y_mm = origin_y_mm + (y_raw / 10.0 + 18.0)        * resolution_mm
    """
    frame = _find_zone_frame(raw_tail)
    if frame is None:
        _LOGGER.debug("No zone frame found in map trailing section")
        return []
    return _decode_zone_frame(frame, width, height, origin_x_mm, origin_y_mm, resolution_mm)


def _find_zone_frame(raw_tail: bytes) -> Optional[bytes]:
    """
    Search the last 256 bytes of the trailing section for a DP15 frame
    with opcode 0x39 (no-go zones).  Validates the checksum (sum of body mod 256).
    """
    search_from = max(0, len(raw_tail) - 256)
    for i in range(len(raw_tail) - 6, search_from - 1, -1):
        if raw_tail[i] != 0xAA:
            continue
        if raw_tail[i + 1] != 0x00:
            continue
        body_len = raw_tail[i + 2]
        if body_len < 3:
            continue
        opcode = raw_tail[i + 3]
        if opcode != 0x39:
            continue
        frame_end = i + 3 + body_len + 1  # AA + hi + lo + body + checksum
        if frame_end > len(raw_tail):
            continue
        frame = raw_tail[i:frame_end]
        # Checksum = sum of body bytes (frame[3:-1]) mod 256
        if (sum(frame[3:-1]) & 0xFF) == frame[-1]:
            _LOGGER.debug(
                "Found zone frame at offset %d: %d bytes, %d zones",
                i, len(frame), frame[5],
            )
            return frame
    return None


def _decode_zone_frame(
    frame: bytes,
    width: int,
    height: int,
    origin_x_mm: int,
    origin_y_mm: int,
    resolution_mm: int,
) -> list:
    """
    Decode a validated DP15 opcode-0x39 frame into world-mm bounding boxes.
    Returns list of (x1_mm, y1_mm, x2_mm, y2_mm).
    """
    import struct as _st
    # frame layout: AA len_hi len_lo 0x39 0x01 n_zones [18 bytes × n_zones] checksum
    n_zones = frame[5]
    zones = []
    for i in range(n_zones):
        off = 6 + i * 18
        if off + 18 > len(frame) - 1:
            break
        # zone_type = frame[off]   (0x00 = no-go rectangle, 0x02 = virtual wall)
        n_corners = frame[off + 1]
        if n_corners != 4:
            _LOGGER.debug("Zone %d: unexpected corner count %d, skipping", i, n_corners)
            continue
        xs_mm: list[float] = []
        ys_mm: list[float] = []
        for j in range(4):
            x_raw, y_raw = _st.unpack_from(">hh", frame, off + 2 + j * 4)
            x_mm = origin_x_mm + (height - 8 + x_raw / 10.0) * resolution_mm
            y_mm = origin_y_mm + (y_raw  / 10.0 + 18.0)      * resolution_mm
            xs_mm.append(x_mm)
            ys_mm.append(y_mm)
        x1, y1, x2, y2 = min(xs_mm), min(ys_mm), max(xs_mm), max(ys_mm)
        _LOGGER.debug(
            "Zone %d (type=0x%02X): world mm (%.0f, %.0f)→(%.0f, %.0f)",
            i, frame[off], x1, y1, x2, y2,
        )
        zones.append((x1, y1, x2, y2))
    return zones


# ── Path parser ────────────────────────────────────────────────────────────────

def parse_path(data: bytes, map_data: MapData) -> list[tuple[int, int]]:
    """
    Parse a Tuya vacuum realtime path binary (map_type=1 from realtime-map API).

    This path format is a standalone file — different from the path section
    embedded in saved .bin maps (which _parse_embedded_path handles instead).

    NOTE: the realtime-map endpoint returns result=[] on this device/tier, so
    this function is currently unused.  It's kept for future use if the API
    becomes available.

    Coordinate conversion (same as _parse_embedded_path):
      col = (point_x_signed + origin_x_mm) / 10
      row = (-point_y_signed + origin_y_mm) / 10
    where point values come from tuya_vacuum Path (deal_pl + shrink_number applied,
    so point_x = raw_signed/10 → multiply back for the integer formula).

    Returns list of (col, row) in raster pixel space, [] on any error.
    """
    if not _TUYA_VACUUM_AVAILABLE:
        return []
    try:
        from tuya_vacuum.map.path import Path as TuyaPath, PATH_HEADER_LENGTH
        # TuyaPath expects the path section only (header + compressed body).
        # Extract length_after_compression from header to trim correctly.
        import struct as _st
        la = _st.unpack_from(">H", data, 11)[0]
        path_only = data[:13 + la]  # header(13) + lz4 body only — no zone frame
        tp = TuyaPath(path_only)
        ox_mm = map_data.origin_x_mm
        oy_mm = map_data.origin_y_mm
        w, h = map_data.width, map_data.height
        points: list[tuple[int, int]] = []
        for pt in tp._path_data:
            # pt["x"] = raw_signed/10, pt["y"] = -raw_signed/10 (reverse_y=True)
            col = int(pt["x"] * 10 + ox_mm) // 10
            row = int(-pt["y"] * 10 + oy_mm) // 10
            if 0 <= col < w and 0 <= row < h:
                points.append((col, row))
        _LOGGER.debug("Parsed %d realtime path points", len(points))
        return points
    except Exception as exc:
        _LOGGER.warning("parse_path failed: %s", exc)
        return []
