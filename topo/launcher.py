"""What the KiCad action runs (kicad_plugin/launch.py calls launch()).

Reads the live board through the IPC API (no save needed) and writes the topo board.
The report also goes to Topo/topo.log, since how an IPC action best shows messages is
still open (docs/DESIGN.md, roadmap step 0).
"""
from __future__ import annotations

import datetime
from pathlib import Path


def live_netclasses(board) -> dict:
    """net name -> its net class names, as KiCad resolves them (patterns included)."""
    found = board.get_netclass_for_nets(board.get_nets())
    return {net: list(cls.constituents or [cls.name]) for net, cls in found.items()}


def launch(root: Path) -> int:
    from kipy import KiCad  # imported here so the package imports without kicad-python

    from .build import build_topo, topo_folder

    board = KiCad().get_board()
    source = Path(board.get_project().path) / board.name
    result = build_topo(source, board.get_as_string(), live_netclasses(board))
    report = result.report()
    print(report)
    folder = topo_folder(source)
    folder.mkdir(exist_ok=True)
    with (folder / "topo.log").open("a", encoding="utf-8") as log:
        log.write(f"--- {datetime.datetime.now():%Y-%m-%d %H:%M:%S} build ({root})\n{report}\n")
    return 0 if result.ok else 1
