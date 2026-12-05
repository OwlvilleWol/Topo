"""What the KiCad action runs (kicad_plugin/launch.py calls launch()).

Placeholder for now: connects to the running KiCad over the IPC API and reports the board.
"""
from pathlib import Path


def launch(root: Path) -> int:
    from kipy import KiCad  # imported here so the package imports without kicad-python

    kicad = KiCad()
    board = kicad.get_board()
    print(f"Topo ({root}): connected to KiCad {kicad.get_version()}, board {board.name}")
    return 0
