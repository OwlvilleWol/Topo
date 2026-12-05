"""launch(): successes become a short fading message, failures a window."""
import sys
import types

import pytest

from topo import dialog, launcher


@pytest.fixture
def shown(monkeypatch, tmp_path):
    calls = []
    fake = types.ModuleType("kipy")
    fake.KiCad = lambda: types.SimpleNamespace(get_board=lambda: "board")
    monkeypatch.setitem(sys.modules, "kipy", fake)
    monkeypatch.setattr(launcher, "source_path", lambda board: tmp_path / "x.kicad_pcb")
    monkeypatch.setattr(dialog, "notify", lambda title, text, details="": calls.append(("notify", text, details)))
    monkeypatch.setattr(dialog, "show", lambda title, text, error=False: calls.append(("show", text, error)))
    return calls


def _run(monkeypatch, result):
    monkeypatch.setitem(launcher.COMMANDS, "probe", lambda board: result)
    return launcher.launch(None, "probe")


def test_success_is_a_short_message(monkeypatch, shown):
    assert _run(monkeypatch, (True, "full report", "done", False)) == 0
    assert shown == [("notify", "done", "")]


def test_notable_success_offers_the_details(monkeypatch, shown):
    _run(monkeypatch, (True, "full report", "done, 1 warning", True))
    assert shown == [("notify", "done, 1 warning", "full report")]


def test_failure_is_a_window(monkeypatch, shown):
    assert _run(monkeypatch, (False, "it broke")) == 1
    assert shown == [("show", "it broke", True)]


def test_cancel_shows_nothing(monkeypatch, shown):
    _run(monkeypatch, (True, ""))
    assert shown == []
