"""Command line, working on saved files (no running KiCad needed).

    python -m topo export path/to/board.kicad_pcb [--update | --force]
    python -m topo check path/to/board.kicad_pcb
"""
from __future__ import annotations

import argparse
from pathlib import Path

from . import board as boardmod
from . import model, netclasses
from .assignments import NetStore
from .build import build_topo


def check(source: Path) -> int:
    board = boardmod.parse(source.read_text(encoding="utf-8"))
    project = netclasses.load_project(source.with_suffix(".kicad_pro"))
    topo = model.build(board, netclasses.resolve(project, board.nets()),
                       assigned_nets=NetStore.for_board(source).net_map())
    for issue in topo.issues:
        print(issue)
    for name, group in sorted(topo.groups.items()):
        owned = model.owned(topo, group)
        nets = ", ".join(sorted(topo.topo_pads(group))) or "-"
        print(f"{name}: {len(group.footprints)} parts, {len(owned.tracks)} tracks, {len(owned.vias)} vias, "
              f"{len(owned.cut)} crossing; topo nets: {nets}")
    for name, net in sorted(topo.nets.items()):
        print(f"{name}: {len(net.nets)} nets")
    return 0 if topo.ok else 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="topo", description="Layout topology planning for KiCad")
    commands = parser.add_subparsers(dest="command", required=True)
    export = commands.add_parser("export", aliases=["build"], help="write the topo board next to the source board")
    export.add_argument("source", type=Path)
    mode = export.add_mutually_exclusive_group()
    mode.add_argument("--update", action="store_true", help="update an existing topo board, keeping its placement and routing")
    mode.add_argument("--force", action="store_true", help="overwrite an existing topo board")
    inspect = commands.add_parser("check", help="list the topo groups and nets, and any problems")
    inspect.add_argument("source", type=Path)
    args = parser.parse_args(argv)
    if args.command == "check":
        return check(args.source)
    result = build_topo(args.source, force=args.force, update=args.update)
    print(result.report())
    return 0 if result.ok else 1
