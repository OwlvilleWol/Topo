"""Small Tk dialogs for the KiCad actions (IPC plugins run outside KiCad, so no wx).

KiCad's own Python on macOS and Windows includes Tk; on Linux the plugin runs on the
system Python, which may need the python3-tk package. Without Tk, messages go to stdout
and prompts are refused.
"""
from __future__ import annotations

try:
    import tkinter as tk
    from tkinter import messagebox, ttk
except ImportError:  # pragma: no cover - depends on the interpreter
    tk = None


def available() -> bool:
    return tk is not None


def _root():
    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)  # launched from KiCad, so it would open behind it
    return root


def show(title: str, text: str, error: bool = False) -> None:
    print(text)
    if tk is None:
        return
    root = _root()
    try:
        (messagebox.showerror if error else messagebox.showinfo)(title, text, parent=root)
    finally:
        root.destroy()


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
    root.deiconify()
    root.lift()
    root.after(50, lambda: (root.focus_force(), box.focus_set(), box.select_range(0, "end")))
    root.mainloop()
    return result["value"]
