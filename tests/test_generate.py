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
    assert set(files) == {"two_groups-topo.kicad_pcb", "two_groups-topo.kicad_pro", "two_groups-topo.kicad_prl",
                          "topo-state.json"}


def test_each_topo_net_has_its_own_color(files):
    project = json.loads(files["two_groups-topo.kicad_pro"])
    colors = {c["name"]: c.get("pcb_color") for c in project["net_settings"]["classes"]}
    topo = {name: color for name, color in colors.items() if name != "Default"}
    assert topo and all(generate.parse_color(c) for c in topo.values())
    assert len(set(topo.values())) == len(topo)
    assert "pcb_color" not in project["net_settings"]["classes"][0]       # Default keeps the layer colors
    local = json.loads(files["two_groups-topo.kicad_prl"])
    assert local["board"]["net_color_mode"] == generate.NET_COLORS_ALL


def test_net_colors_are_kept_and_never_repeated():
    mine = generate.color_text((1, 2, 3))
    first = generate.color_text(generate.PALETTE[0])
    colors = generate.net_colors(["A", "B", "C"], {"B": first, "C": mine})
    assert colors["B"] == first and colors["C"] == mine
    assert colors["A"] == generate.color_text(generate.PALETTE[1])
    many = generate.net_colors([f"N{i}" for i in range(30)])
    assert len(set(many.values())) == 30


def test_one_footprint_per_group(topo_board):
    assert sorted(fp.reference for fp in topo_board.footprints) == ["Topo_CONN", "Topo_MCU"]
    mcu = next(fp for fp in topo_board.footprints if fp.reference == "Topo_MCU")
    assert mcu.pose.x == pytest.approx(15) and mcu.pose.angle == 0


def test_topo_pads_keep_the_source_shapes(topo_board):
    pads = {fp.reference: fp.pads for fp in topo_board.footprints}
    mcu = sorted(pads["Topo_MCU"], key=lambda p: p.center[1])
    assert [(p.number, p.net, p.shape, p.size) for p in mcu] == [
        ("Topo_BUS", "Topo_BUS", "rect", (0.6, 0.4)), ("Topo_BUS", "Topo_BUS", "rect", (0.6, 0.4))]
    assert [p.center for p in mcu] == [pytest.approx((16.2, 19.4)), pytest.approx((16.2, 20.6))]
    conn = pads["Topo_CONN"]
    assert {p.kind for p in conn} == {"thru_hole"} and all(p.drill == 1 for p in conn)
    assert topo_board.nets() == {"Topo_BUS"}


def test_jumper_flag(files):
    assert files["two_groups-topo.kicad_pcb"].count("(duplicate_pad_numbers_are_jumpers yes)") == 2


def test_layers_detail_obstacles_and_outline(files, topo_board):
    names = {layer.name: layer.user_name for layer in topo_board.layers}
    assert names["User.1"] == "Topo.Detail" and names["User.2"] == "Topo.Obstacles"
    assert len(topo_board.outline) == 2         # the board rectangle, and J1's cut-out mirrored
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


def test_effective_class_follows_kicad_priority():
    project = {"net_settings": {"classes": [
        {"name": "Default", "track_width": 0.2, "clearance": 0.15, "via_diameter": 0.6, "via_drill": 0.3},
        {"name": "Power", "track_width": 1.5, "clearance": None, "priority": 5},
        {"name": "Wide", "track_width": 2.0, "clearance": 0.3, "priority": 9},
        {"name": "Topo_24V", "track_width": None, "priority": 0}]}}
    power = netclasses.effective(project, ["Topo_24V", "Power", "Wide"])
    assert (power.track_width, power.clearance) == (1.5, 0.3)    # width from Power, clearance from Wide
    assert netclasses.effective(project, []).track_width == 0.2


def test_topo_net_is_as_wide_as_its_members():
    nc = netclasses.NetClass
    single = generate.corridor([nc("P", 1.5, 0.2, 0.8, 0.4)])
    assert single == (1.5, 0.2, 0.8, 0.4)                        # a 1.5 mm rail stays 1.5 mm
    bus = generate.corridor([nc("a", 0.2, 0.15, 0.6, 0.3), nc("b", 0.5, 0.2, 0.6, 0.3)])
    assert bus == (pytest.approx(0.2 + 0.5 + 0.2), 0.2, 0.6, 0.3)
