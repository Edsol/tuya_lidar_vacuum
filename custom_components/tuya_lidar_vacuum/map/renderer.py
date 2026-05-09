"""
Tuya LIDAR Vacuum — Map Renderer
==================================
Renders a MapData object into a PNG image matching the Tuya app visual style.

Light color scheme:
  - Near-white background for outside/unmapped areas
  - Medium-gray walls/obstacles
  - Light-blue generic floor
  - Pastel room colors
  - Darker room-tinted shading for in-room furniture/obstacles
  - Thin dark 1-px border lines between rooms (detected in scaled space)
  - Blue dock marker with white center dot
  - Dark pill badges for room labels
"""

from __future__ import annotations

import io
import logging
from typing import Optional

import numpy as np
from PIL import Image, ImageDraw

from .parser import MapData
from ..const import (
    MAP_COLOR_BG, MAP_COLOR_WALL, MAP_COLOR_FLOOR,
    MAP_COLOR_BOUNDARY, MAP_COLOR_UNEXPLORED, MAP_COLOR_BORDER,
    MAP_COLOR_DOCK, MAP_PIXEL_SCALE,
)

_LOGGER = logging.getLogger(__name__)

# Label badge style
_BADGE_BG      = (55, 55, 60)
_BADGE_TEXT    = (255, 255, 255)
_ICON_ACTIVE   = (220, 220, 230)   # active icon fill
_ICON_INACTIVE = (100, 100, 108)   # inactive (unfilled) icon fill
_CHAR_W     = 6   # approximate width per character (default Pillow font)
_CHAR_H     = 8   # approximate height (default Pillow font)
_PAD_X      = 5
_PAD_Y      = 3
_LINE_GAP   = 2   # gap between room name and icon row

# Icon row geometry (pixels, in rendered/scaled space)
_ICON_ROW_H  = 8    # total height reserved for icon row
_BAR_W       = 3    # width of each signal bar
_BAR_GAP     = 1    # gap between bars
_DROP_W      = 5    # width of each water drop
_DROP_GAP    = 2    # gap between drops
_ICON_SEP    = 6    # gap between fan group and water group

# No-go zone style — #80F5A623 = RGBA(245,166,35,128) as in official Tuya app
_NOGO_FILL    = (245, 166,  35, 128)  # semi-transparent orange fill
_NOGO_OUTLINE = (245, 166,  35)       # orange border
_NOGO_X       = (220, 140,  20)       # slightly darker orange X lines
_NOGO_LINE_W  = 2                     # line width (px, in scaled space)

# Path style
_PATH_COLOR = (255, 255, 255)         # white line, matching official Tuya app
_PATH_WIDTH = 2                       # line width in scaled pixels

# Robot marker style
_ROBOT_COLOR   = (255, 255, 255)      # white fill
_ROBOT_OUTLINE = (60, 120, 220)       # blue border
_ROBOT_RADIUS  = 5                    # radius in scaled pixels


def _icon_row_width(fan: int, water_level: int) -> int:
    """Total pixel width of the icon row (fan bars + separator + water drops)."""
    fan_w   = 4 * _BAR_W + 3 * _BAR_GAP
    water_w = max(water_level, 1) * _DROP_W + (max(water_level, 1) - 1) * _DROP_GAP
    return fan_w + _ICON_SEP + water_w


def _draw_fan_bars(draw: "ImageDraw.ImageDraw", left: int, top: int, level: int) -> None:
    """Draw 4 signal-bar fan speed indicator. level=0..3 (bars filled = level+1)."""
    bar_heights = [2, 4, 6, 8]
    for i, bh in enumerate(bar_heights):
        x0 = left + i * (_BAR_W + _BAR_GAP)
        y0 = top  + (_ICON_ROW_H - bh)
        x1 = x0 + _BAR_W - 1
        y1 = top + _ICON_ROW_H - 1
        color = _ICON_ACTIVE if i <= level else _ICON_INACTIVE
        draw.rectangle((x0, y0, x1, y1), fill=color)


def _draw_water_drops(draw: "ImageDraw.ImageDraw", left: int, top: int, level: int) -> None:
    """Draw water level indicator: 1 drop always shown (grey if 0), filled = level."""
    n_drops = max(level, 1)
    for i in range(n_drops):
        x0 = left + i * (_DROP_W + _DROP_GAP)
        # Teardrop: small circle top + triangle pointing down
        cy = top + 3
        cx = x0 + _DROP_W // 2
        color = _ICON_ACTIVE if i < level else _ICON_INACTIVE
        # Circle (top of drop)
        draw.ellipse((cx - 2, cy - 2, cx + 2, cy + 2), fill=color)
        # Triangle (bottom of drop)
        draw.polygon(
            [(cx - 2, cy + 1), (cx + 2, cy + 1), (cx, top + _ICON_ROW_H - 1)],
            fill=color,
        )


def render_map(
    map_data: MapData,
    scale: int = MAP_PIXEL_SCALE,
    show_labels: bool = True,
    show_dock: bool = True,
    highlight_room_id: Optional[int] = None,
    robot_pixel: Optional[tuple[int, int]] = None,
) -> bytes:
    """
    Render the map as a PNG image.

    Args:
        map_data:          Parsed map data from parser.parse_map().
        scale:             Upscale factor (3 = each raw pixel → 3×3 output pixels).
        show_labels:       Draw room name labels on the map.
        show_dock:         Draw charging dock marker.
        highlight_room_id: If set, highlight only this room (dim the rest).

    Returns:
        PNG image as bytes, suitable for a HA camera entity.
    """
    try:
        _LOGGER.debug(
            "render_map called: scale=%d bg=%s wall=%s",
            scale, MAP_COLOR_BG, MAP_COLOR_WALL,
        )
        img = _render_internal(
            map_data, scale, show_labels, show_dock, highlight_room_id, robot_pixel
        )
        buf = io.BytesIO()
        img.save(buf, format="PNG", optimize=True)
        return buf.getvalue()
    except Exception as exc:
        _LOGGER.exception("Map rendering failed: %s", exc)
        return _render_error_image(scale)


def _render_internal(
    md: MapData,
    scale: int,
    show_labels: bool,
    show_dock: bool,
    highlight_room_id: Optional[int],
    robot_pixel: Optional[tuple[int, int]] = None,
) -> Image.Image:
    pix = md.pixels           # shape (H, W), raw byte per pixel
    rid = md.room_ids         # pix >> 2, shape (H, W)
    h, w = md.height, md.width

    # pixel_type occupies bits[1:0]:
    #   0 = unswept floor   1 = swept floor   3 = obstacle / furniture
    ptype = pix & 0x03

    # ── Base raster layer (raw resolution) ───────────────────────────────────
    rgb = np.full((h, w, 3), MAP_COLOR_BG, dtype=np.uint8)

    # Explored but unclassified floor (room_id=0, non-zero pixel)
    rgb[(rid == 0) & (pix != 0x00)] = MAP_COLOR_UNEXPLORED

    # Internal boundaries (room_id=61 / pixel 0xF4)
    rgb[rid == 61] = MAP_COLOR_BOUNDARY

    # Generic swept floor without a room assignment (room_id=62 / pixel 0xF9)
    rgb[rid == 62] = MAP_COLOR_FLOOR

    # Room colors + in-room furniture
    for room in md.rooms:
        col = room.color_rgb
        if highlight_room_id is not None and room.id != highlight_room_id:
            # Fade non-selected rooms toward the background
            col = tuple(min(255, int(c * 0.55 + 255 * 0.45)) for c in col)

        room_mask = rid == room.pixel_id

        # Floor pixels of this room
        floor_mask = room_mask & (ptype != 3)
        rgb[floor_mask] = col

        # In-room obstacle pixels (furniture, raised thresholds, etc.)
        # pixel_type=3 AND not full boundary wall (pix != 0xFF)
        furn_mask = room_mask & (ptype == 3) & (pix != 0xFF)
        if furn_mask.any():
            # Darken the room color ~25 % to create a furniture shade
            furn_col = tuple(max(0, int(c * 0.72)) for c in col)
            rgb[furn_mask] = furn_col

    # Full walls / boundary obstacles drawn last so they are never hidden
    rgb[pix == 0xFF] = MAP_COLOR_WALL

    # ── Upscale (nearest-neighbour) ───────────────────────────────────────────
    img = Image.fromarray(rgb, "RGB")
    img = img.resize((w * scale, h * scale), Image.NEAREST)

    # ── Thin 1-px room borders in *scaled* space ──────────────────────────────
    # Upscale rid so we can detect edges after resize (1 px = 1 output px).
    rid_img = Image.fromarray(rid.astype(np.uint8), "L")
    rid_s   = np.array(rid_img.resize((w * scale, h * scale), Image.NEAREST))
    pix_img = Image.fromarray(pix, "L")
    pix_s   = np.array(pix_img.resize((w * scale, h * scale), Image.NEAREST))

    border_s = (
        (np.roll(rid_s,  1, axis=1) != rid_s) |
        (np.roll(rid_s, -1, axis=1) != rid_s) |
        (np.roll(rid_s,  1, axis=0) != rid_s) |
        (np.roll(rid_s, -1, axis=0) != rid_s)
    ) & (pix_s != 0xFF) & (pix_s != 0x00) & (rid_s < 63)

    img_arr = np.array(img)
    img_arr[border_s] = MAP_COLOR_BORDER
    img = Image.fromarray(img_arr, "RGB")

    draw = ImageDraw.Draw(img)

    # ── Charging dock marker ──────────────────────────────────────────────────
    if show_dock:
        px, py = md.pile_pixel
        if 0 <= px < w and 0 <= py < h:
            cx = px * scale + scale // 2
            cy = py * scale + scale // 2
            r_outer = max(6, scale * 3)
            r_inner = max(2, scale)
            draw.ellipse(
                (cx - r_outer, cy - r_outer, cx + r_outer, cy + r_outer),
                fill=MAP_COLOR_DOCK,
                outline=(255, 255, 255),
                width=max(1, scale // 3),
            )
            draw.ellipse(
                (cx - r_inner, cy - r_inner, cx + r_inner, cy + r_inner),
                fill=(255, 255, 255),
            )

    # ── No-go zones (red rectangle + X) ──────────────────────────────────────
    for (x1mm, y1mm, x2mm, y2mm) in getattr(md, "no_go_zones", []):
        try:
            px1, py1 = md.world_to_pixel(x1mm, y1mm)
            px2, py2 = md.world_to_pixel(x2mm, y2mm)
        except Exception:
            continue
        left   = min(px1, px2) * scale
        top    = min(py1, py2) * scale
        right  = max(px1, px2) * scale
        bottom = max(py1, py2) * scale
        # Skip degenerate zones
        if right <= left or bottom <= top:
            continue
        # Semi-transparent red fill via a temporary overlay
        overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
        od = ImageDraw.Draw(overlay)
        od.rectangle(
            (left, top, right, bottom),
            fill=_NOGO_FILL,
        )
        img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
        draw = ImageDraw.Draw(img)
        # Red border
        draw.rectangle(
            (left, top, right, bottom),
            outline=_NOGO_OUTLINE,
            width=_NOGO_LINE_W,
        )
        # Red X
        draw.line((left, top, right, bottom), fill=_NOGO_X, width=_NOGO_LINE_W)
        draw.line((left, bottom, right, top), fill=_NOGO_X, width=_NOGO_LINE_W)

    # ── Cleaning path ─────────────────────────────────────────────────────────
    if len(md.path_points) >= 2:
        coords = []
        for col, row in md.path_points:
            coords.append(col * scale + scale // 2)
            coords.append(row * scale + scale // 2)
        draw.line(coords, fill=_PATH_COLOR, width=_PATH_WIDTH, joint="curve")

    # ── Robot position marker ─────────────────────────────────────────────────
    if robot_pixel is not None:
        rx, ry = robot_pixel
        if 0 <= rx < w and 0 <= ry < h:
            cx = rx * scale + scale // 2
            cy = ry * scale + scale // 2
            r = max(_ROBOT_RADIUS, scale * 2)
            draw.ellipse(
                (cx - r, cy - r, cx + r, cy + r),
                fill=_ROBOT_COLOR,
                outline=_ROBOT_OUTLINE,
                width=max(2, scale // 2),
            )
            # Small center dot
            rd = max(2, scale // 2)
            draw.ellipse(
                (cx - rd, cy - rd, cx + rd, cy + rd),
                fill=_ROBOT_OUTLINE,
            )

    # ── Room name labels (dark rounded pill badge, white text + icons) ───────
    if show_labels:
        for room in md.rooms:
            if room.pixel_count == 0:
                continue
            cx_l = room.center_pixel[0] * scale + scale // 2
            cy_l = room.center_pixel[1] * scale + scale // 2

            label = room.name
            lw1   = len(label) * _CHAR_W
            lw2   = _icon_row_width(room.fan, room.water_level)
            tw    = max(lw1, lw2)
            th    = _CHAR_H + _LINE_GAP + _ICON_ROW_H

            bx0 = cx_l - tw // 2 - _PAD_X
            by0 = cy_l - th // 2 - _PAD_Y
            bx1 = cx_l + tw // 2 + _PAD_X
            by1 = cy_l + th // 2 + _PAD_Y

            # Rounded rect background
            r = _PAD_Y + 1
            draw.rectangle((bx0 + r, by0, bx1 - r, by1), fill=_BADGE_BG)
            draw.rectangle((bx0, by0 + r, bx1, by1 - r), fill=_BADGE_BG)
            for ex, ey in [
                (bx0,        by0),
                (bx1 - 2*r, by0),
                (bx0,        by1 - 2*r),
                (bx1 - 2*r, by1 - 2*r),
            ]:
                draw.ellipse((ex, ey, ex + 2*r, ey + 2*r), fill=_BADGE_BG)

            # Line 1: room name
            y_line1 = cy_l - th // 2
            draw.text((cx_l - lw1 // 2, y_line1), label, fill=_BADGE_TEXT)

            # Line 2: fan bars + water drops icons
            y_icons = y_line1 + _CHAR_H + _LINE_GAP
            icon_left = cx_l - lw2 // 2
            _draw_fan_bars(draw, icon_left, y_icons, room.fan)
            water_left = icon_left + 4 * _BAR_W + 3 * _BAR_GAP + _ICON_SEP
            _draw_water_drops(draw, water_left, y_icons, room.water_level)

    return img


def _render_error_image(scale: int) -> bytes:
    img = Image.new("RGB", (400, 300), (220, 220, 225))
    draw = ImageDraw.Draw(img)
    draw.text((120, 140), "Map unavailable", fill=(100, 100, 110))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()
