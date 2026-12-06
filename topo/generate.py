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
from .netclasses import effective as effective_class
from .sexpr import Sym

FORMAT_VERSION = 20260206          # KiCad 10
DETAIL_LAYER = ("User.1", 39, "Topo.Detail")
OBSTACLE_LAYER = ("User.2", 41, "Topo.Obstacles")
DETAIL, OBSTACLES = DETAIL_LAYER[0], OBSTACLE_LAYER[0]
LINE = 0.05                       # outline width for detail and obstacle graphics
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


_DROPPED_PAD_FIELDS = ("at", "net", "uuid", "pinfunction", "pintype", "tstamp")


def topo_pad(pad, topo: str, local: Pose, ids: Ids, group: str, turn: float = 0.0) -> list:
    """The source pad, unchanged in shape and layers, moved into the topo footprint's frame.
    Its number is the topo net's name: with duplicate pad numbers as jumpers, KiCad treats
    all of a topo net's pads in one footprint as connected, so routing to any one will do."""
    x, y = local.apply(pad.center)
    angle = (pad.angle - local.inverse().angle + turn) % 360
    at = _n("at", _r(x), _r(y), *([_r(angle)] if angle % 360 else []))
    kept = [item for item in pad.node[4:] if sexpr.tag(item) not in _DROPPED_PAD_FIELDS]
    return _n("pad", topo, *pad.node[2:4], at, *kept, _n("net", topo), _n("uuid", ids(group, "pad", topo)))


def topo_footprint(model: Model, group: Group, ids: Ids, ref: Pose | None = None,
                   at: Pose | None = None) -> list:
    """ref: the group's frame in the source (its contents are drawn relative to it);
    at: where the footprint sits in the topo board. Both default to reference_pose(group)."""
    pose = ref or reference_pose(group)
    at = at or pose
    local = pose.inverse()             # board -> footprint frame
    turn = at.angle                    # pad and text angles in the file are absolute
    name = group.name
    owned_items = owned(model, group)
    count = len(group.footprints)
    node = _n("footprint", name, _n("layer", "F.Cu"), _n("uuid", ids(name, "footprint")),
              _n("at", _r(at.x), _r(at.y), *([_r(at.angle)] if at.angle % 360 else [])))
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
    # All pads of a topo net share its name as their number; as jumpers they count as connected.
    node.append(_n("duplicate_pad_numbers_are_jumpers", Sym("yes")))

    for side, courtyard in (("F.Cu", "F.CrtYd"), ("B.Cu", "B.CrtYd")):
        pts = [p for fp in group.footprints if fp.layer == side for p in fp.extent_points()]
        if pts:
            node.append(_poly("fp", local.apply_all(convex_hull(pts)), courtyard, ids, (name, "crtyd", side)))

    # Detail: the members' other pads, silkscreen and fab drawings, and the owned routing.
    for fp in group.footprints:
        for pad in fp.pads:
            if pad.net not in model.net_of:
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

    for topo, pads in sorted(model.topo_pads(group).items()):
        for pad in pads:
            node.append(topo_pad(pad, topo, local, ids, name, turn))
    node.append(_n("embedded_fonts", Sym("no")))
    return node


def _track_points(track) -> list:
    if track.mid is None:
        return [track.start, track.end]
    return arc_points(track.start, track.mid, track.end)


# --- board-level content ---------------------------------------------------------------

def _outline_nodes(board: Board, ids: Ids, footprints_only: bool = False) -> tuple:
    """(board-level outline copies, outlines drawn inside footprints as board graphics).
    The second kind only mirrors the footprints; Apply never sends it back."""
    copies, derived = [], []
    for shape in outline(board):
        if shape.node is not None and sexpr.tag(shape.node).startswith("gr_"):
            if not footprints_only:
                copy = [item for item in shape.node if sexpr.tag(item) not in ("uuid", "net")]
                copy.append(_n("uuid", ids("outline")))
                copies.append(copy)
        else:  # drawn inside a footprint: points are already in board coordinates
            derived.extend(_polyline("gr", shape.points, "Edge.Cuts", ids, ("outline", "footprint"),
                                     max(shape.width, LINE), shape.closed))
    return copies, derived


def node_uuid(node) -> str:
    return str(sexpr.value(node, "uuid", ""))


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


HEADER_TAGS = ("version", "generator", "generator_version", "general", "paper", "layers", "setup",
               "embedded_fonts", "net")


def board_text(model: Model, ids: Ids, placements: dict | None = None, outline_nodes: list | None = None,
               keep: list = (), setup=None, info: dict | None = None) -> str:
    """placements: group name -> (ref, at) (default: each group's own reference pose).
    outline_nodes: the board-level outline to write instead of copying the source's.
    keep: other nodes carried over (an update keeps the topo routing this way).
    info, when given, receives "mirrored": the UUIDs of the outline graphics mirrored
    from footprints."""
    board = model.board
    placements = placements or {}
    setup = setup if setup is not None else sexpr.child(board.node, "setup")
    root = _n("kicad_pcb", _n("version", FORMAT_VERSION), _n("generator", "topo"),
              _n("generator_version", "0.1"),
              _n("general", _n("thickness", sexpr.num(sexpr.value(sexpr.child(board.node, "general") or [], "thickness"), 1.6)),
                 _n("legacy_teardrops", Sym("no"))),
              _n("paper", "A4"), _layers(board))
    if setup is not None:
        root.append(setup)
    owned_by = {name: owned(model, group) for name, group in sorted(model.groups.items())}
    root.extend(node for node in keep if sexpr.tag(node) == "title_block")
    for name in sorted(model.groups):
        root.append(topo_footprint(model, model.groups[name], ids, *placements.get(name, (None, None))))
    copies, derived = _outline_nodes(board, ids, footprints_only=outline_nodes is not None)
    root.extend(copies if outline_nodes is None else outline_nodes)
    root.extend(derived)
    if info is not None:
        info["mirrored"] = [node_uuid(node) for node in derived]
    root.extend(node for node in keep if sexpr.tag(node) != "title_block")
    root.extend(_obstacle_nodes(model, owned_by, ids))
    root.append(_n("embedded_fonts", Sym("no")))
    return sexpr.dumps(root) + "\n"


# --- project and state -----------------------------------------------------------------

def bus_width(lines: int, width: float, clearance: float) -> float:
    """The corridor a bus of `lines` tracks needs."""
    return round(lines * width + max(0, lines - 1) * clearance, 4)


def corridor(members) -> tuple:
    """(track width, clearance, via diameter, via drill) for a topo net whose member nets
    route with the NetClass settings `members`: each member's own track side by side with the
    widest clearance between them, and the largest via."""
    members = list(members)
    clearance = max(m.clearance for m in members)
    width = round(sum(m.track_width for m in members) + (len(members) - 1) * clearance, 4)
    return width, clearance, max(m.via_diameter for m in members), max(m.via_drill for m in members)


# --- net colors -------------------------------------------------------------------------

# Distinct colors that read on KiCad's dark and light backgrounds (after Sasha Trubetskoy's
# "20 simple, distinct colors"), most distinct first.
PALETTE = [(230, 25, 75), (60, 180, 75), (255, 225, 25), (0, 130, 200), (245, 130, 48),
           (145, 30, 180), (70, 240, 240), (240, 50, 230), (210, 245, 60), (250, 190, 212),
           (0, 128, 128), (220, 190, 255), (170, 110, 40), (255, 250, 200), (128, 0, 0),
           (170, 255, 195), (128, 128, 0), (255, 215, 180), (0, 0, 128), (128, 128, 128)]
NO_COLOR = "rgba(0, 0, 0, 0.000)"     # KiCad's "use the layer color"
NET_COLORS_ALL = 2                    # .kicad_prl board.net_color_mode: 0 off, 1 ratsnest, 2 all


def color_text(rgb) -> str:
    return "rgba({}, {}, {}, 1.000)".format(*rgb)


def parse_color(text) -> tuple | None:
    """(r, g, b, alpha) from KiCad's "rgba(r, g, b, a)" or "rgb(r, g, b)"; None if unset."""
    if not isinstance(text, str) or "(" not in text:
        return None
    try:
        values = [float(v) for v in text[text.index("(") + 1:text.rindex(")")].split(",")]
    except ValueError:
        return None
    if len(values) == 3:
        values.append(1.0)
    if len(values) != 4 or values[3] == 0:
        return None
    return (round(values[0]), round(values[1]), round(values[2]), round(values[3], 3))


def _spare_color(index: int) -> tuple:
    """Past the palette: hues a golden angle apart."""
    import colorsys
    r, g, b = colorsys.hsv_to_rgb((index * 0.618034) % 1.0, 0.75, 0.95)
    return round(r * 255), round(g * 255), round(b * 255)


def class_colors(project_json: dict | None) -> dict:
    """class name -> its board color text, for the classes that have one."""
    classes = ((project_json or {}).get("net_settings") or {}).get("classes") or []
    return {c["name"]: c["pcb_color"] for c in classes if parse_color(c.get("pcb_color"))}


def net_colors(names, previous: dict | None = None) -> dict:
    """A color for each topo net: the one it had (also when the user picked it), else the
    first palette color no other topo net has."""
    previous = previous or {}
    colors = {name: previous[name] for name in names if name in previous}
    used = {parse_color(text)[:3] for text in colors.values()}
    spare = (rgb for rgb in PALETTE + [_spare_color(i) for i in range(len(names))] if rgb not in used)
    for name in sorted(names):
        if name not in colors:
            colors[name] = color_text(next(spare))
    return colors


def settings_key(project_json: dict | None) -> tuple:
    """What a topo update may change in the project, normalized: KiCad rewrites the file in
    its own way, so the text can't be compared."""
    settings = (project_json or {}).get("net_settings") or {}
    classes = tuple(sorted(
        (c.get("name"), *(round(c[k], 6) if isinstance(c.get(k), (int, float)) else None
                          for k in ("track_width", "clearance", "via_diameter", "via_drill")),
         parse_color(c.get("pcb_color")))
        for c in settings.get("classes") or []))
    patterns = tuple(sorted((p.get("netclass"), p.get("pattern")) for p in settings.get("netclass_patterns") or []))
    return classes, patterns


def local_settings(stem: str, previous: dict | None = None) -> dict:
    """The .kicad_prl with net colors shown on the copper (Appearance > Nets > Net colors: All)."""
    settings = json.loads(json.dumps(previous)) if previous else {"meta": {"filename": f"{stem}.kicad_prl", "version": 5}}
    settings.setdefault("board", {})["net_color_mode"] = NET_COLORS_ALL
    return settings


def project(model: Model, source_project: dict, filename: str, previous_colors: dict | None = None) -> dict:
    """The topo .kicad_pro: one net class per topo net, as wide as its bus, each in its own
    color. previous_colors: class name -> color, kept from the topo project being updated."""
    found = project_classes(source_project)
    default = found.get("Default")
    entries = [{"name": "Default", "clearance": default.clearance if default else 0.2,
                "track_width": default.track_width if default else 0.2,
                "via_diameter": default.via_diameter if default else 0.6,
                "via_drill": default.via_drill if default else 0.3, "priority": 2147483647}]
    patterns = []
    colors = net_colors(list(model.nets), previous_colors)
    for priority, (name, net) in enumerate(sorted(model.nets.items())):
        members = [effective_class(source_project, model.classes_of.get(member, ())) for member in sorted(net.nets)]
        width, clearance, via_diameter, via_drill = corridor(members)
        entries.append({"name": name, "clearance": clearance, "track_width": width,
                        "via_diameter": via_diameter, "via_drill": via_drill, "priority": priority,
                        "pcb_color": colors[name]})
        patterns.append({"netclass": name, "pattern": name})
    result = {"meta": {"filename": filename, "version": 3},
              "net_settings": {"classes": entries, "meta": {"version": 4},
                               "netclass_assignments": None, "netclass_patterns": patterns}}
    if "board" in source_project:
        result["board"] = source_project["board"]
    return result


def state(model: Model, source_name: str, mirrored=(), refs: dict | None = None,
          topo_outline: list | None = None) -> dict:
    """refs: group name -> its reference pose (default: reference_pose(group)).
    topo_outline: the topo board's own outline shapes, when not a copy of the source's."""
    from . import outline as outlinemod
    refs = refs or {}
    source_edges = outlinemod.board_edges(model.board)
    groups = {}
    for name, group in sorted(model.groups.items()):
        pose = refs.get(name) or reference_pose(group)
        groups[name] = {"reference_pose": [pose.x, pose.y, pose.angle],
                        "members": {fp.uuid: {"reference": fp.reference,
                                              "pose": [fp.pose.x, fp.pose.y, fp.pose.angle],
                                              "layer": fp.layer}
                                    for fp in group.footprints}}
    return {"version": STATE_VERSION, "source": source_name, "groups": groups,
            "outline": outlinemod.record(source_edges, source_edges if topo_outline is None else topo_outline,
                                         mirrored)}


def generate(model: Model, source_project: dict, source_name: str) -> dict:
    """{relative path: text} for the topo folder."""
    stem = f"{source_name}-topo"
    ids = Ids(source_name)
    info: dict = {}
    text = board_text(model, ids, info=info)
    return {f"{stem}.kicad_pcb": text,
            f"{stem}.kicad_pro": json.dumps(project(model, source_project, f"{stem}.kicad_pro"), indent=2) + "\n",
            f"{stem}.kicad_prl": json.dumps(local_settings(stem), indent=2) + "\n",
            "topo-state.json": json.dumps(state(model, source_name, info["mirrored"]), indent=2) + "\n"}
