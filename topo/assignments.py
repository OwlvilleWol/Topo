"""Where Topo's own group assignments live (docs/DESIGN.md, "Assigning groups").

- Components: a footprint field `Topo` holding the bare group name (`PSU` -> group
  `Topo_PSU`). Set by the Assign group command, editable in Footprint Properties.
- Nets: `Topo/topo-nets.json` beside the topo board, since KiCad 10's API cannot assign
  nets to net classes. (KiCad 11 adds Project.set_net_class_assignments; then Topo can
  write real Topo_* net classes instead.)

`Topo_*` component and net classes set up in KiCad are read as well (model.build).
"""
from __future__ import annotations

import json
from pathlib import Path

from .model import FIELD, PREFIX

NETS_FILE = "topo-nets.json"
NETS_VERSION = 1


def group_name(text: str, prefix: str = PREFIX) -> str:
    """'PSU', ' Topo_PSU ' -> 'Topo_PSU'; '' -> '' (meaning: no group)."""
    text = text.strip()
    if text.startswith(prefix):
        text = text[len(prefix):].strip()
    if not text:
        return ""
    if "," in text:  # KiCad joins composite class names with commas
        raise ValueError("a group name cannot contain a comma")
    return prefix + text


def field_value(group: str, prefix: str = PREFIX) -> str:
    """'Topo_PSU' -> 'PSU', the bare name the footprint field holds."""
    return group[len(prefix):] if group.startswith(prefix) else group


class NetStore:
    """Topo/topo-nets.json: {"version": 1, "groups": {"Topo_BUS": ["BUS0", "BUS1"]}}."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.groups: dict = {}
        if self.path.is_file():
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.groups = {name: sorted(set(nets)) for name, nets in data.get("groups", {}).items()}

    @classmethod
    def for_board(cls, source_pcb: Path) -> "NetStore":
        from .build import topo_folder
        return cls(topo_folder(source_pcb) / NETS_FILE)

    def net_map(self) -> dict:
        """net name -> [group], the shape model.build takes."""
        return {net: [group] for group, nets in self.groups.items() for net in nets}

    def assign(self, nets, group: str) -> None:
        """Move nets into group; an empty group removes them from any group."""
        nets = set(nets)
        for name in list(self.groups):
            remaining = sorted(set(self.groups[name]) - nets)
            if remaining:
                self.groups[name] = remaining
            else:
                del self.groups[name]
        if group:
            self.groups[group] = sorted(set(self.groups.get(group, [])) | nets)

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {"version": NETS_VERSION, "groups": {name: self.groups[name] for name in sorted(self.groups)}}
        self.path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
