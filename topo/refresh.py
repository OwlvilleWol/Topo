"""Update an existing topo board from the source board (Build, when the topo board exists).

What is rebuilt from the source: each topo footprint's contents (pads, detail, obstacles
inside the group, courtyard), the obstacles around the groups, the layers, the footprint
cut-outs on Edge.Cuts, and the topo net classes.
What the topo board keeps: each topo footprint's placement, every track, via and zone,
any other graphics, text and footprints added there, its board setup, and its outline
when it was edited there.

A group moved as a whole in the source (see apply.source_motion) takes its topo footprint
along, unless that footprint was also moved in the topo board: then the topo placement
wins and the move is reported. New groups appear at their own place; groups that are gone
are dropped.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field

from . import board as boardmod
from . import generate, sexpr
from . import outline as outlinemod
from .apply import GROUP_PROPERTY, _pose, _same, source_motion, topo_footprints
from .geometry import Pose
from .model import WARNING, Issue, Model


@dataclass
class Refresh:
    files: dict                                   # file name -> text
    notes: list = field(default_factory=list)     # Issue
    project_changed: bool = False                 # net classes, colors or patterns differ


def _generated(node) -> bool:
    """Nodes the topo board gets afresh from the source each time."""
    kind = sexpr.tag(node)
    if kind in generate.HEADER_TAGS:
        return True
    if kind == "footprint":
        return any(sexpr.tag(item) == "property" and len(item) > 1 and item[1] == GROUP_PROPERTY
                   for item in node[1:])
    if kind and kind.startswith("gr_"):
        return str(sexpr.value(node, "layer", "")) in (generate.OBSTACLES, outlinemod.EDGE)
    return False


def refresh(model: Model, source_project: dict, source_name: str, old_text: str,
            old_project: dict, state: dict, old_local: dict | None = None) -> Refresh:
    """old_local: the topo board's .kicad_prl, if any. The first update that brings net
    colors also turns on showing them there."""
    old = boardmod.parse(old_text)
    footprints = topo_footprints(old)
    recorded = state.get("groups", {})
    notes: list = []
    placements, refs = {}, {}

    for name, group in sorted(model.groups.items()):
        fp, saved = footprints.get(name), recorded.get(name)
        if fp is None or saved is None:
            notes.append(Issue(WARNING, f"{name}: new group, placed where it is in the source"))
            continue
        ref = _pose(saved["reference_pose"])
        motion, note = source_motion(group, saved.get("members", {}))
        new_ref = ref.then(motion)
        moved_in_topo = not _same(ref, fp.pose)
        moved_in_source = not _same(motion, Pose())
        at = fp.pose if moved_in_topo else new_ref
        if moved_in_topo and moved_in_source:
            notes.append(Issue(WARNING, f"{name}: moved both here and in the topo board; the topo placement is kept"))
        elif moved_in_source:
            notes.append(Issue(WARNING, f"{name}: moved in the source; its topo footprint follows"
                                        + (f" ({note})" if note else "")))
        if fp.layer != "F.Cu":
            notes.append(Issue(WARNING, f"{name}: its topo footprint was flipped; flips are not supported yet, "
                                        "so it is back on the front"))
        placements[name] = (new_ref, at)
        refs[name] = new_ref
    for name in sorted(set(footprints) - set(model.groups)):
        notes.append(Issue(WARNING, f"{name}: no longer a group in the source; removed from the topo board"))

    change = outlinemod.compare(model.board, old, state.get("outline"))
    keep_topo_outline = change.status in (outlinemod.TOPO, outlinemod.CONFLICT)
    if change.status == outlinemod.CONFLICT:
        notes.append(Issue(WARNING, "the board outline was changed on both sides; the topo board's is kept"))
    elif change.status == outlinemod.SOURCE:
        notes.append(Issue(WARNING, "the board outline changed in the source; the topo board follows"))

    keep = [node for node in old.node[1:] if isinstance(node, list) and not _generated(node)]
    info: dict = {}
    ids = generate.Ids(source_name)
    text = generate.board_text(model, ids, placements,
                               [shape.node for shape in change.topo_shapes] if keep_topo_outline else None,
                               keep, sexpr.child(old.node, "setup"), info)

    stem = f"{source_name}-topo"
    project = dict(old_project)
    previous_colors = generate.class_colors(old_project)
    fresh = generate.project(model, source_project, f"{stem}.kicad_pro", previous_colors)
    project["net_settings"] = fresh["net_settings"]        # bus widths follow the source
    project.setdefault("meta", fresh["meta"])
    new_state = generate.state(model, source_name, info["mirrored"], refs,
                               change.topo_shapes if keep_topo_outline else None)
    for key in ("guide_layers", "guides"):
        if key in state:
            new_state[key] = state[key]
    files = {f"{stem}.kicad_pcb": text,
             f"{stem}.kicad_pro": json.dumps(project, indent=2) + "\n",
             "topo-state.json": json.dumps(new_state, indent=2) + "\n"}
    if not previous_colors and model.nets:
        files[f"{stem}.kicad_prl"] = json.dumps(generate.local_settings(stem, old_local), indent=2) + "\n"
    return Refresh(files, notes, generate.settings_key(project) != generate.settings_key(old_project))
