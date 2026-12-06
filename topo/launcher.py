"""What the KiCad actions run: kicad_plugin/launch.py calls launch(root, command).

Commands: export (write or update the topo board), import (move the source groups to match
the saved topo board, copy its outline and draw its routing as guides), assign_group (selected footprints -> a topo
group, through their Topo field), assign_nets (nets of the selected pads, tracks, vias and
zones -> a topo net group, in Topo/topo-nets.json). Full reports are appended to
Topo/topo.log.

Each command returns (ok, details) or (ok, details, summary, notable). A success with a
summary shows just that, as a message that fades by itself; when notable, a click on it
opens the details. Failures show the details in a window.
"""
from __future__ import annotations

import datetime
import traceback
from pathlib import Path

TITLE = "Topo"


def live_netclasses(board) -> dict:
    """net name -> its net class names, as KiCad resolves them (patterns included)."""
    found = board.get_netclass_for_nets(board.get_nets())
    return {net: list(cls.constituents or [cls.name]) for net, cls in found.items()}


def source_path(board) -> Path:
    return Path(board.get_project().path) / board.name


def _log(source: Path, command: str, text: str) -> None:
    from .build import topo_folder
    folder = topo_folder(source)
    folder.mkdir(exist_ok=True)
    with (folder / "topo.log").open("a", encoding="utf-8") as log:
        log.write(f"--- {datetime.datetime.now():%Y-%m-%d %H:%M:%S} {command}\n{text}\n")


# --- export -----------------------------------------------------------------------------

def export_topo(board) -> tuple:
    """Write the topo board, or, when it exists and the user agrees, update it, then show it.

    When the topo board is open in KiCad it is saved first, so its unsaved edits are kept.
    If only the board changes, its editor reloads it. If the topo project changes too (net
    classes, colors), KiCad would keep its old copy in memory and write it back later, so
    Topo closes that editor (a standalone PCB editor only) and opens the board again. When
    the topo board isn't open, it is opened in a new PCB editor."""
    from . import dialog
    from .build import build_topo, is_open, topo_board_path
    from .live import close_editor, find_open_editor, open_in_new_editor, standalone_pid

    source = source_path(board)
    target = topo_board_path(source)
    text, netclass_map = board.get_as_string(), live_netclasses(board)
    update = target.exists()
    found = find_open_editor(target) if update else None
    live, socket = found if found else (None, None)

    def run(write: bool):
        return build_topo(source, text, netclass_map, update=update, open_ok=live is not None, write=write)

    cannot_restart = ("The update changes the topo board's net classes, which KiCad only reads when it opens a "
                      "board, and Topo can only close a topo board that is open in a PCB editor of its own. "
                      "Save and close the topo board, then export again.")
    restart = False
    if live is not None:
        preview = run(write=False)
        if not preview.ok:
            return False, preview.report()
        restart = preview.project_changed
        if restart and standalone_pid(socket) is None:
            return False, cannot_restart
        editor = ("It is open in KiCad, and its net classes change too: Topo saves it, closes that editor and "
                  "opens the board again." if restart else
                  "It is open in KiCad: Topo saves it first and reloads it when done.")
    elif update and is_open(target):
        editor = "It looks open in KiCad, but Topo cannot reach that editor: save and close it first."
    else:
        editor = ""
    if update and not dialog.ask_yes_no(TITLE, (
            f"The topo board already exists ({target.parent.name}/{target.name}).\n\n"
            "Update it from this board?\n"
            "- Kept: the topo footprints' placement, all topo routing, net colors, and anything else added there.\n"
            "- Rebuilt: what is inside each group, the obstacles, the footprint cut-outs and the topo net classes.\n"
            "- The current files are backed up in Topo/backups first."
            + (f"\n\n{editor}" if editor else ""))):
        return True, ""

    notes = []
    if live is not None:
        live.save()
        if not restart and run(write=False).project_changed:   # its unsaved edits changed the picture
            restart = True
            if standalone_pid(socket) is None:
                return False, cannot_restart
        if restart:
            close_editor(standalone_pid(socket), socket, target)
    result = run(write=True)
    if not result.ok:
        if restart:
            open_in_new_editor(target, _pcbnew(board))       # give back the board that was closed
        return False, result.report()
    pcb = next(path for path in result.written if path.suffix == ".kicad_pcb")
    summary = (f"Topo board {'updated' if result.updated else 'written'}: {pcb.parent.name}/{pcb.name} "
               f"({len(result.model.groups)} groups, {len(result.model.nets)} nets)")
    notable = any(issue.level != "error" for issue in result.issues)
    if live is not None and not restart:
        try:
            live.revert()
            notes.append(f"Reloaded {pcb.name} in its editor.")
        except Exception as error:
            notes.append(f"Could not reload {pcb.name} in its editor ({error}): close it without saving "
                         "and open it again.")
            summary += "; reopen it to see the update"
            notable = True
    else:
        try:
            open_in_new_editor(pcb, _pcbnew(board))
            notes.append(f"{'Closed and reopened' if restart else 'Opened'} {pcb.name} in a PCB editor.")
        except Exception as error:
            notes.append(f"Could not open {pcb.name} in a PCB editor ({error}): open it from File > Open.")
            notable = True
    warnings = sum(issue.level != "error" for issue in result.issues)
    if warnings:
        summary += f", {warnings} warning{'s' if warnings != 1 else ''}"
    return True, "\n".join([result.report(), *notes]), summary, notable


RATSNEST_TOGGLE = "pcbnew.Control.showRatsnest"


def restore_ratsnest(board) -> None:
    """Hide the ratsnest of moved items again when it is turned off (a KiCad 10 quirk).

    KiCad keeps a local "show ratsnest" flag on every pad, track and zone; with the global
    ratsnest off, a line is drawn when either end has it. Items changed through the API come
    back with it on, so the moved nets show their ratsnest. Toggling the global ratsnest sets
    every item's flag to the global state, so toggling it twice restores the state the user
    had, whichever it was, without Topo having to know it."""
    from kipy import KiCad
    kicad = KiCad.from_client(board._kicad)
    try:
        kicad.run_action(RATSNEST_TOGGLE)
    except Exception:
        return                       # nothing toggled: nothing to restore
    kicad.run_action(RATSNEST_TOGGLE)


def _pcbnew(board) -> str:
    from kipy import KiCad
    return KiCad.from_client(board._kicad).get_kicad_binary_path("pcbnew")


# --- import --------------------------------------------------------------------------

NM = 1_000_000


def _vec(point):
    from kipy.geometry import Vector2
    return Vector2.from_xy(round(point[0] * NM), round(point[1] * NM))


def _moved(vector, pose):
    return _vec(pose.apply((vector.x / NM, vector.y / NM)))


def transform_item(item, pose) -> None:
    """Move a live item rigidly: rotate by pose.angle about the origin, then translate."""
    from kipy.board_types import ArcTrack, BoardRectangle, BoardShape, FootprintInstance, Track, Via, Zone
    from kipy.geometry import Angle, PolygonWithHoles, Vector2

    angle, origin, shift = Angle.from_degrees(pose.angle), Vector2.from_xy(0, 0), _vec((pose.x, pose.y))
    if isinstance(item, FootprintInstance):
        item.position = _moved(item.position, pose)       # children follow
        if pose.angle % 360:
            item.orientation = item.orientation + angle  # children turn about the new position
    elif isinstance(item, ArcTrack):
        item.start, item.mid, item.end = (_moved(v, pose) for v in (item.start, item.mid, item.end))
    elif isinstance(item, Track):
        item.start, item.end = _moved(item.start, pose), _moved(item.end, pose)
    elif isinstance(item, Via):
        item.position = _moved(item.position, pose)
    elif isinstance(item, Zone):
        polygons = [PolygonWithHoles(proto_ref=p) for p in item.proto.outline.polygons]
        polygons += [shape for shapes in item.filled_polygons.values() for shape in shapes]
        for polygon in polygons:
            if pose.angle % 360:
                polygon.rotate(angle, origin)
            polygon.move(shift)
    elif isinstance(item, BoardShape):
        if isinstance(item, BoardRectangle) and pose.angle % 90:
            raise ValueError("a rectangle can only turn by multiples of 90°")
        if pose.angle % 360:
            item.rotate(angle, origin)
        item.move(shift)
    else:
        raise TypeError(f"can't move a {type(item).__name__}")


def guide_item(guide):
    from kipy.board_types import BoardArc, BoardCircle, BoardSegment
    from kipy.util.board_layer import layer_from_canonical_name

    if guide.kind == "segment":
        item = BoardSegment()
        item.start, item.end = (_vec(p) for p in guide.points)
    elif guide.kind == "arc":
        item = BoardArc()
        item.start, item.mid, item.end = (_vec(p) for p in guide.points)
    else:
        (cx, cy), (radius, _) = guide.points
        item = BoardCircle()
        item.center, item.radius_point = _vec((cx, cy)), _vec((cx + radius, cy))
        item.attributes.fill.filled = True
    item.layer = layer_from_canonical_name(guide.layer)
    item.attributes.stroke.width = round(guide.width * NM)
    return item


def edge_item(node):
    """A board-level graphic from its file node (gr_line, gr_arc, gr_circle, gr_rect,
    gr_poly, gr_curve), for copying the topo board's outline into the source."""
    from kipy.board_types import BoardArc, BoardBezier, BoardCircle, BoardPolygon, BoardRectangle, BoardSegment
    from kipy.geometry import PolygonWithHoles, PolyLineNode
    from kipy.util.board_layer import layer_from_canonical_name

    from . import sexpr

    kind = sexpr.tag(node)[3:]
    at = lambda name: _vec(sexpr.xy(sexpr.child(node, name)))
    if kind == "line":
        item = BoardSegment()
        item.start, item.end = at("start"), at("end")
    elif kind == "arc":
        item = BoardArc()
        item.start, item.mid, item.end = at("start"), at("mid"), at("end")
    elif kind == "circle":
        item = BoardCircle()
        item.center, item.radius_point = at("center"), at("end")
    elif kind == "rect":
        item = BoardRectangle()
        item.top_left, item.bottom_right = at("start"), at("end")
    elif kind == "poly":
        item = BoardPolygon()
        polygon = PolygonWithHoles()
        for point in sexpr.points(node):
            polygon.outline.append(PolyLineNode.from_point(_vec(point)))
        polygon.outline.closed = True
        item.polygons.append(polygon)
    elif kind == "curve":
        item = BoardBezier()
        item.start, item.control1, item.control2, item.end = (_vec(p) for p in sexpr.points(node))
    else:
        raise ValueError(f"can't copy a gr_{kind}")
    stroke = sexpr.child(node, "stroke")
    width = sexpr.num(sexpr.value(stroke, "width")) if stroke is not None else sexpr.num(sexpr.value(node, "width"))
    item.layer = layer_from_canonical_name(str(sexpr.value(node, "layer", "Edge.Cuts")))
    item.attributes.stroke.width = round((width or 0.05) * NM)
    return item


def _enable_layers(board, names) -> list:
    """Turn on the user layers the guides need (KiCad can't undo this; it adds layers only)."""
    from kipy.util.board_layer import is_copper_layer, layer_from_canonical_name

    enabled = board.get_enabled_layers()
    missing = [layer_from_canonical_name(n) for n in sorted(set(names)) if layer_from_canonical_name(n) not in enabled]
    if missing:
        board.set_enabled_layers(board.get_copper_layer_count(),
                                 [layer for layer in enabled if not is_copper_layer(layer)] + missing)
    return missing


def import_topo(board) -> tuple:
    import json

    from . import apply as applymod
    from . import board as boardmod
    from . import dialog
    from .build import load_model, state_path, topo_board_path
    from .live import find_open_board

    source = source_path(board)
    topo_path, state_file = topo_board_path(source), state_path(source)
    if not topo_path.exists() or not state_file.exists():
        return False, f"No topo board for {source.name} yet: run Topo: Export to topo board first."
    model = load_model(source, board.get_as_string(), live_netclasses(board))
    if not model.ok:
        return False, "\n".join(str(issue) for issue in model.issues)
    topo_editor = find_open_board(topo_path)
    if topo_editor is not None:
        topo_editor.save()      # import what its editor shows, unsaved edits included
    topo = boardmod.parse(topo_path.read_text(encoding="utf-8"))
    state = applymod.load_state(state_file)

    plan = applymod.plan(model, topo, state)
    skipped = plan.skipped()
    question = []
    if skipped:
        question.append("These groups were moved in this board since the last sync (or an Apply was undone):\n  "
                        + ", ".join(p.name for p in skipped))
    if plan.outline_kept():
        question.append("The board outline was changed both here and in the topo board since the last sync.")
    if question and dialog.ask_yes_no(TITLE, "\n\n".join(question) + "\n\nMake this board match the topo board anyway?"):
        plan = applymod.plan(model, topo, state, force=True)
    if not plan.ok:
        return False, "\n".join(applymod.report(plan))

    wanted = {item.uuid: group.delta for group in plan.moving() for item in group.owned.items()}
    live = [*board.get_footprints(), *board.get_tracks(), *board.get_vias(), *board.get_zones(), *board.get_shapes()]
    by_id = {item.id.value: item for item in live}
    old_guides = [by_id[uuid] for uuid in state.get("guides", []) if uuid in by_id]
    old_outline = [by_id[s.uuid] for s in plan.outline.source_shapes if s.uuid in by_id] if plan.replace_outline else []
    new_outline = []
    if plan.replace_outline:
        for shape in plan.outline.topo_shapes:
            try:
                new_outline.append(edge_item(shape.node))
            except (ValueError, TypeError) as error:  # before anything changed
                raise RuntimeError(f"The topo board's outline can't be copied ({shape.uuid}): {error}") from error
    enabled = _enable_layers(board, plan.guide_layers.values())

    moved, problems = [], []
    for uuid, pose in wanted.items():
        item = by_id.get(uuid)
        if item is None:
            problems.append(f"{uuid} is not on the live board")
            continue
        try:
            transform_item(item, pose)
            moved.append(item)
        except (ValueError, TypeError) as error:
            problems.append(f"{uuid}: {error}; left in place")

    commit = board.begin_commit()
    try:
        if moved:
            board.update_items(moved)
        if old_guides or old_outline:
            board.remove_items(old_guides + old_outline)
        if new_outline:
            board.create_items(new_outline)
        created = board.create_items([guide_item(g) for g in plan.guides]) if plan.guides else []
    except Exception:
        board.drop_commit(commit)
        raise
    board.push_commit(commit, "Topo: import topo board")
    if moved:
        restore_ratsnest(board)

    state_file.write_text(json.dumps(applymod.next_state(state, plan, model, [c.id.value for c in created]),
                                     indent=2) + "\n", encoding="utf-8")
    lines = applymod.report(plan)
    lines += problems
    lines.append(f"{len(created)} guides drawn: " + ", ".join(f"{copper} on {user}"
                                                            for copper, user in plan.guide_layers.items()))
    if enabled:
        lines.append("Enabled the guide layers in Board Setup (rename them there if you like, e.g. TopoGuide.F.Cu).")
    if any(group.owned.zones for group in plan.moving()):
        lines.append("Moved zones keep their old fill until you refill (B).")
    if topo_editor is not None:
        lines.append(f"{topo_path.name} is open in KiCad: saved it first, so this used what its editor shows.")
    lines.append("One Ctrl+Z undoes all of it.")
    count = len(plan.moving())
    summary = (f"Topo imported: {count} group{'s' if count != 1 else ''} moved, {len(created)} guides drawn"
               if count else f"Topo imported: no group moved, {len(created)} guides drawn")
    cut = sum(len(group.owned.cut) for group in plan.moving())
    if plan.replace_outline:
        summary += ", outline updated"
    extra = [f"{len(plan.skipped())} kept" if plan.skipped() else "",
             "outline kept" if plan.outline_kept() else "", f"{cut} crossing items disconnected" if cut else "",
             f"{len(problems)} problems" if problems else ""]
    extra = [text for text in extra if text]
    if extra:
        summary += " (" + ", ".join(extra) + ")"
    notable = bool(extra or plan.issues or plan.replace_outline or plan.shared or enabled
                   or any(g.status == applymod.SKIPPED for g in plan.groups.values()))
    return True, "\n".join(lines), summary, notable


# --- assign group ----------------------------------------------------------------------

def set_topo_field(footprint, value: str) -> None:
    """Set, change or (value '') remove the footprint's Topo field."""
    from kipy.board_types import Field
    from kipy.proto.board.board_types_pb2 import BoardLayer

    from .model import FIELD

    items = list(footprint.definition.items)
    existing = [item for item in items if isinstance(item, Field) and item.name == FIELD]
    if not value:
        footprint.definition.items = [item for item in items if item not in existing]
        return
    if existing:
        existing[0].text.value = value
        return
    field = Field()
    field.name = FIELD
    field.layer = BoardLayer.BL_F_Fab
    field.text.value = value
    field.text.position = footprint.position
    field.visible = False
    footprint.definition.items = items + [field]


def assign_group(board) -> tuple:
    from kipy.board_types import FootprintInstance

    from . import board as boardmod
    from . import dialog
    from .assignments import field_value, group_name
    from .model import field_group, is_topo

    selected = [item for item in board.get_selection() if isinstance(item, FootprintInstance)]
    if not selected:
        return False, "Select the footprints to put in a topo group first."
    parsed = boardmod.parse(board.get_as_string())
    by_id = {fp.uuid: fp for fp in parsed.footprints}
    existing = {field_group(fp) for fp in parsed.footprints} | {c for fp in parsed.footprints
                                                                for c in fp.classes if is_topo(c)}
    existing.discard("")
    picked = [by_id.get(fp.id.value) for fp in selected]
    current = {field_group(fp) for fp in picked if fp is not None}
    answer = dialog.ask_group(TITLE, f"Topo group for {len(selected)} selected footprint"
                                     f"{'s' if len(selected) != 1 else ''}:",
                              [field_value(name) for name in existing],
                              field_value(current.pop()) if len(current) == 1 else "")
    if answer is None:
        return True, ""
    try:
        group = group_name(answer)
    except ValueError as error:
        return False, str(error)

    commit = board.begin_commit()
    try:
        for footprint in selected:
            set_topo_field(footprint, field_value(group))
        board.update_items(selected)
    except Exception:
        board.drop_commit(commit)
        raise
    board.push_commit(commit, f"Topo: {'assign to ' + group if group else 'remove from topo groups'}")

    lines = [f"{len(selected)} footprints {'assigned to ' + group if group else 'removed from their topo group'}."]
    conflicts = [fp.reference for fp in picked if fp is not None
                 and any(is_topo(c) and c != group for c in fp.classes)]
    if conflicts:
        lines.append("These also have a different Topo_ component class (from the schematic), which "
                     f"conflicts with the field: {', '.join(conflicts)}")
    return True, "\n".join(lines), lines[0] + (" (conflicts)" if conflicts else ""), bool(conflicts)


# --- assign nets -----------------------------------------------------------------------

def selected_nets(items) -> set:
    nets = set()
    for item in items:
        net = getattr(item, "net", None)
        name = getattr(net, "name", "") if net is not None else ""
        if name:
            nets.add(name)
    return nets


def assign_nets(board) -> tuple:
    from kipy.board_types import ArcTrack, Pad, Track, Via, Zone

    from . import dialog
    from .assignments import NetStore, field_value, group_name
    from .model import is_topo

    items = [item for item in board.get_selection() if isinstance(item, (Pad, Track, ArcTrack, Via, Zone))]
    nets = selected_nets(items)
    if not nets:
        return False, "Select pads, tracks, vias or zones on the nets to group first."
    source = source_path(board)
    store = NetStore.for_board(source)
    classes = live_netclasses(board)
    kicad_groups = {c for names in classes.values() for c in names if is_topo(c)}
    current = {group for group, members in store.groups.items() if nets & set(members)}
    answer = dialog.ask_group(TITLE, f"Topo net group for {len(nets)} net{'s' if len(nets) != 1 else ''} "
                                     f"({', '.join(sorted(nets)[:4])}{', ...' if len(nets) > 4 else ''}):",
                              [field_value(name) for name in set(store.groups) | kicad_groups],
                              field_value(current.pop()) if len(current) == 1 else "")
    if answer is None:
        return True, ""
    try:
        group = group_name(answer)
    except ValueError as error:
        return False, str(error)
    store.assign(nets, group)
    store.save()
    lines = [f"{len(nets)} nets {'assigned to ' + group if group else 'removed from their topo net group'}."]
    conflicts = sorted(net for net in nets if any(is_topo(c) and c != group for c in classes.get(net, ())))
    if conflicts:
        lines.append("These are also in a different Topo_ net class in KiCad, which conflicts: "
                     + ", ".join(conflicts))
    return True, "\n".join(lines), lines[0] + (" (conflicts)" if conflicts else ""), bool(conflicts)


COMMANDS = {"export": export_topo, "import": import_topo, "assign_group": assign_group, "assign_nets": assign_nets}


def launch(root: Path, command: str = "export") -> int:
    from kipy import KiCad

    from . import dialog

    source = None
    dialog.remember_placement()     # the editor in front now is the one the action came from
    try:
        board = KiCad().get_board()
        source = source_path(board)
        ok, report, summary, notable = (*COMMANDS[command](board), "", False)[:4]
    except Exception as error:  # show it rather than fail silently inside KiCad
        ok, report, summary, notable = False, f"{type(error).__name__}: {error}\n\n{traceback.format_exc()}", "", False
    if source is not None and report:
        _log(source, command, report)
    if ok and summary:
        dialog.notify(TITLE, summary, report if notable else "")
    elif report:
        dialog.show(TITLE, report, error=not ok)
    return 0 if ok else 1
