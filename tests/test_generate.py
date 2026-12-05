"""The generated topo board (topo/generate.py), read back with our own parser."""
import json
from pathlib import Path

import pytest

from topo import board as boardmod
from topo import generate, model, netclasses

FIXTURE = Path(__file__).parent / "fixtures" / "two_groups"


@pytest.fixture(scope="module")
def files():
    source = boardmod.parse((FIXTURE / "two_groups.kicad_pcb").read_text(encoding="utf-8"))
    project = netclasses.load_project(FIXTURE / "two_groups.kicad_pro")
    topo = model.build(source, netclasses.resolve(project, source.nets()))
    return generate.generate(topo, project, "two_groups")


@pytest.fixture(scope="module")
def topo_board(files):
    return boardmod.parse(files["two_groups-topo.kicad_pcb"])


def test_file_names(files):
    assert set(files) == {"two_groups-topo.kicad_pcb", "two_groups-topo.kicad_pro", "topo-state.json"}


def test_one_footprint_per_group(topo_board):
    assert sorted(fp.reference for fp in topo_board.footprints) == ["Topo_CONN", "Topo_MCU"]
    mcu = next(fp for fp in topo_board.footprints if fp.reference == "Topo_MCU")
    assert mcu.pose.x == pytest.approx(15) and mcu.pose.angle == 0


def test_hull_pads_carry_the_topo_net(topo_board):
    pads = {fp.reference: sorted((p.net, tuple(p.copper_layers)) for p in fp.pads) for fp in topo_board.footprints}
    assert pads["Topo_MCU"] == [("Topo_BUS", ("F.Cu",))]                       # SMD pads: front only
    assert pads["Topo_CONN"] == [("Topo_BUS", ("B.Cu",)), ("Topo_BUS", ("F.Cu",))]  # TH: both sides
    assert topo_board.nets() == {"Topo_BUS"}


def test_hull_pad_covers_the_source_pads(topo_board):
    mcu = next(fp for fp in topo_board.footprints if fp.reference == "Topo_MCU")
    xs = [p[0] for p in mcu.pads[0].outline]
    ys = [p[1] for p in mcu.pads[0].outline]
    # U1 pads 1 and 2 span x 15.9..16.5, y 19.2..20.8 on the source board
    assert min(xs) <= 15.9 + 1e-6 and max(xs) >= 16.5 - 1e-6
    assert min(ys) <= 19.2 + 1e-6 and max(ys) >= 20.8 - 1e-6


def test_layers_detail_obstacles_and_outline(files, topo_board):
    names = {layer.name: layer.user_name for layer in topo_board.layers}
    assert names["User.1"] == "Topo.Detail" and names["User.2"] == "Topo.Obstacles"
    assert len(topo_board.outline) == 1
    obstacles = [s for s in topo_board.shapes if s.layer == "User.2"]
    assert obstacles, "R9, the leaving bus track and the GND plane outline"
    mcu = next(fp for fp in topo_board.footprints if fp.reference == "Topo_MCU")
    assert any(s.layer == "User.2" for s in mcu.shapes)   # the GND via inside the group
    assert any(s.layer == "User.1" for s in mcu.shapes)
    assert any(s.layer == "F.CrtYd" for s in mcu.shapes)


def test_project_bus_width(files):
    pro = json.loads(files["two_groups-topo.kicad_pro"])
    bus = next(c for c in pro["net_settings"]["classes"] if c["name"] == "Topo_BUS")
    assert bus["track_width"] == pytest.approx(2 * 0.25 + 0.15)
    assert pro["net_settings"]["netclass_patterns"] == [{"netclass": "Topo_BUS", "pattern": "Topo_BUS"}]


def test_state_records_reference_poses(files):
    state = json.loads(files["topo-state.json"])
    assert state["groups"]["Topo_MCU"]["reference_pose"][2] == 0
    assert len(state["groups"]["Topo_MCU"]["members"]) == 2


def test_deterministic():
    source = boardmod.parse((FIXTURE / "two_groups.kicad_pcb").read_text(encoding="utf-8"))
    project = netclasses.load_project(FIXTURE / "two_groups.kicad_pro")
    build = lambda: generate.generate(model.build(source, netclasses.resolve(project, source.nets())),
                                      project, "two_groups")
    assert build() == build()
