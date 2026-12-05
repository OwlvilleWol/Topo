"""2D geometry in KiCad's board frame: millimetres, Y pointing down, angles in degrees with
positive meaning counter-clockwise on screen (as in the file's (at x y angle))."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable, Sequence

Point = "tuple[float, float]"


def rotate(x: float, y: float, degrees: float) -> tuple[float, float]:
    """Rotate a vector the way KiCad does (Y down, positive = counter-clockwise on screen)."""
    if degrees % 360 == 0:
        return x, y
    a = math.radians(degrees)
    c, s = math.cos(a), math.sin(a)
    return x * c + y * s, -x * s + y * c


@dataclass(frozen=True)
class Pose:
    """A rigid placement: rotate by angle, then translate by (x, y). Maps local -> board."""
    x: float = 0.0
    y: float = 0.0
    angle: float = 0.0

    def apply(self, point: Sequence[float]) -> tuple[float, float]:
        rx, ry = rotate(point[0], point[1], self.angle)
        return rx + self.x, ry + self.y

    def apply_all(self, pts: Iterable[Sequence[float]]) -> list[tuple[float, float]]:
        return [self.apply(p) for p in pts]

    def inverse(self) -> "Pose":
        ix, iy = rotate(-self.x, -self.y, -self.angle)
        return Pose(ix, iy, normalize(-self.angle))

    def then(self, other: "Pose") -> "Pose":
        """This pose followed by other: (other ∘ self)."""
        x, y = other.apply((self.x, self.y))
        return Pose(x, y, normalize(self.angle + other.angle))

    def is_identity(self, tolerance: float = 1e-6) -> bool:
        return (abs(self.x) < tolerance and abs(self.y) < tolerance
                and abs(normalize(self.angle + 180) - 180) < tolerance)


def normalize(degrees: float) -> float:
    """Into [0, 360), with values within 1e-9 of 360 snapped to 0."""
    result = degrees % 360.0
    return 0.0 if abs(result - 360.0) < 1e-9 else result


def delta(old: Pose, new: Pose) -> Pose:
    """The transform that moves something placed at old to new: new ∘ old⁻¹."""
    return old.inverse().then(new)


def convex_hull(pts: Iterable[Sequence[float]]) -> list[tuple[float, float]]:
    """Andrew's monotone chain. Counter-clockwise in math orientation; fewer than 3 distinct
    points come back as they are."""
    unique = sorted(set((float(p[0]), float(p[1])) for p in pts))
    if len(unique) < 3:
        return unique

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower: list[tuple[float, float]] = []
    for p in unique:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    upper: list[tuple[float, float]] = []
    for p in reversed(unique):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def bbox(pts: Iterable[Sequence[float]]) -> tuple[float, float, float, float]:
    xs, ys = zip(*((p[0], p[1]) for p in pts))
    return min(xs), min(ys), max(xs), max(ys)


def inside(point: Sequence[float], polygon: Sequence[Sequence[float]], tolerance: float = 1e-6) -> bool:
    """Point in polygon (even-odd), points on an edge counting as inside."""
    x, y = point
    n = len(polygon)
    if n < 3:
        return False
    result = False
    for i in range(n):
        (x1, y1), (x2, y2) = polygon[i], polygon[(i - 1) % n]
        if _on_segment(x, y, x1, y1, x2, y2, tolerance):
            return True
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            result = not result
    return result


def _on_segment(x, y, x1, y1, x2, y2, tolerance):
    dx, dy = x2 - x1, y2 - y1
    length2 = dx * dx + dy * dy
    t = 0.0 if length2 == 0 else max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / length2))
    return math.hypot(x - (x1 + t * dx), y - (y1 + t * dy)) <= tolerance


def circle_points(cx: float, cy: float, radius: float, segments: int = 16) -> list[tuple[float, float]]:
    return [(cx + radius * math.cos(2 * math.pi * i / segments),
             cy + radius * math.sin(2 * math.pi * i / segments)) for i in range(segments)]


def offset_hull(pts: Iterable[Sequence[float]], margin: float, segments: int = 8) -> list[tuple[float, float]]:
    """Convex hull grown by margin (each point replaced by a small circle)."""
    pts = list(pts)
    if margin <= 0:
        return convex_hull(pts)
    grown = [q for p in pts for q in circle_points(p[0], p[1], margin, segments)]
    return convex_hull(grown)
