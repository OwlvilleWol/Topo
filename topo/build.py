"""Build the topo board for a source board: check the topo classes, then write the topo
project into <project folder>/Topo/.

Used by the KiCad action (live board text and net classes from the API) and by the
command line (files only).
"""
from __future__ import annotations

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

    @property
    def ok(self) -> bool:
        return bool(self.written)

    def report(self) -> str:
        lines = [str(issue) for issue in self.issues]
        if self.model is not None:
            lines.append(f"{len(self.model.groups)} topo groups, {len(self.model.nets)} topo nets")
        lines.extend(f"wrote {path}" for path in self.written)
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


def build_topo(source_pcb: Path, board_text: str | None = None,
               netclass_map: Mapping[str, list] | None = None, force: bool = False) -> Result:
    """board_text and netclass_map come from the live board when given; otherwise the saved
    .kicad_pcb and the patterns in its .kicad_pro are used."""
    source_pcb = Path(source_pcb)
    project = netclasses.load_project(source_pcb.with_suffix(".kicad_pro"))
    topo = load_model(source_pcb, board_text, netclass_map, project)
    result = Result(issues=list(topo.issues), model=topo)
    if not topo.ok:
        return result

    target = topo_board_path(source_pcb)
    if target.exists() and not force:
        result.issues.insert(0, model.Issue(model.ERROR,
            f"The topo board already exists ({FOLDER}/{target.name}). Building it again would throw away "
            "your topo arrangement and routing, so Topo left it alone.\n"
            "- To move this board's groups to match the topo board: Topo: Apply topo board.\n"
            f"- To start over: delete {FOLDER}/{target.name} (close it in KiCad first) and build again."))
        return result
    if is_open(target):
        result.issues.append(model.Issue(model.ERROR, f"{target.name} is open in KiCad; close it first"))
        return result

    folder = topo_folder(source_pcb)
    folder.mkdir(exist_ok=True)
    for name, content in generate.generate(topo, project, source_pcb.stem).items():  # never topo-nets.json
        path = folder / name
        path.write_text(content, encoding="utf-8")
        result.written.append(path)
    return result
