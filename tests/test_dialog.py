"""Where Topo's windows go (topo/dialog.py): over the KiCad window, kept on its display."""
from topo import dialog

LOWER = (1021, 1440, 1470, 956)      # a second display below the main one


def test_window_stays_on_its_display():
    assert dialog._fit(1500, 1600, 400, 200, LOWER) == "+1500+1600"
    assert dialog._fit(2400, 2300, 400, 200, LOWER) == "+2091+2196"     # pushed back from the corner
    assert dialog._fit(900, 1000, 400, 200, LOWER) == "+1021+1440"


def test_unknown_editor_falls_back_to_the_main_screen():
    class Screen:
        winfo_screenwidth = staticmethod(lambda: 1920)
        winfo_screenheight = staticmethod(lambda: 1080)
    dialog._where = ()
    try:
        assert dialog._placement(Screen()) == ((0, 0, 1920, 1080), (0, 0, 1920, 1080))
    finally:
        dialog._where = None
