"""Topo groups, topo nets, what each group owns, and the checks run before every operation.

Inputs are a parsed Board and each net's net classes (from the live API, or resolved from
the .kicad_pro by netclasses.py). Nothing here talks to KiCad.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping

from .board import Board
from .geometry import bbox, convex_hull, inside

PREFIX = "Topo_"
FIELD = "Topo"                                 # footprint field holding the bare group name
ERROR, WARNING = "error", "warning"


@dataclass
class Issue:
    level: str
    message: str
    items: list = field(default_factory=list)  # UUIDs, for selecting them in KiCad

    def __str__(self) -> str:
        return f"{self.level}: {self.message}"


@dataclass
class Group:
    name: str                                  # the component class, e.g. "Topo_PSU"
    footprints: list                           # Footprint
    hull: list = field(default_factory=list)   # convex hull of the members' extents

    @property
    def uuids(self) -> set:
        return {fp.uuid for fp in self.footprints}

    @property
    def center(self) -> tuple:
        x1, y1, x2, y2 = bbox(self.hull)
        return (x1 + x2) / 2, (y1 + y2) / 2

    @property
    def side(self) -> str:
        """B.Cu when every member is on the back, else F.Cu."""
        return "B.Cu" if self.footprints and all(fp.layer == "B.Cu" for fp in self.footprints) else "F.Cu"


@dataclass
class TopoNet:
    name: str                                  # the net class, e.g. "Topo_USB"
    nets: set                                  # member net names


@dataclass
class Owned:
    """What moves with a group."""
    footprints: list = field(default_factory=list)
    tracks: list = field(default_factory=list)
    vias: list = field(default_factory=list)
    zones: list = field(default_factory=list)
    shapes: list = field(default_factory=list)  # copper board graphics
    cut: list = field(default_factory=list)     # copper crossing the hull: stays, gets disconnected

    def items(self) -> list:
        return [*self.footprints, *self.tracks, *self.vias, *self.zones, *self.shapes]


@dataclass
class Model:
    board: Board
    groups: dict                               # name -> Group
    nets: dict                                 # topo net name -> TopoNet
    net_of: dict                               # board net name -> topo net name
    group_of: dict                             # footprint uuid -> group name
    issues: list
    classes_of: dict = field(default_factory=dict)   # board net name -> its KiCad net class names

    @property
    def ok(self) -> bool:
        return not any(issue.level == ERROR for issue in self.issues)

    def topo_pads(self, group: Group) -> dict:
        """topo net name -> the group's pads on it."""
        result: dict = {}
        for fp in group.footprints:
            for pad in fp.pads:
                topo = self.net_of.get(pad.net)
                if topo:
                    result.setdefault(topo, []).append(pad)
        return result


def is_topo(name: str, prefix: str = PREFIX) -> bool:
    return name.startswith(prefix) and len(name) > len(prefix)


def field_group(fp, prefix: str = PREFIX) -> str:
    """The group named by the footprint's Topo field ('PSU' -> 'Topo_PSU'), or ''."""
    text = fp.fields.get(FIELD, "").strip()
    if text.startswith(prefix):
        text = text[len(prefix):].strip()
    return prefix + text if text else ""


def build(board: Board, netclasses: Mapping[str, list], prefix: str = PREFIX,
          assigned_nets: Mapping[str, list] | None = None) -> Model:
    """netclasses: board net name -> the names of its net classes (from KiCad).
    assigned_nets: net name -> [topo group], Topo's own assignments (topo-nets.json).
    A footprint's group comes from its Topo field or a Topo_* component class."""
    issues: list = []
    groups: dict = {}
    group_of: dict = {}
    for fp in board.footprints:
        topo = sorted({c for c in fp.classes if is_topo(c, prefix)} | {field_group(fp, prefix)} - {""})
        if len(topo) > 1:
            issues.append(Issue(ERROR, f"{fp.reference or fp.uuid} is in more than one topo group "
                                       f"(Topo field and component classes): {', '.join(topo)}", [fp.uuid]))
            continue
        if topo:
            groups.setdefault(topo[0], Group(topo[0], [])).footprints.append(fp)
            group_of[fp.uuid] = topo[0]
    for group in groups.values():
        group.hull = convex_hull(p for fp in group.footprints for p in fp.extent_points())

    nets: dict = {}
    net_of: dict = {}
    assigned_nets = assigned_nets or {}
    board_nets = board.nets()
    for net in sorted(set(assigned_nets) - board_nets):
        issues.append(Issue(WARNING, f"net {net} (in {', '.join(assigned_nets[net])}) is not on the board; "
                                     "renamed or removed?"))
    for net in sorted(board_nets):
        topo = sorted({c for c in (*netclasses.get(net, ()), *assigned_nets.get(net, ())) if is_topo(c, prefix)})
        if len(topo) > 1:
            issues.append(Issue(ERROR, f"net {net} is in more than one topo net group: {', '.join(topo)}"))
            continue
        if topo:
            nets.setdefault(topo[0], TopoNet(topo[0], set())).nets.add(net)
            net_of[net] = topo[0]

    model = Model(board, groups, nets, net_of, group_of, issues, dict(netclasses))
    _check_connectivity(model)
    return model


def _check_connectivity(model: Model) -> None:
    if not model.groups:
        model.issues.append(Issue(ERROR, "no footprint is in a topo group (Topo field or "
                                         f"{PREFIX}* component class)"))
    if not model.nets:
        model.issues.append(Issue(ERROR, "no net is in a topo net group"))
    reached: dict = {name: set() for name in model.nets}
    for group in model.groups.values():
        for topo in model.topo_pads(group):
            reached[topo].add(group.name)
    for name, groups in sorted(reached.items()):
        if not groups:
            model.issues.append(Issue(WARNING, f"{name} has no pads in any topo group"))
        elif len(groups) == 1:
            model.issues.append(Issue(WARNING, f"{name} only reaches {next(iter(groups))}: nothing to connect"))
    for group in model.groups.values():
        if not model.topo_pads(group):
            model.issues.append(Issue(WARNING, f"{group.name} has no pads on a topo net",
                                      [fp.uuid for fp in group.footprints]))


# --- ownership ---------------------------------------------------------------------------

def internal_nets(model: Model, group: Group) -> set:
    """Nets whose pads all belong to the group."""
    owners: dict = {}
    for fp in model.board.footprints:
        for pad in fp.pads:
            if pad.net:
                owners.setdefault(pad.net, set()).add(model.group_of.get(fp.uuid))
    return {net for net, groups in owners.items() if groups == {group.name}}


def owned(model: Model, group: Group) -> Owned:
    """Footprints, plus copper on internal nets, plus copper entirely inside the hull.
    Copper on other nets that crosses the hull goes to `cut`, and zones on other nets that
    reach outside the hull (planes) are left alone."""
    nets = internal_nets(model, group)
    result = Owned(footprints=list(group.footprints))

    def classify(item, pts, bucket):
        if not pts:
            return
        within = [inside(p, group.hull, 1e-4) for p in pts]
        if item.net in nets or all(within):
            bucket.append(item)
        elif any(within):
            result.cut.append(item)

    for track in model.board.tracks:
        classify(track, track.points, result.tracks)
    for via in model.board.vias:
        classify(via, via.points, result.vias)
    for shape in model.board.shapes:
        if shape.layer.endswith(".Cu"):
            classify(shape, shape.points, result.shapes)
    for zone in model.board.zones:
        if zone.net in nets or (zone.outline and all(inside(p, group.hull, 1e-4) for p in zone.outline)):
            result.zones.append(zone)
    return result


def unowned(model: Model, owned_by: Mapping[str, Owned]) -> dict:
    """Everything the topo board shows as obstacles: footprints in no group, and copper
    no group owns."""
    taken = {id(item) for o in owned_by.values() for item in o.items()}
    return {
        "footprints": [fp for fp in model.board.footprints if fp.uuid not in model.group_of],
        "tracks": [t for t in model.board.tracks if id(t) not in taken],
        "vias": [v for v in model.board.vias if id(v) not in taken],
        "zones": [z for z in model.board.zones if id(z) not in taken and not z.keepout],
        "shapes": [s for s in model.board.shapes if s.layer.endswith(".Cu") and id(s) not in taken],
    }


def outline(board: Board) -> list:
    """Edge.Cuts shapes, whether drawn on the board or inside a footprint."""
    shapes: list = list(board.outline)
    for fp in board.footprints:
        shapes.extend(s for s in fp.shapes if s.layer == "Edge.Cuts")
    return shapes
