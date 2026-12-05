"""Read a .kicad_pcb (file text or Board.get_as_string()) into plain objects, with all
geometry converted to the board frame. The parsed nodes are kept (`node`) for copying."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Iterable

from . import sexpr
from .geometry import Pose, circle_points
from .sexpr import child, children, num, points, value, xy

COURTYARD_LAYERS = ("F.CrtYd", "B.CrtYd")


@dataclass
class Layer:
    id: int
    name: str
    kind: str
    user_name: str = ""

    @property
    def copper(self) -> bool:
        return self.name.endswith(".Cu")


@dataclass
class Shape:
    """A graphic (fp_* or gr_*), as a polyline or polygon in board coordinates."""
    kind: str                      # line, arc, rect, circle, poly, curve, text
    layer: str
    points: list                   # board coordinates
    width: float = 0.0
    filled: bool = False
    closed: bool = False
    net: str = ""
    uuid: str = ""
    node: list | None = None


@dataclass
class Pad:
    number: str
    kind: str                      # smd, thru_hole, np_thru_hole, connect
    shape: str
    layers: list                   # expanded copper and technical layer names
    net: str
    center: tuple
    angle: float                   # absolute orientation, as the file stores it
    size: tuple
    drill: float = 0.0
    outline: list = field(default_factory=list)   # polygon in board coordinates
    uuid: str = ""
    node: list | None = None

    @property
    def copper_layers(self) -> list:
        return [layer for layer in self.layers if layer.endswith(".Cu")]

    @property
    def through(self) -> bool:
        return self.kind in ("thru_hole", "np_thru_hole")


@dataclass
class Footprint:
    uuid: str
    reference: str
    lib_id: str
    pose: Pose
    layer: str
    classes: list
    locked: bool
    pads: list
    shapes: list
    node: list | None = None
    fields: dict = field(default_factory=dict)     # property name -> text

    @property
    def courtyard(self) -> list:
        return [s for s in self.shapes if s.layer in COURTYARD_LAYERS]

    def extent_points(self) -> list:
        """Courtyard points, or failing that every pad and graphic point."""
        pts = [p for s in self.courtyard for p in s.points]
        if not pts:
            pts = [p for pad in self.pads for p in pad.outline] + [p for s in self.shapes for p in s.points]
        return pts or [(self.pose.x, self.pose.y)]


@dataclass
class Track:
    uuid: str
    net: str
    layer: str
    width: float
    start: tuple
    end: tuple
    mid: tuple | None = None       # arcs only
    locked: bool = False
    node: list | None = None

    @property
    def points(self) -> list:
        return [self.start, self.mid, self.end] if self.mid else [self.start, self.end]


@dataclass
class Via:
    uuid: str
    net: str
    at: tuple
    size: float
    drill: float
    layers: list
    locked: bool = False
    node: list | None = None

    @property
    def points(self) -> list:
        return [self.at]


@dataclass
class Zone:
    uuid: str
    net: str
    layers: list
    outline: list                  # main outline, board coordinates
    keepout: bool
    name: str = ""
    node: list | None = None

    @property
    def points(self) -> list:
        return self.outline


@dataclass
class Board:
    version: int
    layers: list
    footprints: list
    tracks: list
    vias: list
    zones: list
    shapes: list                   # board-level graphics
    node: list

    @property
    def copper_layers(self) -> list:
        return [layer.name for layer in self.layers if layer.copper]

    @property
    def outline(self) -> list:
        return [s for s in self.shapes if s.layer == "Edge.Cuts"]

    def nets(self) -> set:
        found = {pad.net for fp in self.footprints for pad in fp.pads}
        found |= {item.net for item in (*self.tracks, *self.vias, *self.zones)}
        found.discard("")
        return found

    def footprint(self, uuid: str) -> Footprint | None:
        return next((fp for fp in self.footprints if fp.uuid == uuid), None)


# --- parsing -----------------------------------------------------------------------------

def parse(text: str) -> Board:
    root = sexpr.loads(text)
    if sexpr.tag(root) != "kicad_pcb":
        raise ValueError("not a kicad_pcb document")
    layers = [Layer(int(num(entry[0])), str(entry[1]), str(entry[2]) if len(entry) > 2 else "",
                    str(entry[3]) if len(entry) > 3 else "")
              for entry in (child(root, "layers") or [])[1:] if isinstance(entry, list)]
    copper = [layer.name for layer in layers if layer.copper]
    board = Board(int(num(value(root, "version"), 0)), layers, [], [], [], [], [], root)
    for node in root[1:]:
        kind = sexpr.tag(node)
        if kind == "footprint":
            board.footprints.append(_footprint(node, copper))
        elif kind in ("segment", "arc"):
            board.tracks.append(_track(node))
        elif kind == "via":
            board.vias.append(_via(node, copper))
        elif kind == "zone":
            board.zones.append(_zone(node, copper))
        elif kind and kind.startswith("gr_") and kind != "gr_text":
            shape = _shape(node, Pose())
            if shape is not None:
                board.shapes.append(shape)
    return board


def _uuid(node) -> str:
    return str(value(node, "uuid", value(node, "tstamp", "")))


def _locked(node) -> bool:
    flag = value(node, "locked")
    return (flag is not None and str(flag) == "yes") or any(item == "locked" for item in node[1:3])


def _net(node) -> str:
    """(net "GND") in KiCad 10; (net 3 "GND") or (net 3)(net_name "GND") before."""
    found = child(node, "net")
    name = value(node, "net_name")
    if name is not None:
        return str(name)
    if found is None or len(found) < 2:
        return ""
    return str(found[-1]) if len(found) > 2 or not isinstance(found[1], sexpr.Sym) else ""


def expand_layers(names: Iterable, copper: list) -> list:
    result = []
    for name in names:
        name = str(name)
        if name == "*.Cu":
            result.extend(copper)
        elif name == "F&B.Cu":
            result.extend(layer for layer in copper if layer in ("F.Cu", "B.Cu"))
        elif name.startswith("*."):
            result.extend(f"{side}.{name[2:]}" for side in ("F", "B"))
        else:
            result.append(name)
    return list(dict.fromkeys(result))


def _footprint(node, copper) -> Footprint:
    at = child(node, "at")
    pose = Pose(*xy(at), num(at[3]) if at is not None and len(at) > 3 else 0.0)
    fields = {str(prop[1]): str(prop[2]) for prop in children(node, "property") if len(prop) > 2}
    reference = fields.get("Reference", "")
    if not reference:  # pre-KiCad 8 files
        for text in children(node, "fp_text"):
            if len(text) > 2 and text[1] == "reference":
                reference = str(text[2])
    classes_node = child(node, "component_classes")
    classes = [str(c[1]) for c in children(classes_node, "class")] if classes_node else []
    pads = [_pad(p, pose, copper) for p in children(node, "pad")]
    shapes = []
    for item in node[1:]:
        kind = sexpr.tag(item)
        if kind and kind.startswith("fp_") and kind != "fp_text":
            shape = _shape(item, pose)
            if shape is not None:
                shapes.append(shape)
    return Footprint(_uuid(node), reference, str(node[1]) if len(node) > 1 else "", pose,
                     str(value(node, "layer", "F.Cu")), classes, _locked(node), pads, shapes, node, fields)


def _pad(node, fp_pose: Pose, copper) -> Pad:
    at = child(node, "at")
    local = xy(at)
    angle = num(at[3]) if at is not None and len(at) > 3 else 0.0
    center = fp_pose.apply(local)
    size_node = child(node, "size")
    size = xy(size_node, (0.0, 0.0))
    drill_node = child(node, "drill")
    drill = 0.0
    if drill_node is not None:
        numbers = [num(a) for a in drill_node[1:] if not isinstance(a, list) and a != "oval"]
        drill = max(numbers) if numbers else 0.0
    layers = expand_layers((child(node, "layers") or [None])[1:], copper)
    shape = str(node[3]) if len(node) > 3 else "rect"
    pad = Pad(str(node[1]), str(node[2]), shape, layers, _net(node),
              center, angle, size, drill, [], _uuid(node), node)
    pad.outline = _pad_outline(pad, node)
    return pad


def _pad_outline(pad: Pad, node) -> list:
    """The pad's copper as a polygon (corners only for rect-like shapes, circles as 16-gons)."""
    pose = Pose(pad.center[0], pad.center[1], pad.angle)
    w, h = pad.size
    if pad.shape == "circle":
        return circle_points(pad.center[0], pad.center[1], w / 2)
    if pad.shape == "oval":
        r = min(w, h) / 2
        dx, dy = max(0.0, w / 2 - r), max(0.0, h / 2 - r)
        local = [p for c in ((-dx, -dy), (dx, dy)) for p in circle_points(c[0], c[1], r, 12)]
        return pose.apply_all(local)
    if pad.shape == "custom":
        local = []
        primitives = child(node, "primitives")
        for primitive in (primitives or [])[1:]:
            shape = _shape(primitive, Pose())
            if shape is not None:
                if shape.width:
                    local.extend(q for p in shape.points for q in circle_points(p[0], p[1], shape.width / 2, 8))
                else:
                    local.extend(shape.points)
        local.extend([(-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)])
        return pose.apply_all(local)
    return pose.apply_all([(-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)])


def _shape(node, pose: Pose) -> Shape | None:
    kind = sexpr.tag(node).split("_", 1)[1]
    layer = str(value(node, "layer", ""))
    stroke = child(node, "stroke")
    width = num(value(stroke, "width")) if stroke is not None else num(value(node, "width"))
    fill = value(node, "fill")
    filled = fill is not None and str(fill) in ("yes", "solid")
    closed = kind in ("rect", "circle", "poly")
    if kind == "line":
        local = [xy(child(node, "start")), xy(child(node, "end"))]
    elif kind == "rect":
        (x1, y1), (x2, y2) = xy(child(node, "start")), xy(child(node, "end"))
        local = [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]
    elif kind == "circle":
        cx, cy = xy(child(node, "center"))
        ex, ey = xy(child(node, "end"))
        local = circle_points(cx, cy, math.hypot(ex - cx, ey - cy), 24)
    elif kind == "arc":
        local = arc_points(xy(child(node, "start")), xy(child(node, "mid")), xy(child(node, "end")))
    elif kind == "poly":
        local = points(node)
    elif kind == "curve":
        local = points(node)
    else:
        return None
    if not local:
        return None
    return Shape(kind, layer, pose.apply_all(local), width, filled, closed,
                 _net(node), _uuid(node), node)


def arc_points(start, mid, end, segments: int = 12) -> list:
    """An arc through three points as a polyline (a straight line if they are collinear)."""
    (x1, y1), (x2, y2), (x3, y3) = start, mid, end
    d = 2 * (x1 * (y2 - y3) + x2 * (y3 - y1) + x3 * (y1 - y2))
    if abs(d) < 1e-12:
        return [start, end]
    ux = ((x1 ** 2 + y1 ** 2) * (y2 - y3) + (x2 ** 2 + y2 ** 2) * (y3 - y1) + (x3 ** 2 + y3 ** 2) * (y1 - y2)) / d
    uy = ((x1 ** 2 + y1 ** 2) * (x3 - x2) + (x2 ** 2 + y2 ** 2) * (x1 - x3) + (x3 ** 2 + y3 ** 2) * (x2 - x1)) / d
    r = math.hypot(x1 - ux, y1 - uy)
    a1, a2, a3 = (math.atan2(y - uy, x - ux) for x, y in (start, mid, end))
    sweep = (a3 - a1) % (2 * math.pi)
    if (a2 - a1) % (2 * math.pi) > sweep:  # mid not on the counter-clockwise path: go the other way
        sweep -= 2 * math.pi
    return [(ux + r * math.cos(a1 + sweep * i / segments), uy + r * math.sin(a1 + sweep * i / segments))
            for i in range(segments + 1)]


def _track(node) -> Track:
    mid = child(node, "mid")
    return Track(_uuid(node), _net(node), str(value(node, "layer", "")),
                 num(value(node, "width")), xy(child(node, "start")), xy(child(node, "end")),
                 xy(mid) if mid is not None else None, _locked(node), node)


def _via(node, copper) -> Via:
    layers = expand_layers((child(node, "layers") or [None])[1:], copper)
    if len(layers) == 2 and sexpr.child(node, "blind") is None and sexpr.child(node, "micro") is None:
        # a through via lists only its end layers
        ends = [copper.index(name) for name in layers if name in copper]
        if len(ends) == 2:
            layers = copper[min(ends):max(ends) + 1]
    return Via(_uuid(node), _net(node), xy(child(node, "at")),
               num(value(node, "size")), num(value(node, "drill")), layers, _locked(node), node)


def _zone(node, copper) -> Zone:
    layer = value(node, "layer")
    names = [layer] if layer is not None else (child(node, "layers") or [None])[1:]
    polygon = child(node, "polygon")
    return Zone(_uuid(node), _net(node),
                expand_layers(names, copper), points(polygon) if polygon is not None else [],
                child(node, "keepout") is not None, str(value(node, "name", "") or ""), node)
