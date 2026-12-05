"""The board outline (Edge.Cuts) on both sides: which side changed it since the last sync.

The topo board carries two kinds of Edge.Cuts graphics: copies of the source board's own
outline, and outlines drawn inside source footprints (mounting holes, cut-outs), mirrored as
board graphics. Only the first kind is the user's to edit; the second follows the footprints
and is never sent back. topo-state.json keeps the UUIDs of the second kind and a geometry
signature of each side's outline as of the last sync.
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field

EDGE = "Edge.Cuts"
UNCHANGED, TOPO, SOURCE, CONFLICT = "unchanged", "changed in the topo board", "changed in the source", "conflict"


def board_edges(board, exclude=()) -> list:
    """The board-level Edge.Cuts graphics (not those inside footprints)."""
    exclude = set(exclude)
    return [shape for shape in board.shapes if shape.layer == EDGE and shape.uuid not in exclude]


def signature(shapes) -> str:
    """Geometry only (no UUIDs, widths or order), so a copy matches its original."""
    canonical = sorted(json.dumps([shape.kind, [[round(x, 4), round(y, 4)] for x, y in shape.points]])
                       for shape in shapes)
    return hashlib.sha1("\n".join(canonical).encode()).hexdigest()[:16]


def mirrored_by_geometry(topo, source, tolerance: float = 1e-3) -> set:
    """For state files written before the UUIDs were kept: topo Edge.Cuts graphics lying on
    some source footprint's Edge.Cuts outline."""
    targets = [p for fp in source.footprints for s in fp.shapes if s.layer == EDGE for p in s.points]
    found = set()
    for shape in board_edges(topo):
        if targets and all(any(math.hypot(x - tx, y - ty) < tolerance for tx, ty in targets)
                           for x, y in shape.points):
            found.add(shape.uuid)
    return found


def record(source_shapes, topo_shapes, mirrored) -> dict:
    return {"source": signature(source_shapes), "topo": signature(topo_shapes), "mirrored": sorted(mirrored)}


@dataclass
class Change:
    status: str
    topo_shapes: list = field(default_factory=list)     # the topo board's own outline
    source_shapes: list = field(default_factory=list)   # the source board's outline
    mirrored: set = field(default_factory=set)          # topo graphics that mirror footprints

    @property
    def differs(self) -> bool:
        return self.status != UNCHANGED


def compare(source, topo, saved: dict | None) -> Change:
    """saved: the state's "outline" record (None for older state files)."""
    mirrored = set(saved["mirrored"]) if saved else mirrored_by_geometry(topo, source)
    topo_shapes, source_shapes = board_edges(topo, mirrored), board_edges(source)
    topo_sig, source_sig = signature(topo_shapes), signature(source_shapes)
    if topo_sig == source_sig:
        status = UNCHANGED
    elif saved is None:
        status = TOPO                       # the build copied the source's outline
    else:
        in_topo, in_source = topo_sig != saved["topo"], source_sig != saved["source"]
        status = CONFLICT if in_topo and in_source else TOPO if in_topo else SOURCE
    return Change(status, topo_shapes, source_shapes, mirrored)
