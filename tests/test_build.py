"""Building the topo project folder from saved files (topo/build.py, topo/cli.py)."""
import shutil
from pathlib import Path

import json

import pytest

from topo import cli
from topo.build import build_topo, topo_board_path

FIXTURE = Path(__file__).parent / "fixtures" / "two_groups"


@pytest.fixture
def source(tmp_path):
    for path in FIXTURE.iterdir():
        shutil.copy(path, tmp_path / path.name)
    return tmp_path / "two_groups.kicad_pcb"


def test_build_writes_the_topo_folder(source):
    result = build_topo(source)
    assert result.ok, result.report()
    folder = source.parent / "Topo"
    assert sorted(p.name for p in folder.iterdir()) == [
        "topo-state.json", "two_groups-topo.kicad_pcb", "two_groups-topo.kicad_prl", "two_groups-topo.kicad_pro"]


def test_existing_topo_board_is_kept(source):
    build_topo(source)
    target = topo_board_path(source)
    target.write_text("arranged by the user")
    result = build_topo(source)
    assert not result.ok and "already exists" in result.report()
    assert target.read_text() == "arranged by the user"
    assert build_topo(source, force=True).ok


def test_open_topo_board_is_not_touched(source):
    build_topo(source)
    target = topo_board_path(source)
    (target.parent / f"~{target.name}.lck").write_text("")
    assert "open in KiCad" in build_topo(source, force=True).report()


def test_invalid_classes_write_nothing(source):
    result = build_topo(source, netclass_map={})
    assert not result.ok and not (source.parent / "Topo").exists()


def test_cli_check(source, capsys):
    assert cli.main(["check", str(source)]) == 0
    out = capsys.readouterr().out
    assert "Topo_MCU: 2 parts, 2 tracks, 1 vias, 1 crossing; topo nets: Topo_BUS" in out


# --- updating an existing topo board (Build when it exists; topo/refresh.py) -------------------

from topo import board as boardmod, sexpr
from topo.sexpr import Sym


def _edit_topo(source, edit):
    path = topo_board_path(source)
    root = sexpr.loads(path.read_text(encoding="utf-8"))
    edit(root)
    path.write_text(sexpr.dumps(root) + "\n", encoding="utf-8")


def _topo_footprint(root, name):
    return next(node for node in root[1:] if sexpr.tag(node) == "footprint" and node[1] == name)


def _move_mcu_in_topo(root):
    at = sexpr.child(_topo_footprint(root, "Topo_MCU"), "at")
    at[1:] = [30.0, 30.0, 90.0]
    root.append([Sym("segment"), [Sym("start"), 30.0, 30.0], [Sym("end"), 45.0, 20.0], [Sym("width"), 0.65],
                 [Sym("layer"), "F.Cu"], [Sym("net"), "Topo_BUS"], [Sym("uuid"), "11111111-2222-4333-8444-555555555555"]])


def _read_topo(source):
    return boardmod.parse(topo_board_path(source).read_text(encoding="utf-8"))


def test_update_keeps_topo_placement_and_routing(source):
    build_topo(source)
    _edit_topo(source, _move_mcu_in_topo)
    result = build_topo(source, update=True)
    assert result.ok and result.updated, result.report()
    topo = _read_topo(source)
    mcu = next(fp for fp in topo.footprints if fp.reference == "Topo_MCU")
    assert (mcu.pose.x, mcu.pose.y, mcu.pose.angle) == (30, 30, 90)
    assert [t.uuid for t in topo.tracks] == ["11111111-2222-4333-8444-555555555555"]
    # pads turned with the footprint: absolute angle 90 for pads that were at 0
    assert {pad.angle for pad in mcu.pads} == {90}
    assert result.backup is not None and (result.backup / "two_groups-topo.kicad_pcb").exists()


def test_update_picks_up_changes_inside_a_group(source):
    build_topo(source)
    before = next(fp for fp in _read_topo(source).footprints if fp.reference == "Topo_MCU")
    text = source.read_text(encoding="utf-8")
    source.write_text(text.replace("(at 15 25 90)", "(at 16 25 90)"), encoding="utf-8")   # C1 moves 1 mm
    result = build_topo(source, update=True)
    assert not any("follows" in str(issue) for issue in result.issues)    # rearranged, not moved
    after = next(fp for fp in _read_topo(source).footprints if fp.reference == "Topo_MCU")
    assert after.pose == before.pose
    assert sorted(p.center for p in after.pads) != sorted(p.center for p in before.pads) or \
        after.shapes != before.shapes
    import json
    state = json.loads((source.parent / "Topo" / "topo-state.json").read_text())
    c1 = next(m for m in state["groups"]["Topo_MCU"]["members"].values() if m["reference"] == "C1")
    assert c1["pose"][:2] == [16, 25]


def test_group_moved_in_the_source_takes_its_topo_footprint_along(source):
    import json
    build_topo(source)
    before = next(fp for fp in _read_topo(source).footprints if fp.reference == "Topo_CONN").pose
    text = source.read_text(encoding="utf-8")
    source.write_text(text.replace("(at 45 20)", "(at 47 21)"), encoding="utf-8")    # J1, alone in Topo_CONN
    result = build_topo(source, update=True)
    assert any("follows" in str(issue) for issue in result.issues)
    after = next(fp for fp in _read_topo(source).footprints if fp.reference == "Topo_CONN").pose
    assert (after.x - before.x, after.y - before.y) == pytest.approx((2, 1))


def test_update_refuses_an_open_topo_board(source):
    build_topo(source)
    lock = topo_board_path(source).parent / f"~{topo_board_path(source).name}.lck"
    lock.write_text("{}")
    result = build_topo(source, update=True)
    assert not result.ok and "open in KiCad" in result.report()
    # unless the caller saves it and reloads it afterwards (launcher.export_topo)
    reloaded = build_topo(source, update=True, open_ok=True)
    assert reloaded.ok and reloaded.updated


def test_no_running_kicad_means_no_open_board(tmp_path, monkeypatch):
    from topo import live
    monkeypatch.setenv("KICAD_API_SOCKET", f"ipc://{tmp_path}/api.sock")
    assert live.socket_folder() == tmp_path
    (tmp_path / "api-1.sock").write_text("")        # stale: nothing listens there
    pytest.importorskip("kipy")
    assert live.find_open_board(tmp_path / "x.kicad_pcb") is None


def _topo_project(source):
    return topo_board_path(source).with_suffix(".kicad_pro")


def test_update_keeps_net_colors_and_reports_project_changes(source):
    build_topo(source)
    pro = _topo_project(source)
    first = json.loads(pro.read_text())
    again = build_topo(source, update=True)
    assert again.ok and not again.project_changed
    assert json.loads(pro.read_text())["net_settings"] == first["net_settings"]
    # a color picked in the topo board survives
    first["net_settings"]["classes"][1]["pcb_color"] = "rgba(1, 2, 3, 1.000)"
    pro.write_text(json.dumps(first))
    kept = build_topo(source, update=True)
    assert not kept.project_changed
    assert json.loads(pro.read_text())["net_settings"]["classes"][1]["pcb_color"] == "rgba(1, 2, 3, 1.000)"


def test_first_update_with_colors_turns_them_on(source):
    build_topo(source)
    pro, prl = _topo_project(source), topo_board_path(source).with_suffix(".kicad_prl")
    old = json.loads(pro.read_text())
    for entry in old["net_settings"]["classes"]:
        entry["pcb_color"] = "rgba(0, 0, 0, 0.000)"          # a topo board from before colors
    pro.write_text(json.dumps(old))
    prl.write_text(json.dumps({"board": {"net_color_mode": 1, "active_layer": 31}, "meta": {"version": 5}}))
    result = build_topo(source, update=True, write=False)
    assert result.project_changed and not result.written
    assert json.loads(pro.read_text()) == old                 # write=False wrote nothing
    build_topo(source, update=True)
    local = json.loads(prl.read_text())
    assert local["board"] == {"net_color_mode": 2, "active_layer": 31}
    # later updates leave the user's display choice alone
    local["board"]["net_color_mode"] = 1
    prl.write_text(json.dumps(local))
    build_topo(source, update=True)
    assert json.loads(prl.read_text())["board"]["net_color_mode"] == 1
