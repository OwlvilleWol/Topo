"""Apply topo (topo/apply.py): how source groups follow their topo footprints, and the guides."""
import json
from pathlib import Path

import pytest

from topo import apply, board as boardmod, generate, model, netclasses
from topo.geometry import Pose, delta

FIXTURE = Path(__file__).parent / "fixtures" / "two_groups"


def _setup():
    source = boardmod.parse((FIXTURE / "two_groups.kicad_pcb").read_text(encoding="utf-8"))
    project = netclasses.load_project(FIXTURE / "two_groups.kicad_pro")
    topo_model = model.build(source, netclasses.resolve(project, source.nets()))
    files = generate.generate(topo_model, project, "two_groups")
    return topo_model, boardmod.parse(files["two_groups-topo.kicad_pcb"]), json.loads(files["topo-state.json"])


def _footprint(board, reference):
    return next(fp for fp in board.footprints if fp.reference == reference)


def test_nothing_moved_means_nothing_to_do():
    topo_model, topo, state = _setup()
    plan = apply.plan(topo_model, topo, state)
    assert plan.ok and not plan.moving() and not plan.skipped()
    assert {p.status for p in plan.groups.values()} == {apply.UNCHANGED}


def test_moved_topo_footprint_moves_what_the_group_owns():
    topo_model, topo, state = _setup()
    mcu = _footprint(topo, "Topo_MCU")
    mcu.pose = Pose(mcu.pose.x + 10, mcu.pose.y + 5, 90)
    plan = apply.plan(topo_model, topo, state)
    [group] = plan.moving()
    assert group.name == "Topo_MCU"
    reference = Pose(*state["groups"]["Topo_MCU"]["reference_pose"])
    assert group.delta == delta(reference, mcu.pose)
    owned = group.owned
    assert sorted(fp.reference for fp in owned.footprints) == ["C1", "U1"]
    assert any(track.net == "LOCAL1" for track in owned.tracks)
    # the group's reference point lands exactly on the topo footprint
    moved = group.delta.apply((reference.x, reference.y))
    assert moved == pytest.approx((mcu.pose.x, mcu.pose.y))
    assert plan.groups["Topo_CONN"].status == apply.UNCHANGED


def test_group_moved_in_the_source_is_kept_unless_forced():
    topo_model, topo, state = _setup()
    shift = Pose(3, 0, 0)
    for fp in topo_model.groups["Topo_MCU"].footprints:
        fp.pose = Pose(fp.pose.x + 3, fp.pose.y, fp.pose.angle)
    plan = apply.plan(topo_model, topo, state)
    assert [p.name for p in plan.skipped()] == ["Topo_MCU"]
    assert plan.groups["Topo_MCU"].status == apply.SOURCE_MOVED
    forced = apply.plan(topo_model, topo, state, force=True)
    [group] = forced.moving()
    assert group.delta.x == pytest.approx(-shift.x) and group.delta.y == pytest.approx(0)


def test_moved_on_both_sides_is_a_conflict():
    topo_model, topo, state = _setup()
    for fp in topo_model.groups["Topo_MCU"].footprints:
        fp.pose = Pose(fp.pose.x + 3, fp.pose.y, fp.pose.angle)
    mcu = _footprint(topo, "Topo_MCU")
    mcu.pose = Pose(mcu.pose.x, mcu.pose.y + 4, 0)
    assert apply.plan(topo_model, topo, state).groups["Topo_MCU"].status == apply.CONFLICT


def test_rearranged_group_is_not_a_move():
    topo_model, topo, state = _setup()
    c1 = next(fp for fp in topo_model.groups["Topo_MCU"].footprints if fp.reference == "C1")
    c1.pose = Pose(c1.pose.x + 1, c1.pose.y, c1.pose.angle)
    assert apply.plan(topo_model, topo, state).groups["Topo_MCU"].status == apply.UNCHANGED


def test_best_fit_recovers_a_rigid_motion():
    motion = Pose(4, -2, 30)
    old = [Pose(0, 0, 0), Pose(5, 1, 0), Pose(2, 7, 90)]
    new = [Pose(*motion.apply((p.x, p.y)), p.angle + 30) for p in old]
    fit = apply.best_fit(old, new)
    assert (fit.x, fit.y, fit.angle) == pytest.approx((4, -2, 30))


def test_guides_follow_the_topo_routing():
    topo_model, topo, state = _setup()
    topo.tracks.append(boardmod.Track("t1", "Topo_BUS", "F.Cu", 0.65, (16, 20), (45, 20)))
    topo.vias.append(boardmod.Via("v1", "Topo_BUS", (30, 20), 0.6, 0.3, ["F.Cu", "B.Cu"]))
    plan = apply.plan(topo_model, topo, state)
    assert plan.guide_layers == {"F.Cu": "User.3", "B.Cu": "User.4"}
    kinds = sorted((g.layer, g.kind) for g in plan.guides)
    assert kinds == [("User.3", "circle"), ("User.3", "segment"), ("User.4", "circle")]
    segment = next(g for g in plan.guides if g.kind == "segment")
    assert segment.width == 0.65 and segment.points == [(16, 20), (45, 20)]


def test_guide_layers_avoid_layers_in_use_and_stay_put():
    topo_model, _, state = _setup()
    source = topo_model.board
    source.shapes.append(boardmod.Shape("line", "User.3", [(0, 0), (1, 1)], uuid="mine"))
    assert apply.guide_layers(source, {}, []) == {"F.Cu": "User.4", "B.Cu": "User.5"}
    assert apply.guide_layers(source, {}, ["mine"]) == {"F.Cu": "User.3", "B.Cu": "User.4"}
    kept = {"F.Cu": "User.9", "B.Cu": "User.8"}
    assert apply.guide_layers(source, kept, []) == kept


def test_next_state_records_the_new_reference():
    topo_model, topo, state = _setup()
    mcu = _footprint(topo, "Topo_MCU")
    mcu.pose = Pose(mcu.pose.x + 10, mcu.pose.y, 180)
    plan = apply.plan(topo_model, topo, state)
    after = apply.next_state(state, plan, topo_model, ["g1"])
    assert after["groups"]["Topo_MCU"]["reference_pose"] == [mcu.pose.x, mcu.pose.y, 180]
    assert after["guides"] == ["g1"] and after["guide_layers"] == plan.guide_layers
    assert after["groups"]["Topo_CONN"] == state["groups"]["Topo_CONN"]
    # applying the moved members against the new state finds nothing more to do
    group = plan.groups["Topo_MCU"]
    for fp in topo_model.groups["Topo_MCU"].footprints:
        x, y = group.delta.apply((fp.pose.x, fp.pose.y))
        fp.pose = Pose(x, y, (fp.pose.angle + group.delta.angle) % 360)
    again = apply.plan(topo_model, topo, after)
    assert not again.moving() and not again.skipped()


def _edge(uuid, a, b):
    return boardmod.Shape("line", "Edge.Cuts", [a, b], uuid=uuid)


def test_untouched_outline_stays():
    topo_model, topo, state = _setup()
    plan = apply.plan(topo_model, topo, state)
    assert plan.outline.status == "unchanged" and not plan.replace_outline


def test_outline_edited_in_the_topo_board_goes_back():
    topo_model, topo, state = _setup()
    edges = [s for s in topo.shapes if s.layer == "Edge.Cuts"]
    edges[0].points = [(p[0] + 5, p[1]) for p in edges[0].points]
    plan = apply.plan(topo_model, topo, state)
    assert plan.replace_outline and plan.outline.status == "changed in the topo board"
    after = apply.next_state(state, plan, topo_model, [])
    assert after["outline"]["source"] == after["outline"]["topo"]


def test_outline_edited_on_both_sides_is_kept_unless_forced():
    topo_model, topo, state = _setup()
    topo.shapes.append(_edge("t", (0, 0), (1, 0)))
    topo_model.board.shapes.append(_edge("s", (0, 0), (0, 1)))
    plan = apply.plan(topo_model, topo, state)
    assert plan.outline_kept() and not plan.replace_outline
    assert apply.plan(topo_model, topo, state, force=True).replace_outline


def test_outline_edited_only_in_the_source_is_kept():
    topo_model, topo, state = _setup()
    topo_model.board.shapes.append(_edge("s", (0, 0), (0, 1)))
    plan = apply.plan(topo_model, topo, state)
    assert plan.outline.status == "changed in the source" and not plan.replace_outline


def test_footprint_outlines_are_not_sent_back():
    from topo import outline
    topo_model, topo, state = _setup()
    mirrored = set(state["outline"]["mirrored"])
    edges = outline.board_edges(topo, mirrored)
    assert all(s.uuid not in mirrored for s in edges)
    # an older state file without the record still recognizes them by geometry
    assert outline.mirrored_by_geometry(topo, topo_model.board) == mirrored
