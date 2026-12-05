"""S-expressions, geometry, board parsing, net classes and the topo model."""
import math
from pathlib import Path

import pytest

from topo import board as boardmod
from topo import model, netclasses, sexpr
from topo.geometry import Pose, convex_hull, delta, inside

FIXTURE = Path(__file__).parent / "fixtures" / "two_groups"


@pytest.fixture(scope="module")
def board():
    return boardmod.parse((FIXTURE / "two_groups.kicad_pcb").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def topo(board):
    project = netclasses.load_project(FIXTURE / "two_groups.kicad_pro")
    return model.build(board, netclasses.resolve(project, board.nets()))


# --- sexpr --------------------------------------------------------------------------------

def test_sexpr_round_trip_keeps_quoting():
    text = '(a (b "x y" 1.5) (c sym "q\\"uote") "")'
    tree = sexpr.loads(text)
    assert tree[1][1] == "x y" and not isinstance(tree[1][1], sexpr.Sym)
    assert isinstance(tree[1][2], sexpr.Sym)
    assert tree[2][2] == 'q"uote'
    assert sexpr.loads(sexpr.dumps(tree)) == tree


def test_sexpr_rejects_unbalanced():
    with pytest.raises(ValueError):
        sexpr.loads("(a (b)")


def test_fmt_numbers():
    assert sexpr.fmt(1.0) == "1" and sexpr.fmt(-0.0000001) == "0" and sexpr.fmt(0.1234567) == "0.123457"


# --- geometry -----------------------------------------------------------------------------

def test_rotation_matches_kicad():
    """A footprint at 90°: its left pad (-1, 0) ends up below the origin (Y down)."""
    x, y = Pose(0, 0, 90).apply((-1, 0))
    assert math.isclose(x, 0, abs_tol=1e-9) and math.isclose(y, 1)


def test_pose_delta_and_inverse():
    old, new = Pose(10, 5, 30), Pose(-3, 7, 120)
    d = delta(old, new)
    for point in ((0, 0), (1, 2), (-4, 0.5)):
        moved = d.apply(old.apply(point))
        expected = new.apply(point)
        assert math.isclose(moved[0], expected[0], abs_tol=1e-9)
        assert math.isclose(moved[1], expected[1], abs_tol=1e-9)
    assert old.then(old.inverse()).is_identity()


def test_hull_and_inside():
    hull = convex_hull([(0, 0), (2, 0), (2, 2), (0, 2), (1, 1)])
    assert len(hull) == 4
    assert inside((1, 1), hull) and inside((2, 1), hull) and not inside((3, 1), hull)


# --- board --------------------------------------------------------------------------------

def test_board_parse(board):
    assert board.version == 20260206
    assert board.copper_layers == ["F.Cu", "B.Cu"]
    assert [fp.reference for fp in board.footprints] == ["U1", "C1", "J1", "R9"]
    assert len(board.tracks) == 3 and len(board.vias) == 1 and len(board.zones) == 1
    assert len(board.outline) == 1
    assert board.nets() == {"BUS0", "BUS1", "GND", "LOCAL1", "NETX"}


def test_pad_positions_follow_footprint_rotation(board):
    c1 = board.footprints[1]
    pad = next(p for p in c1.pads if p.number == "1")
    assert pad.center == pytest.approx((15, 25.8))  # (-0.8, 0) rotated 90° at (15, 25)


def test_through_pads_expand_to_all_copper(board):
    j1 = board.footprints[2]
    assert j1.pads[0].copper_layers == ["F.Cu", "B.Cu"] and j1.pads[0].drill == 1


def test_through_via_spans_copper(board):
    assert board.vias[0].layers == ["F.Cu", "B.Cu"]


# --- net classes --------------------------------------------------------------------------

def test_netclass_patterns():
    project = {"net_settings": {"netclass_patterns": [{"netclass": "Topo_BUS", "pattern": "BUS*"},
                                                      {"netclass": "Fast", "pattern": "BUS[01]"},
                                                      {"netclass": "Re", "pattern": "D.*"}],
                                "netclass_assignments": {"X": ["Topo_X"]}}}
    resolved = netclasses.resolve(project, ["BUS0", "BUS7", "DATA", "X", "GND"])
    assert resolved == {"BUS0": ["Topo_BUS", "Fast"], "BUS7": ["Topo_BUS"], "DATA": ["Re"],
                        "X": ["Topo_X"], "GND": []}


def test_netclass_values_fall_back_to_default():
    found = netclasses.classes(netclasses.load_project(FIXTURE / "two_groups.kicad_pro"))
    assert found["Topo_BUS"].track_width == 0.25 and found["Topo_BUS"].via_drill == 0.3


# --- model --------------------------------------------------------------------------------

def test_groups_and_nets(topo):
    assert set(topo.groups) == {"Topo_MCU", "Topo_CONN"}
    assert {fp.reference for fp in topo.groups["Topo_MCU"].footprints} == {"U1", "C1"}
    assert topo.nets["Topo_BUS"].nets == {"BUS0", "BUS1"}
    assert topo.ok, topo.issues
    pads = topo.topo_pads(topo.groups["Topo_MCU"])
    assert {p.number for p in pads["Topo_BUS"]} == {"1", "2"}


def test_ownership(topo):
    mcu = topo.groups["Topo_MCU"]
    assert model.internal_nets(topo, mcu) == {"LOCAL1"}
    owned = model.owned(topo, mcu)
    assert {t.uuid[-2:] for t in owned.tracks} == {"f1", "f2"}   # internal net + stub inside hull
    assert [t.uuid[-2:] for t in owned.cut] == ["f3"]            # the bus leaving the group
    assert [v.uuid[-2:] for v in owned.vias] == ["b1"]
    assert owned.zones == []                                     # the GND plane stays


def test_unowned_are_obstacles(topo):
    owned = {name: model.owned(topo, g) for name, g in topo.groups.items()}
    rest = model.unowned(topo, owned)
    assert [fp.reference for fp in rest["footprints"]] == ["R9"]
    assert [t.uuid[-2:] for t in rest["tracks"]] == ["f3"]
    assert len(rest["zones"]) == 1


def test_two_topo_classes_is_an_error(board):
    u1 = board.footprints[0]
    u1.classes.append("Topo_OTHER")
    try:
        found = model.build(board, {"BUS0": ["Topo_BUS"], "BUS1": ["Topo_BUS"]})
    finally:
        u1.classes.remove("Topo_OTHER")
    assert not found.ok
    assert any("U1" in issue.message for issue in found.issues)


def test_single_group_net_is_a_warning(board):
    found = model.build(board, {"LOCAL1": ["Topo_L"], "BUS0": ["Topo_BUS"], "BUS1": ["Topo_BUS"]})
    assert any("Topo_L only reaches Topo_MCU" in issue.message for issue in found.issues)
    assert found.ok


def test_outline_includes_footprint_edge_cuts(board):
    assert len(model.outline(board)) == 2      # the board rectangle and J1's cut-out line
