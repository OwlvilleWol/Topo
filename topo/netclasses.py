"""Net classes from a .kicad_pro, for when the live API isn't the source (files, tests).

KiCad assigns a net to every class whose pattern matches it (wildcard or regex, anchored),
plus any explicit assignment from the schematic; a net can carry several classes.
"""
from __future__ import annotations

import fnmatch
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


@dataclass
class NetClass:
    name: str
    track_width: float
    clearance: float
    via_diameter: float
    via_drill: float


def load_project(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8")) if Path(path).is_file() else {}


def classes(project: dict) -> dict:
    """name -> NetClass. Missing values fall back to Default's, then to KiCad's defaults."""
    raw = {c.get("name", ""): c for c in project.get("net_settings", {}).get("classes", [])}
    default = raw.get("Default", {})

    def pick(entry, key, fallback):
        value = entry.get(key)
        if value is None:
            value = default.get(key)
        return float(value) if value is not None else fallback

    return {name: NetClass(name, pick(entry, "track_width", 0.2), pick(entry, "clearance", 0.2),
                           pick(entry, "via_diameter", 0.6), pick(entry, "via_drill", 0.3))
            for name, entry in raw.items()}


def effective(project: dict, names: Iterable[str]) -> NetClass:
    """The settings KiCad routes a net with when it carries the classes `names`: each value
    from the highest-priority class (lowest number) that sets it, else from Default."""
    raw = {c.get("name", ""): c for c in project.get("net_settings", {}).get("classes", [])}
    chosen = sorted((raw[name] for name in names if name in raw and name != "Default"),
                    key=lambda entry: entry.get("priority", 2**31))
    chosen.append(raw.get("Default", {}))

    def pick(key, fallback):
        return next((float(entry[key]) for entry in chosen if entry.get(key) is not None), fallback)

    return NetClass("+".join(names) or "Default", pick("track_width", 0.2), pick("clearance", 0.2),
                    pick("via_diameter", 0.6), pick("via_drill", 0.3))


def _matches(pattern: str, net: str) -> bool:
    if fnmatch.fnmatchcase(net, pattern):
        return True
    try:
        return re.fullmatch(pattern, net) is not None
    except re.error:
        return False


def resolve(project: dict, nets: Iterable[str]) -> dict:
    """net name -> the names of its net classes ("Default" is never listed)."""
    settings = project.get("net_settings", {})
    patterns = [(p.get("netclass", ""), p.get("pattern", "")) for p in settings.get("netclass_patterns") or []]
    assigned = settings.get("netclass_assignments") or {}
    result = {}
    for net in nets:
        found = []
        explicit = assigned.get(net)
        if isinstance(explicit, str):
            found.append(explicit)
        elif isinstance(explicit, list):
            found.extend(explicit)
        found.extend(cls for cls, pattern in patterns if pattern and _matches(pattern, net))
        result[net] = [c for c in dict.fromkeys(found) if c and c != "Default"]
    return result
