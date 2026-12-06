"""Small Tk dialogs for the KiCad actions (IPC plugins run outside KiCad, so no wx).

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


def _center(window) -> None:
    """Place the window in the middle of the screen. Tk's stock message boxes sit relative to
    their (hidden) parent at the top left corner, half off screen on macOS, so Topo draws its own."""
    window.update_idletasks()
    width, height = window.winfo_reqwidth(), window.winfo_reqheight()
    x = max(0, (window.winfo_screenwidth() - width) // 2)
    y = max(0, (window.winfo_screenheight() - height) // 3)
    window.geometry(f"+{x}+{y}")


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
    _center(root)
    root.deiconify()
    _activate_app()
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
    """A short message near the bottom of the screen that fades by itself (KiCad's API can't
    write to its status bar). With details, it stays longer and a click opens them."""
    print(text)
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
    root.geometry(f"+{(root.winfo_screenwidth() - width) // 2}+{root.winfo_screenheight() - height - 110}")
    root.deiconify()
    root.after(int(seconds * 1000), fade)
    root.mainloop()
    if clicked["value"]:
        show(title, details)


def ask_yes_no(title: str, text: str) -> bool:
    """False when there is no Tk (the safe answer)."""
    print(text)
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
