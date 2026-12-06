"""Find a board that is open in some running KiCad, so Topo can save and reload it.

Each running KiCad (the project manager, or a pcbnew started on its own) serves the API on
its own socket in the same folder: api.sock for the first, api-<pid>.sock for the others.
The topo board is a project of its own, so it is usually open in a different KiCad from
the one running the plugin.
"""
from __future__ import annotations

import os
from pathlib import Path

TIMEOUT_MS = 2000


def socket_folder() -> Path:
    here = os.environ.get("KICAD_API_SOCKET", "")
    if here.startswith("ipc://"):
        return Path(here[len("ipc://"):]).parent
    return Path("/tmp/kicad")


def _same_file(a: Path, b: Path) -> bool:
    try:
        return a.resolve() == b.resolve()
    except OSError:
        return False


def find_open_board(path: Path):
    """The kipy Board for path if some running KiCad has it open, else None."""
    from kipy import KiCad
    from kipy.board import Board
    from kipy.proto.common.types import DocumentType

    path = Path(path)
    for socket in sorted(socket_folder().glob("api*.sock")):
        try:
            # another KiCad's token differs from ours: an empty one is accepted by any
            kicad = KiCad(socket_path=f"ipc://{socket}", kicad_token="", timeout_ms=TIMEOUT_MS)
            documents = kicad.get_open_documents(DocumentType.DOCTYPE_PCB)
        except Exception:       # a stale socket, or a KiCad that is busy or closing
            continue
        for document in documents:
            if _same_file(Path(document.project.path) / document.board_filename, path):
                return Board(kicad._client, document)
    return None
