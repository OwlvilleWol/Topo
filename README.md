
Hello human people. This readme below (as well as the code) was written by Claude and it is a bit... Claudish. It has the information so it will do for now. Watch the embedded videos.
Cheers, 
  a human person


# Topo

Plan the layout topology of a KiCad 10 board before you route it.

Topo turns each functional block of your board (a regulator with its parts, the MCU and its
decoupling, a connector) into a single footprint on a separate *topo board*, and each bus
or power rail into one net, drawn as wide as the real routing will be. On the topo board
you arrange the blocks and sketch the rails and buses as single thick traces. Topo then
moves the real parts to match, as one undo step, and draws your sketch on guide layers to
route along. Both boards stay in sync both ways: change the board, export again; change
the plan, import again.

Topo is an IPC API plugin: it runs beside KiCad and talks to the open boards through
`kicad-python`.

## Requirements

- KiCad 10 with **Preferences > Plugins > Enable KiCad API** turned on.
- macOS, Windows or Linux. On Linux the plugin runs on the system Python, which may need
  the `python3-tk` package for Topo's dialogs.

## Install

Build the plugin package from this repository. It needs Python 3.9 or newer, with no other
packages:

```sh
git clone https://github.com/OwlvilleWol/Topo.git     # or Code > Download ZIP, and unpack it
cd Topo
python3 tools/build_package.py                        # -> dist/topo-<version>.zip
```

Then in KiCad open **Plugin and Content Manager > Install from File...** and pick
`dist/topo-<version>.zip`. KiCad creates the plugin's Python environment itself. The four
Topo buttons appear in the PCB editor's toolbar (restart KiCad if they don't).

## Workflow

### 1. Start from a fresh layout

Update the PCB from the schematic as usual. The parts land packed together in KiCad's
default order.

https://github.com/user-attachments/assets/f58807a3-86b3-49f6-8436-9114011cc0c1

### 2. Arrange each functional block

Place the parts of each block (a regulator, the MCU and its decoupling, a connector and its
protection) roughly the way they belong together. Their exact positions inside the block
are yours to finish later; Topo moves each block as a rigid whole.

https://github.com/user-attachments/assets/96bde0ca-e326-42ac-ad1c-ac11a68f2d9f

### 3. Make the blocks topo groups

Select a block's footprints and click **Topo: Assign group** (chip icon), then name the
group. Topo stores the group in each footprint's `Topo` field, so it is visible in the
footprint properties and travels with the design. Component classes named `Topo_*` work
too.
[

https://github.com/user-attachments/assets/619771fa-66f6-4321-af03-22ebd0837f28


### 4. Make the rails and buses topo nets

Select a pad, track or via on each net that belongs together (a power rail, a data bus)
and click **Topo: Assign net group** (routing icon), then name the net group. Topo keeps these in
`Topo/topo-nets.json`. Net classes named `Topo_*` work too.

https://github.com/user-attachments/assets/e6ec0cc3-da31-4b74-9995-cd5b8f0fe23a


### 5. Export the topo board

Click **Topo: Export to topo board**. Topo writes `Topo/<board>-topo.kicad_pcb` next to
your board and opens it in a new PCB editor:

- each group is one footprint, with its pads, its outline and its courtyard;
- each topo net is one net, as wide as its member nets side by side, in its own color;
- everything else (other parts, existing routing and zones) shows as obstacles on a user
  layer, and the board outline is copied.


https://github.com/user-attachments/assets/f431b4a9-8667-4ce3-a7f8-3f900c5ddd70


### 6. Plan on the topo board

On the topo board, move and rotate the group footprints and route the topo nets as single
traces, on any copper layer. Then save it.

https://github.com/user-attachments/assets/51298e8f-1733-4320-9a5b-44ac7c1695bd

### 7. Import the plan

Go back to your board and click **Topo: Import from topo board**:

- each group's parts, tracks, vias and zones move to match its topo footprint;
- the topo routing is drawn on user layers (one per copper layer, `User.3` and up) as a
  guide for the real routing;
- an outline you changed on the topo board is copied back.

One Ctrl+Z undoes all of it.


https://github.com/user-attachments/assets/370a663a-7710-4700-8fcb-b9f780f05af5


### Keep going

Export again whenever the board changes: Topo updates the topo board and keeps your topo
placement and routing, and backs up the previous files in `Topo/backups/`. If the topo
board is open, Topo saves it first and reloads it. A group moved in one board and not the
other follows the move; a group moved in both is reported rather than guessed.

## Commands

| Button | What it does |
|---|---|
| **Topo: Assign group** | Puts the selected footprints in a topo group (their `Topo` field). |
| **Topo: Assign net group** | Puts the nets of the selected items in a topo net group (`Topo/topo-nets.json`). |
| **Topo: Export to topo board** | Writes or updates `Topo/<board>-topo.kicad_pcb` and shows it. |
| **Topo: Import from topo board** | Moves the groups to match the topo board, copies its outline and draws its routing as guides. |

## Files

Topo keeps everything in a `Topo/` folder next to your board: the topo board and its
project, `topo-state.json` (where everything was at the last sync), `topo-nets.json`,
`topo.log` (every command's full report) and `backups/`. Commit the folder with your design
if you want to keep the plan.

## Limitations

- Flipping a topo footprint to the back is not supported yet.
- Never run *Update PCB from Schematic* on the topo board: it has no schematic.

## Development

### Layout

```
kicad_plugin/   the KiCad action: plugin.json, launch.py, requirements.txt, icons
topo/           the plugin's code (launch.py calls topo.launcher.launch)
tools/          build_package.py (PCM zip), install_kicad_plugin.py (dev install),
                make_icons.py (redraws kicad_plugin/icon_64.png and kicad_plugin/icons/)
tests/          pytest
```

### Build the package

```sh
python3 tools/build_package.py        # -> dist/topo-<version>.zip
```

In KiCad: **Plugin and Content Manager > Install from File...**, pick the zip.
KiCad creates the plugin's Python environment and installs `requirements.txt` itself.
Enable **Preferences > Plugins > Enable KiCad API** first.

The version comes from `pyproject.toml`; the name and identifier from
`kicad_plugin/plugin.json`. The same sources always give a byte-identical zip.

### Development install

```sh
python3 tools/install_kicad_plugin.py   # ~/Documents/KiCad/10.0/plugins/topo (macOS/Windows)
```

This copies only the small action and writes `checkout.json` pointing at this
folder, so edits to `topo/` take effect on the next run without rebuilding.
Remove that folder before installing the zip, or KiCad loads both.

### Tests

```sh
python3 -m venv .venv && .venv/bin/pip install -e ".[test]"
.venv/bin/python -m pytest -q
```

## License

MIT, see [LICENSE](LICENSE).
