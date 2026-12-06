# Topo

Layout topology planning for KiCad 10 boards. Topo is an IPC API plugin: it runs
beside KiCad and talks to the open board through `kicad-python`.

## Layout

```
kicad_plugin/   the KiCad action: plugin.json, launch.py, requirements.txt, icons
topo/           the plugin's code (launch.py calls topo.launcher.launch)
tools/          build_package.py (PCM zip), install_kicad_plugin.py (dev install),
                make_icons.py (redraws kicad_plugin/icon_64.png and kicad_plugin/icons/)
tests/          pytest
```

## Commands (PCB editor toolbar)

- **Topo: Assign group**: put the selected footprints in a topo group (their `Topo` field).
- **Topo: Assign net group**: put the nets of the selected items in a topo net group (`Topo/topo-nets.json`).
- **Topo: Export to topo board**: write `Topo/<board>-topo.kicad_pcb`, or update it (keeps
  the topo placement and routing). If the topo board is open in KiCad, it is saved first
  and reloaded afterwards (or closed and reopened when its net classes change); otherwise it
  opens in a new PCB editor. Each topo net has its own color.
- **Topo: Import from topo board**: move the groups to match the topo board (saved first if
  it is open), copy its
  outline, and draw its routing on guide layers. One Ctrl+Z undoes it.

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
