"""Small dialogs for the KiCad actions (IPC plugins run outside KiCad, so no wx).

On macOS they are native AppKit windows (macdialog.js, run by osascript), because KiCad's Tk
loses mouse clicks there; Tk is the fallback, and what Windows and Linux use.

KiCad's own Python on macOS and Windows includes Tk; on Linux the plugin runs on the
system Python, which may need the python3-tk package. Without Tk, messages go to stdout
and prompts are refused.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def _point_tcl_at_its_library() -> None:
    """KiCad runs the plugin in a virtual environment made from its bundled Python, and
    there Tcl only searches its build-time path and the venv, not KiCad.app, so Tk fails
    with "Can't find a usable init.tcl". The libraries sit beside _tkinter's lib folder."""
    try:
        import _tkinter
    except ImportError:
        return
    candidates = [Path(_tkinter.__file__).resolve().parents[2], Path(sys.base_prefix) / "lib"]
    for variable, folder in (("TCL_LIBRARY", "tcl8.6"), ("TK_LIBRARY", "tk8.6")):
        if os.environ.get(variable):
            continue
        for lib in candidates:
            if (lib / folder).is_dir():
                os.environ[variable] = str(lib / folder)
                break


_point_tcl_at_its_library()

try:
    import tkinter as tk
    from tkinter import ttk
except ImportError:  # pragma: no cover - depends on the interpreter
    tk = None


def available() -> bool:
    return tk is not None


def _root():
    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)  # launched from KiCad, so it would open behind it
    return root


# --- where to show: over the KiCad window the action came from, on its display ---------------
# Tk only knows the main screen's size, so with several displays its windows would always open
# on the main one. Rectangles are (left, top, width, height) in screen points, measured from the
# main display's top left corner, y down: what macOS's window server and Tk's geometry both use.

_where: tuple | None = None     # (window, display) of the editor the action came from; () if unknown


def _mac_front_window() -> tuple | None:
    """The frontmost normal window of another process (the KiCad editor that started the
    plugin) and the display it is mostly on. Reading window bounds needs no permission."""
    import ctypes

    class Rect(ctypes.Structure):
        _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double),
                    ("w", ctypes.c_double), ("h", ctypes.c_double)]

    class Point(ctypes.Structure):
        _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]

    cg = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
    cf = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    cg.CGWindowListCopyWindowInfo.restype = ctypes.c_void_p
    cg.CGWindowListCopyWindowInfo.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
    cg.CGRectMakeWithDictionaryRepresentation.argtypes = [ctypes.c_void_p, ctypes.POINTER(Rect)]
    cg.CGGetDisplaysWithPoint.argtypes = [Point, ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32),
                                          ctypes.POINTER(ctypes.c_uint32)]
    cg.CGDisplayBounds.restype = Rect
    cg.CGDisplayBounds.argtypes = [ctypes.c_uint32]
    cf.CFArrayGetCount.restype = ctypes.c_long
    cf.CFArrayGetCount.argtypes = [ctypes.c_void_p]
    cf.CFArrayGetValueAtIndex.restype = ctypes.c_void_p
    cf.CFArrayGetValueAtIndex.argtypes = [ctypes.c_void_p, ctypes.c_long]
    cf.CFDictionaryGetValue.restype = ctypes.c_void_p
    cf.CFDictionaryGetValue.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    cf.CFNumberGetValue.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
    cf.CFRelease.argtypes = [ctypes.c_void_p]
    key = lambda name: ctypes.c_void_p.in_dll(cg, name).value

    def number(item, name):
        value, ref = ctypes.c_int64(), cf.CFDictionaryGetValue(item, key(name))
        return value.value if ref and cf.CFNumberGetValue(ref, 4, ctypes.byref(value)) else None  # SInt64

    windows = cg.CGWindowListCopyWindowInfo(1 | 16, 0)   # on screen only, no desktop; front first
    if not windows:
        return None
    try:
        for i in range(cf.CFArrayGetCount(windows)):
            item = cf.CFArrayGetValueAtIndex(windows, i)
            if number(item, "kCGWindowLayer") != 0 or number(item, "kCGWindowOwnerPID") == os.getpid():
                continue
            bounds, rect = cf.CFDictionaryGetValue(item, key("kCGWindowBounds")), Rect()
            if not bounds or not cg.CGRectMakeWithDictionaryRepresentation(bounds, ctypes.byref(rect)):
                continue
            if rect.w < 200 or rect.h < 150:     # a palette or a tooltip, not an editor
                continue
            display, count = ctypes.c_uint32(), ctypes.c_uint32()
            middle = Point(rect.x + rect.w / 2, rect.y + rect.h / 2)
            if cg.CGGetDisplaysWithPoint(middle, 1, ctypes.byref(display), ctypes.byref(count)) or not count.value:
                return None
            screen = cg.CGDisplayBounds(display.value)
            return (rect.x, rect.y, rect.w, rect.h), (screen.x, screen.y, screen.w, screen.h)
    finally:
        cf.CFRelease(windows)
    return None


def _windows_front_window() -> tuple | None:
    """The foreground window (KiCad's, when it started the plugin) and its monitor's work area."""
    import ctypes
    from ctypes import wintypes

    class MonitorInfo(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                    ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.MonitorFromWindow.restype = wintypes.HANDLE
    user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    window, rect = user32.GetForegroundWindow(), wintypes.RECT()
    if not window or not user32.GetWindowRect(window, ctypes.byref(rect)):
        return None
    info = MonitorInfo(cbSize=ctypes.sizeof(MonitorInfo))
    if not user32.GetMonitorInfoW(user32.MonitorFromWindow(window, 2), ctypes.byref(info)):  # nearest
        return None
    work = info.rcWork
    return ((rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top),
            (work.left, work.top, work.right - work.left, work.bottom - work.top))


def remember_placement() -> None:
    """Note the KiCad window the action came from, before the action can open or raise
    another one (an export may open the topo board in a new editor). Topo's windows for the
    rest of the action show over it."""
    global _where
    if _where is not None:
        return
    try:
        _where = (_mac_front_window() if sys.platform == "darwin"
                  else _windows_front_window() if sys.platform == "win32" else None) or ()
    except Exception:       # never let this stop the action; worst case is the main screen
        _where = ()


def _placement(window) -> tuple:
    """(the KiCad window, its display) to place Topo's windows on, or the main screen."""
    remember_placement()
    screen = (0, 0, window.winfo_screenwidth(), window.winfo_screenheight())
    return _where or (screen, screen)


def _fit(x: float, y: float, width: int, height: int, display: tuple) -> str:
    """Tk geometry for a width x height window at (x, y), kept on the display."""
    left, top, display_width, display_height = display
    x = min(max(x, left), left + display_width - width)
    y = min(max(y, top), top + display_height - height)
    return f"+{round(x)}+{round(y)}"


def _center(window) -> None:
    """Place the window over the middle of the KiCad window, a third of the way down. Tk's stock
    message boxes sit relative to their (hidden) parent at the top left corner, half off screen
    on macOS, so Topo draws its own."""
    window.update_idletasks()
    width, height = window.winfo_reqwidth(), window.winfo_reqheight()
    (left, top, area_width, area_height), display = _placement(window)
    window.geometry(_fit(left + (area_width - width) / 2, top + (area_height - height) / 3,
                         width, height, display))


# --- macOS: native windows ---------------------------------------------------------------------
# KiCad's Tk (8.6.12) loses most mouse clicks on recent macOS (keys still work), so on macOS
# Topo's windows are AppKit's, drawn by macdialog.js through osascript. Tk stays as the fallback.

OSASCRIPT = Path("/usr/bin/osascript")


def _native(request: dict) -> dict | None:
    """Show a window with macdialog.js and return its answer; None if that isn't possible."""
    if sys.platform != "darwin" or not OSASCRIPT.exists() or os.environ.get("TOPO_TK"):
        return None
    import json

    remember_placement()
    if _where:
        request = {**request, "window": _where[0], "display": _where[1]}
    script = Path(__file__).with_name("macdialog.js")
    try:
        done = subprocess.run([str(OSASCRIPT), "-l", "JavaScript", str(script), json.dumps(request)],
                              capture_output=True, text=True)
    except OSError as problem:
        print(f"Topo could not open its macOS window: {problem}")
        return None
    try:
        answer = json.loads(done.stdout)
        if "button" in answer:
            answer["button"] = int(answer["button"])     # the bridge may hand it back as text
        return answer
    except (ValueError, TypeError):
        print(f"Topo could not open its macOS window: {done.stderr.strip()}")
        return None


def _activate_app() -> None:
    """Make this process the active app on macOS. KiCad starts the plugin as a background
    process, so its window shows on top but inactive, and the first click on a button only
    activates it. AppKit is already loaded by Tk; it is called through the Objective-C
    runtime, so no extra package is needed."""
    if sys.platform != "darwin":
        return
    try:
        import ctypes
        import ctypes.util

        objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc"))
        objc.objc_getClass.restype = ctypes.c_void_p
        objc.objc_getClass.argtypes = [ctypes.c_char_p]
        objc.sel_registerName.restype = ctypes.c_void_p
        objc.sel_registerName.argtypes = [ctypes.c_char_p]
        send = ctypes.cast(objc.objc_msgSend, ctypes.c_void_p).value   # typed per call (arm64)
        get = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(send)
        activate = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_bool)(send)
        app = get(objc.objc_getClass(b"NSApplication"), objc.sel_registerName(b"sharedApplication"))
        if app:
            activate(app, objc.sel_registerName(b"activateIgnoringOtherApps:"), True)
    except Exception:       # never let this stop the dialog; worst case is the extra click
        pass


def _run(root, focus) -> None:
    """Show the window and wait. On macOS the app is made active before the window appears:
    a window that appears first and is activated after takes keys at once, but KiCad's Tk
    (8.6.12) ignores most mouse clicks in it, and in its drop-down lists, until its title bar
    is clicked."""
    _center(root)
    _activate_app()
    root.update()
    root.deiconify()
    root.lift()
    root.after(50, lambda: (root.focus_force(), focus.focus_set()))
    root.mainloop()


def _message(root, title: str, text: str, error: bool, buttons) -> str | None:
    """A centered window with the text (selectable, scrolling when long) and the buttons
    [(label, value)], the last one the default. Returns the value clicked, None if closed."""
    result = {"value": None}
    root.title(title)
    frame = ttk.Frame(root, padding=14)
    frame.grid(sticky="nsew")
    root.columnconfigure(0, weight=1)
    root.rowconfigure(0, weight=1)
    lines = text.splitlines() or [""]
    heading = "Topo hit a problem" if error else "Topo"
    ttk.Label(frame, text=heading, font=("TkDefaultFont", 13, "bold")).grid(row=0, column=0, columnspan=2, sticky="w")
    box = tk.Text(frame, wrap="word", width=min(100, max(50, max(len(l) for l in lines))),
                  height=min(24, max(3, sum(1 + len(l) // 100 for l in lines))),
                  relief="flat", highlightthickness=0, padx=4, pady=4)
    box.insert("1.0", text)
    box.configure(state="disabled")   # read-only, still selectable for copying
    box.grid(row=1, column=0, sticky="nsew", pady=(8, 0))
    scroll = ttk.Scrollbar(frame, command=box.yview)
    box.configure(yscrollcommand=scroll.set)
    if int(box.cget("height")) >= 24:
        scroll.grid(row=1, column=1, sticky="ns", pady=(8, 0))
    frame.columnconfigure(0, weight=1)
    frame.rowconfigure(1, weight=1)
    row = ttk.Frame(frame)
    row.grid(row=2, column=0, columnspan=2, sticky="e", pady=(12, 0))

    def choose(value):
        result["value"] = value
        root.destroy()

    last = None
    for label, value in buttons:
        last = ttk.Button(row, text=label, command=lambda v=value: choose(v))
        last.pack(side="left", padx=(6, 0))
    last.configure(default="active")
    default = buttons[-1][1]
    root.bind("<Return>", lambda *_: choose(default))
    root.bind("<Escape>", lambda *_: choose(buttons[0][1] if len(buttons) > 1 else default))
    root.protocol("WM_DELETE_WINDOW", lambda: choose(None))
    _run(root, last)
    return result["value"]


def show(title: str, text: str, error: bool = False) -> None:
    print(text)
    if _native({"kind": "message", "heading": "Topo hit a problem" if error else "Topo", "text": text,
                "buttons": ["OK"], "error": error}) is not None:
        return
    if tk is not None:
        try:
            root = _root()
        except tk.TclError as problem:
            text = f"{text}\n\n(Topo could not open its own window: {problem})"
        else:
            _message(root, title, text, error, [("OK", True)])
            return
    _native_alert(title, text, error)


def notify(title: str, text: str, details: str = "", seconds: float = 3.0) -> None:
    """A short message near the bottom of the KiCad window that fades by itself (KiCad's API can't
    write to its status bar). With details, it stays longer and a click opens them."""
    print(text)
    answer = _native({"kind": "toast", "text": text, "details": bool(details),
                      "seconds": max(seconds, 7.0) if details else seconds})
    if answer is not None:
        if answer.get("clicked") and details:
            show(title, details)
        return
    if tk is None:
        return
    try:
        root = _root()
    except tk.TclError:
        _native_alert(title, text + (f"\n\n{details}" if details else ""), False)
        return
    clicked = {"value": False}
    root.overrideredirect(True)
    background, foreground = "#2d2d2d", "#ffffff"
    frame = tk.Frame(root, bg=background, padx=18, pady=12, highlightthickness=1, highlightbackground="#555555")
    frame.pack()
    widgets = [frame, tk.Label(frame, text=text, bg=background, fg=foreground, font=("TkDefaultFont", 14),
                               wraplength=700, justify="left")]
    widgets[-1].pack(anchor="w")
    if details:
        widgets.append(tk.Label(frame, text="Click for details", bg=background, fg="#8ab4f8",
                                font=("TkDefaultFont", 11)))
        widgets[-1].pack(anchor="w", pady=(4, 0))
        seconds = max(seconds, 7.0)

    def close(*_):
        root.destroy()

    def click(*_):
        clicked["value"] = bool(details)
        root.destroy()

    for widget in widgets:
        widget.bind("<Button-1>", click)
    if details:     # activate when the pointer comes over it, so the first click counts
        frame.bind("<Enter>", lambda *_: _activate_app())

    def fade(alpha=1.0):
        if alpha <= 0.05:
            close()
            return
        root.attributes("-alpha", alpha)
        root.after(40, fade, alpha - 0.08)

    root.update_idletasks()
    width, height = root.winfo_reqwidth(), root.winfo_reqheight()
    (left, top, area_width, area_height), display = _placement(root)
    root.geometry(_fit(left + (area_width - width) / 2, top + area_height - height - 80, width, height, display))
    root.deiconify()
    root.after(int(seconds * 1000), fade)
    root.mainloop()
    if clicked["value"]:
        show(title, details)


def ask_yes_no(title: str, text: str) -> bool:
    """False when there is no Tk (the safe answer)."""
    print(text)
    answer = _native({"kind": "message", "heading": "Topo", "text": text, "buttons": ["Yes", "No"], "error": False})
    if answer is not None:
        return answer.get("button") == 0
    if tk is None:
        return False
    return _message(_root(), title, text, False, [("No", False), ("Yes", True)]) is True


def _native_alert(title: str, text: str, error: bool) -> None:
    """Last resort, so a report never disappears silently (macOS only for now)."""
    if sys.platform != "darwin":
        return
    quote = lambda s: '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'
    script = (f"display alert {quote(title)} message {quote(text[:2000])}"
              f"{' as critical' if error else ''}")
    subprocess.run(["osascript", "-e", script], check=False, capture_output=True)


def ask_group(title: str, prompt: str, existing: list, current: str = "") -> str | None:
    """A name typed or picked from `existing`; '' to clear; None if cancelled."""
    answer = _native({"kind": "group", "heading": "Topo", "text": prompt, "choices": sorted(existing),
                      "current": current, "hint": "Pick a group or type a new name. Leave empty to remove "
                                                  "from any group.", "buttons": ["OK", "Cancel"], "error": False})
    if answer is not None:
        return (answer.get("text") or "").strip() if answer.get("button") == 0 else None
    if tk is None:
        print("Topo needs Tk for this dialog (on Linux: install python3-tk)")
        return None
    root = _root()
    result = {"value": None}
    root.title(title)
    root.resizable(False, False)
    frame = ttk.Frame(root, padding=14)
    frame.grid()
    ttk.Label(frame, text=prompt, wraplength=340, justify="left").grid(row=0, column=0, columnspan=2, sticky="w")
    choice = tk.StringVar(value=current)
    box = ttk.Combobox(frame, textvariable=choice, values=sorted(existing), width=36)
    box.grid(row=1, column=0, columnspan=2, pady=(8, 2), sticky="we")
    ttk.Label(frame, text="Pick a group or type a new name. Leave empty to remove from any group.",
              foreground="gray", wraplength=340, justify="left").grid(row=2, column=0, columnspan=2, sticky="w")

    def ok(*_):
        result["value"] = choice.get().strip()
        root.destroy()

    def cancel(*_):
        root.destroy()

    ttk.Button(frame, text="Cancel", command=cancel).grid(row=3, column=0, pady=(12, 0), sticky="e")
    ttk.Button(frame, text="OK", command=ok, default="active").grid(row=3, column=1, pady=(12, 0), padx=(6, 0))
    root.bind("<Return>", ok)
    root.bind("<Escape>", cancel)
    root.protocol("WM_DELETE_WINDOW", cancel)
    box.select_range(0, "end")
    _run(root, box)
    return result["value"]
