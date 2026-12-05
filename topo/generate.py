"""Write the topo board: a separate KiCad project with one footprint per topo group and
one net per topo net class (docs/DESIGN.md, "The topo board").

    files = generate(model, source_project, source_name)   # {filename: text}

The topo board shares the source board's coordinates. Each topo footprint starts at its
group's centre with no rotation; that pose is its reference pose (P_ref), kept on the
footprint and in the state file.
"""
from __future__ import annotations

import json
import math
import uuid as uuidlib
from . import sexpr
from .board import Board, Shape, arc_points
from .geometry import Pose, bbox, convex_hull
from .model import Group, Model, outline, owned, unowned
from .netclasses import classes as project_classes
from .sexpr import Sym

FORMAT_VERSION = 20260206          # KiCad 10
DETAIL_LAYER = ("User.1", 39, "Topo.Detail")
OBSTACLE_LAYER = ("User.2", 41, "Topo.Obstacles")
DETAIL, OBSTACLES = DETAIL_LAYER[0], OBSTACLE_LAYER[0]
LINE = 0.05                       # outline width for detail and obstacle graphics
ANCHOR = 0.1                      # size of a hull pad's anchor
STATE_VERSION = 1
_NAMESPACE = uuidlib.UUID("6f1d7c2e-4b1a-4e0f-9d65-2f1f0c7a9e10")

TECHNICAL_LAYERS = [
    (9, "F.Adhes", "user", "F.Adhesive"), (11, "B.Adhes", "user", "B.Adhesive"),
    (13, "F.Paste", "user", ""), (15, "B.Paste", "user", ""),
    (5, "F.SilkS", "user", "F.Silkscreen"), (7, "B.SilkS", "user", "B.Silkscreen"),
    (1, "F.Mask", "user", ""), (3, "B.Mask", "user", ""),
    (17, "Dwgs.User", "user", "User.Drawings"), (19, "Cmts.User", "user", "User.Comments"),
    (21, "Eco1.User", "user", "User.Eco1"), (23, "Eco2.User", "user", "User.Eco2"),
    (25, "Edge.Cuts", "user", ""), (27, "Margin", "user", ""),
    (31, "F.CrtYd", "user", "F.Courtyard"), (29, "B.CrtYd", "user", "B.Courtyard"),
    (35, "F.Fab", "user", ""), (33, "B.Fab", "user", ""),
]


class Ids:
    """Deterministic UUIDs, so the same source gives the same topo board."""

    def __init__(self, seed: str):
        self.seed = seed
        self.used: dict = {}

    def __call__(self, *key) -> str:
        name = "/".join(str(k) for k in key)
        count = self.used.get(name, 0)
        self.used[name] = count + 1
        return str(uuidlib.uuid5(_NAMESPACE, f"{self.seed}/{name}/{count}"))


# --- node builders ---------------------------------------------------------------------

def _n(*items) -> list:
    """A node: the first item is the keyword."""
    return [Sym(items[0]), *items[1:]]


def _xy(point) -> list:
    return _n("xy", round(point[0], 6), round(point[1], 6))


def _stroke(width: float) -> list:
    return _n("stroke", _n("width", width), _n("type", Sym("solid")))


def _poly(prefix: str, pts, layer: str, ids: Ids, key, width=LINE, filled=False) -> list:
    return _n(f"{prefix}_poly", _n("pts", *(_xy(p) for p in pts)), _stroke(width),
              _n("fill", Sym("yes" if filled else "no")), _n("layer", layer), _n("uuid", ids(*key)))


def _line(prefix: str, a, b, layer: str, ids: Ids, key, width=LINE) -> list:
    return _n(f"{prefix}_line", _n("start", *map(_r, a)), _n("end", *map(_r, b)), _stroke(width),
              _n("layer", layer), _n("uuid", ids(*key)))


def _circle(prefix: str, center, radius: float, layer: str, ids: Ids, key, width=LINE) -> list:
    return _n(f"{prefix}_circle", _n("center", *map(_r, center)),
              _n("end", _r(center[0] + radius), _r(center[1])), _stroke(width),
              _n("fill", Sym("no")), _n("layer", layer), _n("uuid", ids(*key)))


def _r(value: float) -> float:
    return round(value, 6)


def _effects(size: float = 1.0) -> list:
    return _n("effects", _n("font", _n("size", size, size), _n("thickness", round(size * 0.15, 4))))


def _property(name: str, text: str, at, layer: str, ids: Ids, key, hidden=True, size=1.0) -> list:
    node = _n("property", name, text, _n("at", *map(_r, at), 0), _n("layer", layer))
    if hidden:
        node.append(_n("hide", Sym("yes")))
    node += [_n("uuid", ids(*key)), _effects(size)]
    return node


def _polyline(prefix, pts, layer, ids, key, width=LINE, closed=False) -> list:
    """Graphics for an open or closed point list (a polygon outline, or line segments)."""
    pts = list(pts)
    if closed and len(pts) >= 3:
        return [_poly(prefix, pts, layer, ids, key, width)]
    return [_line(prefix, a, b, layer, ids, key, width) for a, b in zip(pts, pts[1:])
            if math.hypot(b[0] - a[0], b[1] - a[1]) > 1e-9]


def _shape_graphics(prefix, shape: Shape, pose: Pose, layer, ids, key) -> list:
    pts = pose.apply_all(shape.points)
    return _polyline(prefix, pts, layer, ids, key, max(shape.width, LINE), shape.closed)


# --- topo footprints -------------------------------------------------------------------

def reference_pose(group: Group) -> Pose:
    x, y = group.center
    return Pose(round(x, 4), round(y, 4), 0.0)


def _sides(pad) -> list:
    """The outer copper layers a hull pad goes on for this source pad."""
    copper = pad.copper_layers
    if pad.through:
        return ["F.Cu", "B.Cu"]
    return [side for side in ("F.Cu", "B.Cu") if side in copper]


def hull_pads(model: Model, group: Group) -> dict:
    """(topo net, side) -> hull polygon (board coordinates) of the group's pads on it."""
    hulls: dict = {}
    for topo, pads in sorted(model.topo_pads(group).items()):
        for side in ("F.Cu", "B.Cu"):
            pts = [p for pad in pads if side in _sides(pad) for p in pad.outline]
            if pts:
                hulls[(topo, side)] = convex_hull(pts)
    return hulls


def _hull_pad(topo: str, side: str, hull, local: Pose, ids: Ids, group: str) -> list:
    pts = local.apply_all(hull)
    cx = sum(p[0] for p in pts) / len(pts)
    cy = sum(p[1] for p in pts) / len(pts)
    relative = [(x - cx, y - cy) for x, y in pts]
    if len(relative) < 3:  # a degenerate hull: a single small pad
        relative = [(-ANCHOR, -ANCHOR), (ANCHOR, -ANCHOR), (ANCHOR, ANCHOR), (-ANCHOR, ANCHOR)]
    return _n("pad", topo, Sym("smd"), Sym("custom"),
              _n("at", _r(cx), _r(cy)), _n("size", ANCHOR, ANCHOR), _n("layers", side),
              _n("net", topo), _n("uuid", ids(group, "pad", topo, side)),
              _n("options", _n("clearance", Sym("outline")), _n("anchor", Sym("circle"))),
              _n("primitives", _n("gr_poly", _n("pts", *(_xy(p) for p in relative)),
                                  _n("width", 0), _n("fill", Sym("yes")))))


def topo_footprint(model: Model, group: Group, ids: Ids) -> list:
    pose = reference_pose(group)
    local = pose.inverse()             # board -> footprint frame
    name = group.name
    owned_items = owned(model, group)
    topo_nets = set(model.nets)
    count = len(group.footprints)
    node = _n("footprint", name, _n("layer", "F.Cu"), _n("uuid", ids(name, "footprint")),
              _n("at", pose.x, pose.y, 0))
    x1, y1, x2, y2 = bbox(local.apply_all(group.hull))
    node.append(_property("Reference", name, (0, y1 - 1.0), "F.SilkS", ids, (name, "ref"), hidden=False))
    node.append(_property("Value", f"{count} part{'s' if count != 1 else ''}", (0, y2 + 1.0), "F.Fab",
                          ids, (name, "value")))
    node.append(_property("Topo_Group", name, (0, 0), "F.Fab", ids, (name, "group")))
    node.append(_property("Topo_Reference_Pose", f"{pose.x} {pose.y} {pose.angle}", (0, 0), "F.Fab",
                          ids, (name, "pose")))
    node.append(_property("Topo_Members", " ".join(fp.reference for fp in group.footprints), (0, 0),
                          "F.Fab", ids, (name, "members")))
    node.append(_n("attr", Sym("smd"), Sym("board_only"), Sym("exclude_from_pos_files"),
                   Sym("exclude_from_bom")))
    # A topo net's front and back hull pads share a number; as jumpers they count as connected.
    node.append(_n("duplicate_pad_numbers_are_jumpers", Sym("yes")))

    for side, courtyard in (("F.Cu", "F.CrtYd"), ("B.Cu", "B.CrtYd")):
        pts = [p for fp in group.footprints if fp.layer == side for p in fp.extent_points()]
        if pts:
            node.append(_poly("fp", local.apply_all(convex_hull(pts)), courtyard, ids, (name, "crtyd", side)))

    # Detail: the members' pads, silkscreen and fab drawings, and the owned routing.
    for fp in group.footprints:
        for pad in fp.pads:
            node.append(_poly("fp", local.apply_all(pad.outline), DETAIL, ids, (name, "detail")))
        for shape in fp.shapes:
            if shape.layer.split(".")[-1] in ("SilkS", "Fab"):
                node.extend(_shape_graphics("fp", shape, local, DETAIL, ids, (name, "detail")))
    for track in owned_items.tracks:
        node.extend(_polyline("fp", local.apply_all(_track_points(track)), DETAIL, ids,
                              (name, "detail"), track.width))
    for shape in owned_items.shapes:
        node.extend(_shape_graphics("fp", shape, local, DETAIL, ids, (name, "detail")))
    for zone in owned_items.zones:
        node.extend(_polyline("fp", local.apply_all(zone.outline), DETAIL, ids, (name, "detail"), closed=True))

    # Obstacles: vias and holes on nets that aren't topo nets.
    for via in owned_items.vias:
        if via.net not in model.net_of:
            node.append(_circle("fp", local.apply(via.at), via.size / 2, OBSTACLES, ids, (name, "obstacle")))
    for fp in group.footprints:
        for pad in fp.pads:
            if pad.through and pad.net not in model.net_of:
                radius = max(pad.size) / 2 if pad.kind == "thru_hole" else pad.drill / 2
                node.append(_circle("fp", local.apply(pad.center), radius, OBSTACLES, ids, (name, "obstacle")))

    for (topo, side), hull in hull_pads(model, group).items():
        node.append(_hull_pad(topo, side, hull, local, ids, name))
    node.append(_n("embedded_fonts", Sym("no")))
    return node


def _track_points(track) -> list:
    if track.mid is None:
        return [track.start, track.end]
    return arc_points(track.start, track.mid, track.end)


# --- board-level content ---------------------------------------------------------------

def _outline_nodes(board: Board, ids: Ids) -> list:
    nodes = []
    for shape in outline(board):
        if shape.node is not None and sexpr.tag(shape.node).startswith("gr_"):
            copy = [item for item in shape.node if sexpr.tag(item) not in ("uuid", "net")]
            copy.append(_n("uuid", ids("outline")))
            nodes.append(copy)
        else:  # drawn inside a footprint: points are already in board coordinates
            nodes.extend(_polyline("gr", shape.points, "Edge.Cuts", ids, ("outline",),
                                   max(shape.width, LINE), shape.closed))
    return nodes


def _obstacle_nodes(model: Model, owned_by: dict, ids: Ids) -> list:
    rest = unowned(model, owned_by)
    nodes = []
    for fp in rest["footprints"]:
        pts = [p for s in fp.courtyard for p in s.points]
        if pts:
            nodes.append(_poly("gr", convex_hull(pts), OBSTACLES, ids, ("obstacle",)))
        for pad in fp.pads:
            nodes.append(_poly("gr", pad.outline, OBSTACLES, ids, ("obstacle",)))
            if pad.drill:
                nodes.append(_circle("gr", pad.center, pad.drill / 2, OBSTACLES, ids, ("obstacle",)))
    for track in rest["tracks"]:
        nodes.extend(_polyline("gr", _track_points(track), OBSTACLES, ids, ("obstacle",), track.width))
    for via in rest["vias"]:
        nodes.append(_circle("gr", via.at, via.size / 2, OBSTACLES, ids, ("obstacle",)))
    for zone in rest["zones"]:
        nodes.extend(_polyline("gr", zone.outline, OBSTACLES, ids, ("obstacle",), closed=True))
    for shape in rest["shapes"]:
        nodes.extend(_shape_graphics("gr", shape, Pose(), OBSTACLES, ids, ("obstacle",)))
    return nodes


def _layers(board: Board) -> list:
    entries = [_n(layer.id, layer.name, Sym(layer.kind or "signal"), *([layer.user_name] if layer.user_name else []))
               for layer in board.layers if layer.copper]
    for number, name, kind, user in TECHNICAL_LAYERS:
        entries.append(_n(number, name, Sym(kind), *([user] if user else [])))
    for name, number, user in (DETAIL_LAYER, OBSTACLE_LAYER):
        entries.append(_n(number, name, Sym("user"), user))
    return _n("layers", *entries)


def board_text(model: Model, ids: Ids) -> str:
    board = model.board
    setup = sexpr.child(board.node, "setup")
    root = _n("kicad_pcb", _n("version", FORMAT_VERSION), _n("generator", "topo"),
              _n("generator_version", "0.1"),
              _n("general", _n("thickness", sexpr.num(sexpr.value(sexpr.child(board.node, "general") or [], "thickness"), 1.6)),
                 _n("legacy_teardrops", Sym("no"))),
              _n("paper", "A4"), _layers(board))
    if setup is not None:
        root.append(setup)
    owned_by = {name: owned(model, group) for name, group in sorted(model.groups.items())}
    for name in sorted(model.groups):
        root.append(topo_footprint(model, model.groups[name], ids))
    root.extend(_outline_nodes(board, ids))
    root.extend(_obstacle_nodes(model, owned_by, ids))
    root.append(_n("embedded_fonts", Sym("no")))
    return sexpr.dumps(root) + "\n"


# --- project and state -----------------------------------------------------------------

def bus_width(lines: int, width: float, clearance: float) -> float:
    """The corridor a bus of `lines` tracks needs."""
    return round(lines * width + max(0, lines - 1) * clearance, 4)


def project(model: Model, source_project: dict, filename: str) -> dict:
    """The topo .kicad_pro: one net class per topo net, as wide as its bus."""
    found = project_classes(source_project)
    default = found.get("Default")
    entries = [{"name": "Default", "clearance": default.clearance if default else 0.2,
                "track_width": default.track_width if default else 0.2,
                "via_diameter": default.via_diameter if default else 0.6,
                "via_drill": default.via_drill if default else 0.3, "priority": 2147483647}]
    patterns = []
    for priority, (name, net) in enumerate(sorted(model.nets.items())):
        source = found.get(name) or default
        width = source.track_width if source else 0.2
        clearance = source.clearance if source else 0.2
        entries.append({"name": name, "clearance": clearance,
                        "track_width": bus_width(len(net.nets), width, clearance),
                        "via_diameter": source.via_diameter if source else 0.6,
                        "via_drill": source.via_drill if source else 0.3, "priority": priority})
        patterns.append({"netclass": name, "pattern": name})
    result = {"meta": {"filename": filename, "version": 3},
              "net_settings": {"classes": entries, "meta": {"version": 4},
                               "netclass_assignments": None, "netclass_patterns": patterns}}
    if "board" in source_project:
        result["board"] = source_project["board"]
    return result


def state(model: Model, source_name: str) -> dict:
    groups = {}
    for name, group in sorted(model.groups.items()):
        pose = reference_pose(group)
        groups[name] = {"reference_pose": [pose.x, pose.y, pose.angle],
                        "members": {fp.uuid: {"reference": fp.reference,
                                              "pose": [fp.pose.x, fp.pose.y, fp.pose.angle],
                                              "layer": fp.layer}
                                    for fp in group.footprints}}
    return {"version": STATE_VERSION, "source": source_name, "groups": groups}


def generate(model: Model, source_project: dict, source_name: str) -> dict:
    """{relative path: text} for the topo folder."""
    stem = f"{source_name}-topo"
    ids = Ids(source_name)
    return {f"{stem}.kicad_pcb": board_text(model, ids),
            f"{stem}.kicad_pro": json.dumps(project(model, source_project, f"{stem}.kicad_pro"), indent=2) + "\n",
            "topo-state.json": json.dumps(state(model, source_name), indent=2) + "\n"}
