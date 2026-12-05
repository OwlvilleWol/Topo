"""Draw the plugin's icons (standard library only, so no image packages are needed).

    python tools/make_icons.py          # rewrites kicad_plugin/icon_64.png and kicad_plugin/icons/

The base icon is a set of contour lines. Each action's icon puts a glyph over it in the
lower right, with a transparent gap around the glyph so it reads on light and dark toolbars:
export (arrow out of a tray), import (arrow into a tray), assign group (chip and +),
assign nets (parallel routing and +).
"""
from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = (0x1F, 0x8A, 0x70)            # contour teal
GLYPH = (0xE8, 0x77, 0x2E)           # orange: stands out on light and dark
HALO = 0.065                         # gap around the glyph, in icon widths
SIZES = (24, 48)
SAMPLES = 4                          # supersampling per axis for the glyph


# --- the base: contour lines ---------------------------------------------------------------

def contour_alpha(x: float, y: float, size: int) -> float:
    """The original icon's alpha at pixel centre (x, y)."""
    cx, cy = size * 0.46, size * 0.54
    dx, dy = (x - cx) / size, (y - cy) / size
    r = math.hypot(dx * 1.15, dy) + 0.03 * math.sin(math.atan2(dy, dx) * 3)
    band = r / 0.11
    edge = abs(band - round(band)) * 0.11 * size
    if r < 0.06:
        return 1.0
    return max(0.0, min(1.0, 1.6 - edge)) if r < 0.47 and round(band) >= 1 else 0.0


# --- glyph shapes, in icon units (0..1): each gives the distance from a point to it -----------

def seg(a, b, width):
    (ax, ay), (bx, by) = a, b

    def distance(x, y):
        dx, dy = bx - ax, by - ay
        length2 = dx * dx + dy * dy
        t = 0.0 if length2 == 0 else max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / length2))
        return max(0.0, math.hypot(x - ax - t * dx, y - ay - t * dy) - width / 2)
    return distance


def path(points, width):
    parts = [seg(a, b, width) for a, b in zip(points, points[1:])]
    return lambda x, y: min(part(x, y) for part in parts)


def rect(x1, y1, x2, y2):
    return lambda x, y: math.hypot(max(x1 - x, 0.0, x - x2), max(y1 - y, 0.0, y - y2))


def poly(points):
    edges = [seg(a, b, 0.0) for a, b in zip(points, points[1:] + points[:1])]

    def distance(x, y):
        inside = False
        for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1]):
            if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
                inside = not inside
        return 0.0 if inside else min(edge(x, y) for edge in edges)
    return distance


# --- the glyphs ---------------------------------------------------------------------------------

STROKE = 0.095


def tray():
    return [path([(0.48, 0.70), (0.48, 0.93), (0.95, 0.93), (0.95, 0.70)], STROKE)]


def export_glyph():
    return tray() + [seg((0.715, 0.82), (0.715, 0.52), STROKE),
                     poly([(0.55, 0.58), (0.715, 0.36), (0.88, 0.58)])]


def import_glyph():
    return tray() + [seg((0.715, 0.38), (0.715, 0.66), STROKE),
                     poly([(0.55, 0.62), (0.715, 0.84), (0.88, 0.62)])]


def plus():
    return [seg((0.80, 0.06), (0.80, 0.36), 0.10), seg((0.65, 0.21), (0.95, 0.21), 0.10)]


def group_glyph():
    pins = []
    for y in (0.65, 0.81):
        pins += [seg((0.42, y), (0.52, y), 0.085), seg((0.86, y), (0.96, y), 0.085)]
    return [rect(0.52, 0.55, 0.86, 0.91)] + pins + plus()


def nets_glyph():
    lines, spacing, bend = [], 0.165, 0.64
    for i in range(3):
        y = 0.52 + i * spacing
        x = bend - i * spacing * math.tan(math.radians(22.5))   # inner tracks turn earlier
        lines.append(path([(0.40, y), (x, y), (x + 0.95 - y, 0.95)], 0.085))
    return lines + plus()


GLYPHS = {"export": export_glyph, "import": import_glyph, "assign_group": group_glyph, "assign_nets": nets_glyph}


# --- drawing --------------------------------------------------------------------------------------

def render(size: int, shapes=()) -> bytes:
    rows = []
    offsets = [(i + 0.5) / SAMPLES for i in range(SAMPLES)]
    for py in range(size):
        row = bytearray([0])
        for px in range(size):
            glyph = halo = 0.0
            if shapes:
                for oy in offsets:
                    for ox in offsets:
                        u, v = (px + ox) / size, (py + oy) / size
                        d = min(shape(u, v) for shape in shapes)
                        glyph += d <= 0.0
                        halo += d <= HALO
                glyph /= SAMPLES * SAMPLES
                halo /= SAMPLES * SAMPLES
            base = contour_alpha(px + 0.5, py + 0.5, size) * (1.0 - halo)
            alpha = glyph + base * (1.0 - glyph)
            if alpha <= 0:
                row += bytes(4)
                continue
            color = [round((g * glyph + b * base * (1.0 - glyph)) / alpha) for g, b in zip(GLYPH, BASE)]
            row += bytes((*color, round(alpha * 255)))
        rows.append(bytes(row))
    raw = zlib.compress(b"".join(rows), 9)
    chunk = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", raw) + chunk(b"IEND", b""))


def main() -> None:
    plugin = ROOT / "kicad_plugin"
    (plugin / "icon_64.png").write_bytes(render(64))          # the package icon in KiCad's plugin manager
    (plugin / "icons").mkdir(exist_ok=True)
    for name, glyph in GLYPHS.items():
        for size in SIZES:
            target = plugin / "icons" / f"{name}_{size}.png"
            target.write_bytes(render(size, glyph()))
            print(target.relative_to(ROOT))


if __name__ == "__main__":
    main()
