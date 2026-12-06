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
    found = find_open_editor(path)
    return found[0] if found else None


def find_open_editor(path: Path):
    """(kipy Board, its KiCad's socket path) for path if some running KiCad has it open."""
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
                return Board(kicad._client, document), socket
    return None


def open_in_new_editor(path: Path, pcbnew: str) -> None:
    """Start a separate PCB editor on path. pcbnew: the binary, as KiCad reports it
    (KiCad.get_kicad_binary_path). The editor outlives the plugin."""
    import subprocess
    import sys

    binary = Path(pcbnew)
    app = next((parent for parent in binary.parents if parent.suffix == ".app"), None)
    if sys.platform == "darwin" and app is not None:
        command = ["open", "-n", "-a", str(app), "--args", str(path)]   # a proper app, in front
    else:
        command = [str(binary), str(path)]
    detach = ({"creationflags": subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP}
              if sys.platform == "win32" else {"start_new_session": True})
    subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, close_fds=True, **detach)


def standalone_pid(socket: Path) -> int | None:
    """The process id of the KiCad behind socket when it is a PCB editor started on its own
    (api-<pid>.sock), which Topo may close and start again. None for a KiCad project manager
    (closing that would close everything it has open) or when it can't tell."""
    import subprocess
    import sys

    name = Path(socket).stem
    if sys.platform == "win32" or not name.startswith("api-") or not name[4:].isdigit():
        return None
    pid = int(name[4:])
    try:
        command = subprocess.run(["ps", "-o", "comm=", "-p", str(pid)], capture_output=True,
                                 text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return pid if Path(command).name.lower().startswith("pcbnew") else None


def close_editor(pid: int, socket: Path, board_path: Path, timeout: float = 10.0) -> None:
    """End a standalone PCB editor whose board was just saved. KiCad writes nothing when it
    is ended this way (so it can't overwrite the files Topo is about to write); its lock
    files and socket are left behind, and removed here."""
    import signal
    import time

    os.kill(pid, signal.SIGTERM)
    deadline = time.monotonic() + timeout
    while True:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            break
        if time.monotonic() > deadline:
            raise TimeoutError(f"the PCB editor (process {pid}) did not close")
        time.sleep(0.1)
    board_path = Path(board_path)
    for name in (board_path.name, board_path.with_suffix(".kicad_pro").name):
        (board_path.parent / f"~{name}.lck").unlink(missing_ok=True)
    Path(socket).unlink(missing_ok=True)
