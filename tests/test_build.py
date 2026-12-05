"""Building the topo project folder from saved files (topo/build.py, topo/cli.py)."""
import shutil
from pathlib import Path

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
        "topo-state.json", "two_groups-topo.kicad_pcb", "two_groups-topo.kicad_pro"]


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
