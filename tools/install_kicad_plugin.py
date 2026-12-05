"""Development install: copy the small KiCad action into KiCad's plugin folder and point
it at this checkout, so edits to topo/ take effect without rebuilding the package.

    python tools/install_kicad_plugin.py              # KiCad 10's default plugin folder
    python tools/install_kicad_plugin.py <folder>     # somewhere else

Remove the installed folder before installing the PCM zip, or KiCad loads both.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ACTION_FILES = ("plugin.json", "requirements.txt")


def action_files() -> list:
    """The manifest, every entry script in kicad_plugin/ and the action icons (icons/)."""
    scripts = sorted(path.name for path in (ROOT / "kicad_plugin").glob("*.py"))
    icons = sorted(f"icons/{path.name}" for path in (ROOT / "kicad_plugin" / "icons").glob("*.png"))
    return list(ACTION_FILES) + scripts + icons


def identifier() -> str:
    return json.loads((ROOT / "kicad_plugin" / "plugin.json").read_text(encoding="utf-8"))["identifier"]


def default_destination(kicad_version: str = "10.0") -> Path:
    if sys.platform.startswith("linux"):
        base = Path.home() / ".local" / "share" / "kicad" / kicad_version
    else:  # macOS and Windows keep it under Documents
        base = Path.home() / "Documents" / "KiCad" / kicad_version
    return base / "plugins" / "topo"


def install(destination: Path) -> Path:
    destination = Path(destination)
    manifest = destination / "plugin.json"
    if destination.exists() and (not manifest.is_file() or
            json.loads(manifest.read_text(encoding="utf-8"))["identifier"] != identifier()):
        raise RuntimeError(f"{destination} exists and is not the Topo plugin")
    destination.mkdir(parents=True, exist_ok=True)
    wanted = set(action_files())
    for stale in [*destination.glob("*.py"), *destination.glob("*.png"), *destination.glob("icons/*.png")]:
        if stale.relative_to(destination).as_posix() not in wanted:   # renamed or removed since
            stale.unlink()
    for name in wanted:
        (destination / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / "kicad_plugin" / name, destination / name)
    (destination / "checkout.json").write_text(json.dumps({"root": str(ROOT)}), encoding="utf-8")
    return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("destination", type=Path, nargs="?", default=None)
    args = parser.parse_args()
    print(install(args.destination or default_destination()))
