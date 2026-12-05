"""What the KiCad actions run: kicad_plugin/launch.py calls launch(root, command).

Commands: build (write the topo board), assign_group (selected footprints -> a topo
group, through their Topo field), assign_nets (nets of the selected pads, tracks, vias and
zones -> a topo net group, in Topo/topo-nets.json). Reports are shown in a dialog and
appended to Topo/topo.log.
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


# --- build -----------------------------------------------------------------------------

def build(board) -> tuple:
    from .build import build_topo
    result = build_topo(source_path(board), board.get_as_string(), live_netclasses(board))
    return result.ok, result.report()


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
    return True, "\n".join(lines)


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
    return True, "\n".join(lines)


COMMANDS = {"build": build, "assign_group": assign_group, "assign_nets": assign_nets}


def launch(root: Path, command: str = "build") -> int:
    from kipy import KiCad

    from . import dialog

    source = None
    try:
        board = KiCad().get_board()
        source = source_path(board)
        ok, report = COMMANDS[command](board)
    except Exception as error:  # show it rather than fail silently inside KiCad
        ok, report = False, f"{type(error).__name__}: {error}\n\n{traceback.format_exc()}"
    if source is not None and report:
        _log(source, command, report)
    if report:
        dialog.show(TITLE, report, error=not ok)
    return 0 if ok else 1
