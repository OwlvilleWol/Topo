"""Build the KiCad package: one zip with the KiCad action and the topo package, installed
through KiCad's Plugin and Content Manager (Install from File...).

    python tools/build_package.py            # writes dist/topo-<version>.zip

The zip follows KiCad's PCM layout: metadata.json, resources/icon.png, and the plugin
itself in plugins/ (plugin.json at its top, so KiCad finds the action there). The
version comes from pyproject.toml, the name and identifier from kicad_plugin/plugin.json.
"""
from __future__ import annotations

import argparse
import json
import re
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AUTHOR = "Imre Biro"
CONTACT = "imre.biro@micrathenem.com"
HOMEPAGE = "https://github.com/OwlvilleWol/Topo"
LICENSE = "MIT"  # a PCM schema license id; keep it in step with the LICENSE file
TIMESTAMP = (2026, 1, 1, 0, 0, 0)  # fixed: the same sources give the same zip
ACTION_FILES = ("plugin.json", "requirements.txt")


def action_files() -> list:
    """The manifest, every entry script in kicad_plugin/ and the action icons (icons/)."""
    scripts = sorted(path.name for path in (ROOT / "kicad_plugin").glob("*.py"))
    icons = sorted(f"icons/{path.name}" for path in (ROOT / "kicad_plugin" / "icons").glob("*.png"))
    return list(ACTION_FILES) + scripts + icons


def version() -> str:
    """pyproject.toml's version (read with a pattern: tomllib needs Python 3.11)."""
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    return re.search(r'^version = "([^"]+)"', text, re.MULTILINE)[1]


def plugin_files() -> dict[str, Path]:
    """Archive path under plugins/ -> source file."""
    files = {name: ROOT / "kicad_plugin" / name for name in action_files()}
    if (ROOT / "LICENSE").is_file():
        files["LICENSE"] = ROOT / "LICENSE"
    for path in sorted((ROOT / "topo").rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc":
            files[path.relative_to(ROOT).as_posix()] = path
    return files


def metadata(plugin: dict) -> dict:
    """PCM metadata (schema v2). download_* fields belong only in a repository's copy."""
    return {
        "$schema": "https://go.kicad.org/pcm/schemas/v2",
        "name": plugin["name"],
        "description": plugin["description"],
        "description_full": (  # write this yourself (KiCad's tool-generated content policy)
            "Topo helps plan the layout topology of a KiCad board.\n\n"
            "Requirements:\n"
            "- KiCad 10\n"
            "- Preferences > Plugins: Enable KiCad API"),
        "identifier": plugin["identifier"],
        "type": "plugin",
        "author": {"name": AUTHOR, "contact": {"email": CONTACT, "web": HOMEPAGE}},
        "license": LICENSE,
        "resources": {"Homepage": HOMEPAGE},
        "tags": ["layout", "topology", "planning"],
        "versions": [{
            "version": version(),
            "status": "development",
            "kicad_version": "10.0",
            "runtime": "ipc",
            "platforms": ["windows", "linux", "macos"],
        }],
    }


def build(output_dir: Path) -> Path:
    plugin = json.loads((ROOT / "kicad_plugin" / "plugin.json").read_text(encoding="utf-8"))
    output_dir.mkdir(parents=True, exist_ok=True)
    target = output_dir / f"topo-{version()}.zip"
    entries = {"metadata.json": json.dumps(metadata(plugin), indent=2).encode("utf-8"),
               "resources/icon.png": (ROOT / "kicad_plugin" / "icon_64.png").read_bytes()}
    entries.update({f"plugins/{name}": path.read_bytes() for name, path in plugin_files().items()})
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(entries):
            info = zipfile.ZipInfo(name, TIMESTAMP)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, entries[name])
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output-dir", type=Path, default=ROOT / "dist")
    print(build(parser.parse_args().output_dir))
