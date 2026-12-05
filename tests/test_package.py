"""The KiCad package (tools/build_package.py) carries everything the action needs."""
import importlib.util
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _tool(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_package_layout_and_metadata(tmp_path):
    archive = zipfile.ZipFile(_tool("build_package").build(tmp_path))
    names = set(archive.namelist())
    assert {"metadata.json", "resources/icon.png", "plugins/plugin.json", "plugins/launch.py",
            "plugins/requirements.txt", "plugins/icons/export_24.png", "plugins/icons/import_48.png"} <= names
    for path in (ROOT / "topo").rglob("*.py"):
        if "__pycache__" not in path.parts:
            assert f"plugins/{path.relative_to(ROOT).as_posix()}" in names
    assert not any("__pycache__" in name or name.endswith(".pyc") for name in names)
    metadata = json.loads(archive.read("metadata.json"))
    plugin = json.loads(archive.read("plugins/plugin.json"))
    assert metadata["identifier"] == plugin["identifier"]
    assert metadata["name"] == plugin["name"]
    assert metadata["versions"][0]["runtime"] == "ipc"
    assert metadata["versions"][0]["version"] == _tool("build_package").version()


def test_build_is_reproducible(tmp_path):
    builder = _tool("build_package")
    first = builder.build(tmp_path / "a").read_bytes()
    assert builder.build(tmp_path / "b").read_bytes() == first


def test_actions_are_packaged(tmp_path):
    plugin = json.loads((ROOT / "kicad_plugin" / "plugin.json").read_text(encoding="utf-8"))
    names = zipfile.ZipFile(_tool("build_package").build(tmp_path)).namelist()
    for action in plugin["actions"]:
        assert (ROOT / "kicad_plugin" / action["entrypoint"]).is_file()
        assert f"plugins/{action['entrypoint']}" in names
        for icon in action["icons-light"] + action["icons-dark"]:
            assert (ROOT / "kicad_plugin" / icon).is_file()
            assert f"plugins/{icon}" in names
    icons = [tuple(a["icons-light"]) for a in plugin["actions"]]
    assert len(set(icons)) == len(icons), "each action has its own icon"


def test_installed_action_finds_its_bundled_code(tmp_path):
    """Unpacked as KiCad installs it, launch.py imports topo from beside itself
    (not from this checkout) and passes that folder as the root."""
    zipfile.ZipFile(_tool("build_package").build(tmp_path)).extractall(tmp_path / "installed")
    plugins = tmp_path / "installed" / "plugins"
    probe = ("import runpy, topo.launcher as launcher\n"
             "launcher.launch = lambda root, command: print(root, launcher.__file__, command, sep=chr(10)) or 0\n"
             "try:\n"
             f"    runpy.run_path({str(plugins / 'assign_group.py')!r})\n"
             "except SystemExit:\n"
             "    pass\n")
    result = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True,
                            cwd=plugins, env={**os.environ, "PYTHONPATH": str(plugins)})
    root, module, command = result.stdout.splitlines()
    assert command == "assign_group"
    assert Path(root) == plugins, result.stderr
    assert plugins in Path(module).parents, result.stderr


def test_dev_install_points_at_checkout(tmp_path):
    installer = _tool("install_kicad_plugin")
    stale = tmp_path / "topo" / "build_topo.py"
    installer.install(tmp_path / "topo")
    stale.write_text("old entry point")
    destination = installer.install(tmp_path / "topo")
    assert not stale.exists()
    assert (destination / "icons" / "export_24.png").is_file()
    assert json.loads((destination / "checkout.json").read_text())["root"] == str(ROOT)
    assert (destination / "plugin.json").is_file()
