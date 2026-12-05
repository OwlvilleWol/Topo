"""Apply topo: work out how each group in the source board must move to match its topo
footprint, and which guide graphics the topo routing becomes. Nothing here talks to KiCad;
launcher.apply() carries the plan out in one commit.

Per group, with ref = the reference pose recorded at the last sync (topo-state.json):
- moved in the topo board:  the topo footprint's pose differs from ref
- moved in the source:      the members moved together since the last sync (best fit of
                            their poses against the snapshot; a group where some members
                            stayed put was only rearranged, not moved)
Only moved in the topo board -> move by delta(ref, topo). Only moved in the source, or
moved on both sides to different places -> skipped and reported, unless forced, in which
case the source group is moved to match the topo footprint anyway.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path

from . import board as boardmod
from . import outline as outlinemod
from .geometry import Pose, delta, rotate
from .model import ERROR, WARNING, Issue, Model, Owned, owned

GROUP_PROPERTY = "Topo_Group"
FIRST_GUIDE_LAYER = 3            # User.1 and User.2 hold detail and obstacles in the topo board
LAST_USER_LAYER = 45
GUIDE_PREFIX = "TopoGuide"
POSITION_TOLERANCE = 1e-4        # mm
ANGLE_TOLERANCE = 1e-3           # degrees

MOVE, UNCHANGED, SOURCE_MOVED, CONFLICT, SKIPPED = "move", "unchanged", "moved in source", "conflict", "skipped"


@dataclass
class GroupPlan:
    name: str
    status: str
    delta: Pose = Pose()
    owned: Owned = field(default_factory=Owned)
    topo_pose: Pose | None = None
    message: str = ""

    @property
    def moves(self) -> bool:
        return self.status == MOVE and not _same(self.delta, Pose())


@dataclass
class Guide:
    """A graphic on a source guide layer: a segment, an arc (start, mid, end) or a filled
    circle (center, radius as a single value in points[1][0])."""
    layer: str                   # e.g. "User.3"
    kind: str                    # segment, arc, circle
    points: list
    width: float


@dataclass
class Plan:
    groups: dict                 # name -> GroupPlan
    guides: list                 # Guide
    guide_layers: dict           # copper layer -> user layer
    issues: list
    shared: list = field(default_factory=list)   # items owned by several moving groups: left alone
    outline: outlinemod.Change = field(default_factory=lambda: outlinemod.Change(outlinemod.UNCHANGED))
    replace_outline: bool = False                # send the topo board's outline to the source

    @property
    def ok(self) -> bool:
        return not any(issue.level == ERROR for issue in self.issues)

    def moving(self) -> list:
        return [plan for plan in self.groups.values() if plan.moves]

    def skipped(self) -> list:
        return [plan for plan in self.groups.values() if plan.status in (SOURCE_MOVED, CONFLICT)]

    def outline_kept(self) -> bool:
        """The outline was changed on both sides and is kept (unless forced)."""
        return self.outline.status == outlinemod.CONFLICT and not self.replace_outline


def _same(a: Pose, b: Pose) -> bool:
    turn = (a.angle - b.angle) % 360
    return (math.hypot(a.x - b.x, a.y - b.y) < POSITION_TOLERANCE
            and min(turn, 360 - turn) < ANGLE_TOLERANCE)


def _pose(values) -> Pose:
    return Pose(float(values[0]), float(values[1]), float(values[2]))


# --- reading the topo board and the state ---------------------------------------------------

def topo_footprints(topo: boardmod.Board) -> dict:
    """group name -> the topo footprint for it."""
    return {fp.fields[GROUP_PROPERTY]: fp for fp in topo.footprints if fp.fields.get(GROUP_PROPERTY)}


def load_state(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


# --- how the group moved in the source ------------------------------------------------------

def source_motion(group, snapshot: dict) -> tuple:
    """(Pose, note): how the group's members moved since the snapshot as a whole. Identity
    when any member stayed where it was (the group was rearranged, its frame did not move)."""
    pairs = [(_pose(snapshot[fp.uuid]["pose"]), fp.pose) for fp in group.footprints if fp.uuid in snapshot]
    if not pairs:
        return Pose(), "no member is left from the last sync"
    motions = [delta(old, new) for old, new in pairs]
    if any(_same(m, Pose()) for m in motions):
        return Pose(), ""
    if all(_same(m, motions[0]) for m in motions):
        return motions[0], ""
    return best_fit([old for old, _ in pairs], [new for _, new in pairs]), \
        "its members moved by different amounts; the move was estimated"


def best_fit(old: list, new: list) -> Pose:
    """The rigid motion taking the old positions closest to the new ones (2D Kabsch)."""
    if len(old) == 1:
        return delta(old[0], new[0])
    ox = sum(p.x for p in old) / len(old)
    oy = sum(p.y for p in old) / len(old)
    nx = sum(p.x for p in new) / len(new)
    ny = sum(p.y for p in new) / len(new)
    dot = cross = 0.0
    for a, b in zip(old, new):
        ax, ay, bx, by = a.x - ox, a.y - oy, b.x - nx, b.y - ny
        dot += ax * bx + ay * by
        cross += ax * by - ay * bx
    angle = -math.degrees(math.atan2(cross, dot))     # KiCad's angles turn the other way (Y down)
    rx, ry = rotate(ox, oy, angle)
    return Pose(nx - rx, ny - ry, angle % 360)


# --- the plan ---------------------------------------------------------------------------------

def plan(model: Model, topo: boardmod.Board, state: dict, force: bool = False) -> Plan:
    issues: list = []
    footprints = topo_footprints(topo)
    recorded = state.get("groups", {})
    groups: dict = {}

    for name, group in sorted(model.groups.items()):
        fp = footprints.get(name)
        saved = recorded.get(name)
        if fp is None or saved is None:
            where = "topo board" if fp is None else "topo-state.json"
            groups[name] = GroupPlan(name, SKIPPED, message=f"not in the {where}; refresh or rebuild the topo board")
            continue
        if fp.layer != "F.Cu":
            groups[name] = GroupPlan(name, SKIPPED, message="its topo footprint is flipped; flips are not supported yet")
            continue
        ref = _pose(saved["reference_pose"])
        topo_pose = fp.pose
        motion, note = source_motion(group, saved.get("members", {}))
        in_topo = not _same(ref, topo_pose)
        in_source = not _same(motion, Pose())
        current_ref = ref.then(motion)
        result = GroupPlan(name, UNCHANGED, topo_pose=topo_pose, message=note)
        if in_source and not _same(current_ref, topo_pose):
            result.status = SOURCE_MOVED if not in_topo else CONFLICT
            if force:
                result.status = MOVE
                result.delta = delta(current_ref, topo_pose)
        elif in_topo and not in_source:
            result.status = MOVE
            result.delta = delta(ref, topo_pose)
        if result.status == MOVE:
            result.owned = owned(model, group)
        joined = [fp.reference for fp in group.footprints if fp.uuid not in saved.get("members", {})]
        if joined:
            result.message = "; ".join(filter(None, [result.message, f"joined since the last sync: {', '.join(joined)}"]))
        groups[name] = result

    for name in sorted(set(footprints) - set(model.groups)):
        issues.append(Issue(WARNING, f"{name} is in the topo board but no longer in the source"))

    shared = _drop_shared(groups)
    layers = guide_layers(model.board, state.get("guide_layers", {}), state.get("guides", []))
    if layers is None:
        issues.append(Issue(ERROR, f"not enough free user layers for the guides (User.{FIRST_GUIDE_LAYER} "
                                   f"to User.{LAST_USER_LAYER}, one per copper layer)"))
        layers = {}
    change = outlinemod.compare(model.board, topo, state.get("outline"))
    replace = change.status == outlinemod.TOPO or (change.status == outlinemod.CONFLICT and force)
    return Plan(groups, guides(topo, layers), layers, issues, shared, change, replace)


def _drop_shared(groups: dict) -> list:
    """An item inside two moving groups would move twice: leave it where it is."""
    count: dict = {}
    for plan_ in groups.values():
        if plan_.moves:
            for item in plan_.owned.items():
                count[id(item)] = count.get(id(item), 0) + 1
    shared = {key for key, n in count.items() if n > 1}
    if not shared:
        return []
    found = []
    for plan_ in groups.values():
        if plan_.moves:
            o = plan_.owned
            for name in ("tracks", "vias", "zones", "shapes"):
                kept = []
                for item in getattr(o, name):
                    if id(item) in shared:
                        if all(item is not f for f in found):
                            found.append(item)
                    else:
                        kept.append(item)
                setattr(o, name, kept)
    return found


# --- guides ----------------------------------------------------------------------------------

def guide_layers(source: boardmod.Board, previous: dict, previous_guides: list) -> dict | None:
    """copper layer -> user layer for its guides. Kept from the last Apply where possible;
    otherwise the first user layers from User.3 on that hold nothing but Topo's own guides
    and are not renamed to something else."""
    ours = set(previous_guides)
    names = {layer.name: layer.user_name for layer in source.layers}
    busy = {shape.layer for shape in source.shapes if shape.uuid not in ours}
    taken = set(previous.values())
    result: dict = {}
    candidates = (f"User.{n}" for n in range(FIRST_GUIDE_LAYER, LAST_USER_LAYER + 1))
    for copper in source.copper_layers:
        if copper in previous:
            result[copper] = previous[copper]
            continue
        for layer in candidates:
            renamed = names.get(layer, "") not in ("", layer) and not names[layer].startswith(GUIDE_PREFIX)
            if layer not in taken and layer not in busy and not renamed:
                result[copper] = layer
                taken.add(layer)
                break
        else:
            return None
    return result


def guides(topo: boardmod.Board, layers: dict) -> list:
    """Every track, arc and via of the topo board as graphics on the guide layers."""
    result = []
    for track in topo.tracks:
        layer = layers.get(track.layer)
        if layer:
            kind = "arc" if track.mid else "segment"
            result.append(Guide(layer, kind, list(track.points), track.width))
    for via in topo.vias:
        for copper in via.layers:
            if copper in layers:
                result.append(Guide(layers[copper], "circle", [via.at, (via.size / 2, 0.0)], 0.0))
    return result


# --- after the commit -------------------------------------------------------------------------

def next_state(state: dict, plan_: Plan, model: Model, guide_ids: list) -> dict:
    """The state after the moves: each moved group's reference pose becomes its topo pose and
    its member snapshot the members' new poses."""
    result = json.loads(json.dumps(state))
    groups = result.setdefault("groups", {})
    for name, group_plan in plan_.groups.items():
        if group_plan.status != MOVE:
            continue
        group = model.groups[name]
        d = group_plan.delta
        groups[name] = {
            "reference_pose": [group_plan.topo_pose.x, group_plan.topo_pose.y, group_plan.topo_pose.angle],
            "members": {fp.uuid: {"reference": fp.reference,
                                  "pose": [*d.apply((fp.pose.x, fp.pose.y)), (fp.pose.angle + d.angle) % 360],
                                  "layer": fp.layer}
                        for fp in group.footprints}}
    change = plan_.outline
    if plan_.replace_outline:
        result["outline"] = outlinemod.record(change.topo_shapes, change.topo_shapes, change.mirrored)
    elif "outline" not in result:
        result["outline"] = outlinemod.record(change.source_shapes, change.topo_shapes, change.mirrored)
    result["guide_layers"] = plan_.guide_layers
    result["guides"] = guide_ids
    return result


def report(plan_: Plan, cut_counts: bool = True) -> list:
    lines = [str(issue) for issue in plan_.issues]
    for name, group_plan in sorted(plan_.groups.items()):
        if group_plan.moves:
            d = group_plan.delta
            o = group_plan.owned
            text = (f"{name}: moved by ({d.x:+.3f}, {d.y:+.3f}) mm"
                    + (f", turned {((d.angle + 180) % 360) - 180:+.1f}°" if not _same(Pose(0, 0, d.angle), Pose()) else "")
                    + f" ({len(o.footprints)} footprints, {len(o.tracks)} tracks, {len(o.vias)} vias, "
                      f"{len(o.zones)} zones, {len(o.shapes)} shapes)")
            if cut_counts and o.cut:
                text += f"; {len(o.cut)} items cross its boundary and stay, now disconnected"
        elif group_plan.status == SOURCE_MOVED:
            text = f"{name}: kept, it was moved in the source since the last sync (or an Apply was undone)"
        elif group_plan.status == CONFLICT:
            text = f"{name}: kept, it was moved both here and in the topo board since the last sync"
        elif group_plan.status == SKIPPED:
            text = f"{name}: skipped, {group_plan.message}"
        else:
            text = f"{name}: unchanged"
        if group_plan.message and group_plan.status != SKIPPED:
            text += f" ({group_plan.message})"
        lines.append(text)
    change = plan_.outline
    if plan_.replace_outline:
        lines.append(f"Board outline: replaced by the topo board's ({len(change.source_shapes)} graphics "
                     f"removed, {len(change.topo_shapes)} drawn)")
    elif change.status == outlinemod.SOURCE:
        lines.append("Board outline: changed here since the last sync; kept")
    elif change.status == outlinemod.CONFLICT:
        lines.append("Board outline: changed both here and in the topo board since the last sync; kept")
    if plan_.shared:
        lines.append(f"{len(plan_.shared)} items are inside more than one moving group and were left in place")
    return lines
