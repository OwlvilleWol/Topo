"""Topo's own assignments: the Topo footprint field and Topo/topo-nets.json."""
import json
from pathlib import Path

import pytest

from topo import board as boardmod
from topo import model
from topo.assignments import NetStore, field_value, group_name

FIXTURE = Path(__file__).parent / "fixtures" / "two_groups"
BUS = {"BUS0": ["Topo_BUS"], "BUS1": ["Topo_BUS"]}


@pytest.fixture
def board():
    return boardmod.parse((FIXTURE / "two_groups.kicad_pcb").read_text(encoding="utf-8"))


def test_group_names():
    assert group_name("PSU") == "Topo_PSU" and group_name(" Topo_PSU ") == "Topo_PSU"
    assert group_name("") == "" and group_name("Topo_") == ""
    assert field_value("Topo_PSU") == "PSU"
    with pytest.raises(ValueError):
        group_name("a,b")


def test_field_puts_a_footprint_in_a_group(board):
    r9 = board.footprints[3]
    r9.fields["Topo"] = "MCU"
    topo = model.build(board, BUS)
    assert "R9" in {fp.reference for fp in topo.groups["Topo_MCU"].footprints}


def test_field_alone_makes_a_new_group(board):
    board.footprints[3].fields["Topo"] = "Topo_FILTER"
    assert "Topo_FILTER" in model.build(board, BUS).groups


def test_field_and_class_must_agree(board):
    board.footprints[0].fields["Topo"] = "OTHER"          # U1 is in class Topo_MCU
    topo = model.build(board, BUS)
    assert not topo.ok and any("U1" in i.message for i in topo.issues)
    board.footprints[0].fields["Topo"] = "MCU"            # same group: fine
    assert model.build(board, BUS).ok


def test_net_store_round_trip(tmp_path):
    store = NetStore(tmp_path / "Topo" / "topo-nets.json")
    store.assign({"A", "B"}, "Topo_X")
    store.assign({"B", "C"}, "Topo_Y")                  # B moves
    store.save()
    data = json.loads((tmp_path / "Topo" / "topo-nets.json").read_text())
    assert data == {"version": 1, "groups": {"Topo_X": ["A"], "Topo_Y": ["B", "C"]}}
    again = NetStore(tmp_path / "Topo" / "topo-nets.json")
    again.assign({"A"}, "")                             # empty name clears; empty groups go
    assert again.groups == {"Topo_Y": ["B", "C"]}
    assert again.net_map() == {"B": ["Topo_Y"], "C": ["Topo_Y"]}


def test_store_lives_in_the_topo_folder(tmp_path):
    assert NetStore.for_board(tmp_path / "x.kicad_pcb").path == tmp_path / "Topo" / "topo-nets.json"


def test_assigned_nets_make_topo_nets(board):
    topo = model.build(board, {}, assigned_nets=BUS)
    assert topo.nets["Topo_BUS"].nets == {"BUS0", "BUS1"} and topo.ok


def test_assigned_and_netclass_must_agree(board):
    topo = model.build(board, BUS, assigned_nets={"BUS0": ["Topo_OTHER"]})
    assert not topo.ok and any("BUS0" in i.message for i in topo.issues)


def test_stale_assignment_is_a_warning(board):
    topo = model.build(board, BUS, assigned_nets={"GONE": ["Topo_BUS"]})
    assert topo.ok and any("GONE" in i.message for i in topo.issues)


def test_build_reads_the_net_store(tmp_path):
    import shutil
    from topo.build import build_topo
    for path in FIXTURE.iterdir():
        shutil.copy(path, tmp_path / path.name)
    (tmp_path / "two_groups.kicad_pro").write_text("{}")   # no net classes in KiCad at all
    source = tmp_path / "two_groups.kicad_pcb"
    store = NetStore.for_board(source)
    store.assign({"BUS0", "BUS1"}, "Topo_BUS")
    store.save()
    result = build_topo(source)
    assert result.ok, result.report()
    assert (tmp_path / "Topo" / "topo-nets.json").is_file()
