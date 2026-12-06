"""Build the topo board for a source board: check the topo classes, then write the topo
project into <project folder>/Topo/.

Used by the KiCad action (live board text and net classes from the API) and by the
command line (files only).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

from . import board as boardmod
from . import generate, model, netclasses
from .assignments import NetStore

FOLDER = "Topo"


@dataclass
class Result:
    written: list = field(default_factory=list)     # Paths
    issues: list = field(default_factory=list)      # model.Issue
    model: model.Model | None = None
    updated: bool = False                           # an existing topo board was refreshed
    backup: Path | None = None                      # where the replaced files were copied
    project_changed: bool = False                   # an update changed the topo project file
    files: dict = field(default_factory=dict)       # what was (or, with write=False, would be) written

    @property
    def ok(self) -> bool:
        return bool(self.written or self.files)

    def report(self) -> str:
        lines = [str(issue) for issue in self.issues]
        if self.model is not None:
            lines.append(f"{len(self.model.groups)} topo groups, {len(self.model.nets)} topo nets")
        lines.extend(f"{'updated' if self.updated else 'wrote'} {path}" for path in self.written)
        if self.backup is not None:
            lines.append(f"the previous files are in {self.backup}")
        if not self.written:
            lines.append("nothing written")
        return "\n".join(lines)


def topo_folder(source_pcb: Path) -> Path:
    return Path(source_pcb).parent / FOLDER


def topo_board_path(source_pcb: Path) -> Path:
    return topo_folder(source_pcb) / f"{Path(source_pcb).stem}-topo.kicad_pcb"


def is_open(path: Path) -> bool:
    """KiCad's lock file next to a board or project that is open in an editor."""
    path = Path(path)
    return any((path.parent / f"~{name}.lck").exists()
               for name in (path.name, path.with_suffix(".kicad_pro").name))


def state_path(source_pcb: Path) -> Path:
    return topo_folder(source_pcb) / "topo-state.json"


def load_model(source_pcb: Path, board_text: str | None = None,
               netclass_map: Mapping[str, list] | None = None, project: dict | None = None) -> model.Model:
    """The source board's groups and topo nets, from the live board when board_text and
    netclass_map are given, else from the saved files."""
    source_pcb = Path(source_pcb)
    if project is None:
        project = netclasses.load_project(source_pcb.with_suffix(".kicad_pro"))
    text = board_text if board_text is not None else source_pcb.read_text(encoding="utf-8")
    board = boardmod.parse(text)
    nets = netclass_map if netclass_map is not None else netclasses.resolve(project, board.nets())
    return model.build(board, nets, assigned_nets=NetStore.for_board(source_pcb).net_map())


BACKUPS = "backups"
KEEP_BACKUPS = 10


def backup(paths, folder: Path) -> Path | None:
    """Copy the files about to be replaced into Topo/backups/<time>/, keeping the last few."""
    import datetime
    import shutil
    existing = [Path(path) for path in paths if Path(path).exists()]
    if not existing:
        return None
    target = folder / BACKUPS / datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    target.mkdir(parents=True, exist_ok=True)
    for path in existing:
        shutil.copy2(path, target / path.name)
    for old in sorted((folder / BACKUPS).iterdir())[:-KEEP_BACKUPS]:
        shutil.rmtree(old, ignore_errors=True)
    return target


def build_topo(source_pcb: Path, board_text: str | None = None,
               netclass_map: Mapping[str, list] | None = None, force: bool = False,
               update: bool = False, open_ok: bool = False, write: bool = True) -> Result:
    """Write the topo board. When it exists already: update=True refreshes it from the
    source and keeps the topo placement and routing (refresh.py); force=True writes a new
    one over it; otherwise nothing is written. board_text and netclass_map come from the
    live board when given; otherwise the saved .kicad_pcb and its .kicad_pro are used.
    open_ok: the topo board may be open in KiCad, because the caller saved it and reloads
    it afterwards (launcher.export_topo). write=False only works out the files (result.files)."""
    from . import refresh

    source_pcb = Path(source_pcb)
    project = netclasses.load_project(source_pcb.with_suffix(".kicad_pro"))
    topo = load_model(source_pcb, board_text, netclass_map, project)
    result = Result(issues=list(topo.issues), model=topo)
    if not topo.ok:
        return result

    target = topo_board_path(source_pcb)
    folder = topo_folder(source_pcb)
    exists = target.exists()
    if exists and not (force or update):
        result.issues.insert(0, model.Issue(model.ERROR,
            f"The topo board already exists ({FOLDER}/{target.name}); nothing was written. "
            "Export again and answer Yes to update it (your topo placement and routing are kept)."))
        return result
    if is_open(target) and not open_ok:
        result.issues.append(model.Issue(model.ERROR, f"{target.name} is open in KiCad, and Topo could not reach "
                                                      "that editor to save and reload it. Save and close it, "
                                                      "then export again."))
        return result

    if exists and update:
        old_project_path = target.with_suffix(".kicad_pro")
        old_project = (json.loads(old_project_path.read_text(encoding="utf-8"))
                       if old_project_path.exists() else {})
        state_file = state_path(source_pcb)
        state = json.loads(state_file.read_text(encoding="utf-8")) if state_file.exists() else {}
        local_path = target.with_suffix(".kicad_prl")
        try:
            old_local = json.loads(local_path.read_text(encoding="utf-8")) if local_path.exists() else None
        except ValueError:
            old_local = None
        refreshed = refresh.refresh(topo, project, source_pcb.stem, target.read_text(encoding="utf-8"),
                                    old_project, state, old_local)
        files = refreshed.files
        result.issues.extend(refreshed.notes)
        result.updated = True
        result.project_changed = refreshed.project_changed
    else:
        files = generate.generate(topo, project, source_pcb.stem)

    result.files = files
    if not write:
        return result
    folder.mkdir(exist_ok=True)
    if exists:
        result.backup = backup([folder / name for name in files], folder)
    for name, content in files.items():  # never topo-nets.json
        path = folder / name
        path.write_text(content, encoding="utf-8")
        result.written.append(path)
    return result
