# Topo

Layout topology planning for KiCad 10 boards. Topo is an IPC API plugin: it runs
beside KiCad and talks to the open board through `kicad-python`.

## Layout

```
kicad_plugin/   the KiCad action: plugin.json, launch.py, requirements.txt, icons
topo/           the plugin's code (launch.py calls topo.launcher.launch)
tools/          build_package.py (PCM zip), install_kicad_plugin.py (dev install)
tests/          pytest
```

## Build the package

```sh
python3 tools/build_package.py        # -> dist/topo-<version>.zip
```

In KiCad: **Plugin and Content Manager > Install from File...**, pick the zip.
KiCad creates the plugin's Python environment and installs `requirements.txt` itself.
Enable **Preferences > Plugins > Enable KiCad API** first.

The version comes from `pyproject.toml`; the name and identifier from
`kicad_plugin/plugin.json`. The same sources always give a byte-identical zip.

## Development install

```sh
python3 tools/install_kicad_plugin.py   # ~/Documents/KiCad/10.0/plugins/topo (macOS/Windows)
```

This copies only the small action and writes `checkout.json` pointing at this
folder, so edits to `topo/` take effect on the next run without rebuilding.
Remove that folder before installing the zip, or KiCad loads both.

## Tests

```sh
python3 -m venv .venv && .venv/bin/pip install -e ".[test]"
.venv/bin/python -m pytest -q
```
