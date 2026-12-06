# Topo: design plan

Status: draft, 2026-12-05. Target: KiCad 10, IPC API (kicad-python 0.9.x).

## The idea in one paragraph

The user places (and maybe routes) small groups of parts locally in the **source board**,
assigns each finished group a `Topo_*` component class, and assigns the important
groups of nets a `Topo_*` net class. Topo then generates a **topo board**. In it, each group
is one footprint and each topo net class is one net, so the user can arrange the
big picture: where the groups sit, and how the buses run between them. Topo then
syncs back. Each group's parts and local routing move and rotate rigidly to match its
topo footprint, and the topo routing becomes guide graphics on the source board.
Later, changes inside a group in the source board flow back into its topo footprint.

## Terms

| Term | Meaning |
|---|---|
| source board | The real design, `<name>.kicad_pcb`. |
| topo group | All footprints in component class `Topo_<G>`. A footprint belongs to at most one. |
| topo net | All nets in net class `Topo_<N>`. A net belongs to at most one. |
| topo board | `Topo/<name>-topo.kicad_pcb`, generated, with its own `.kicad_pro`. |
| topo footprint | One per topo group in the topo board. |
| owned items | What moves with a group: its footprints plus the tracks, vias, zones and graphics that belong to it (rules below). |
| guides | Topo routing copied onto user layers of the source board, to route the real nets along. |

## What the KiCad 10 API gives us (checked in kicad-python 0.9.3)

What the API settles:

- **Read the live board in full**: `Board.get_as_string()` returns the board as an
  S-expression without saving. Component classes are **not** exposed as API fields, so we
  parse them from this text (`(component_classes (class "Topo_X"))` on each footprint).
- **Net classes**: `get_netclass_for_nets()` gives the effective net class (patterns
  included). `get_items_by_netclass()` exists too.
- **Edit the live board with undo**: `begin_commit()` / `update_items()` / `push_commit()`.
  All of one sync is a single undo step.
- **Create items**: `create_items()` with protobuf objects creates footprints (pads, nets
  and all, including nets the board doesn't have yet) and graphics in the open board.
  `ParseAndCreateItemsFromString` (paste from text) does nothing on KiCad 10.0.6.
- **Pad geometry**: `get_pad_shapes_as_polygons()`, `get_item_bounding_box()`.
- **Layers**: `get_enabled_layers()` / `set_enabled_layers()` (this *deletes* content on
  layers it disables, so we only ever add). `get_layer_name()`, but **no layer rename**.
- **Flip**: `flip_items()` exists (needed if a topo footprint changes sides).

What it does not give us:

- **No open/create document.** The first topo board must be written as a file.
  The user opens it in the standalone PCB Editor, which runs as a separate process with its own API socket.
- An action only talks to the board it was started from (`KICAD_API_SOCKET`).

### Resulting architecture

> Each side edits **its own live board through the API** and reads the **other side's
> saved file**.

- *Export to topo board* (run from the source board): writes the topo board, or, when it
  exists and the user agrees, updates it from the live source board. The update rewrites
  the topo board's file; when the topo board is open, Topo saves it first and reloads it
  afterwards in its editor (see "Reaching the topo board's editor").
- *Import from topo board* (run from the source board): reads the topo board's file (saving
  it first when it is open), moves the source items, copies its outline and writes the
  guides, as one commit.

## Reaching the topo board's editor

The topo board is a project of its own, so it opens in a separate KiCad (a second pcbnew).
Every running KiCad serves the API on its own socket in the same folder (`/tmp/kicad/`:
`api.sock` for the first, `api-<pid>.sock` for the others). `topo/live.py` asks each one
for its open boards and matches the topo board's path. Another KiCad rejects our token, so
the connection sends an empty one, which any KiCad accepts. Dead sockets fail at once.

- Export: `save()` (so unsaved topo edits are kept and backed up), rewrite the file,
  `revert()` (reload from disk). Checked live: 0.02 s and 0.18 s, no dialogs, and an edit
  made only on disk shows up after the reload.
- `revert()` reloads the board but **not the project**: the editor keeps its old net classes
  in memory and writes them back on its next save. `SetNetClasses` can't fix that in
  10.0.6 (it ignores the color and strips the widths, clearance and via sizes), and the
  API has nothing for net class patterns. `common.Control.quit` answers OK but closes
  nothing. So when an update changes the topo project (`settings_key`: each class's widths,
  vias and color, and the patterns), Export saves the board, ends that editor (SIGTERM:
  KiCad writes nothing then; Topo removes its lock files and socket), writes the files and
  opens the board again (0.5 s in all). It only does that for a standalone PCB editor
  (`api-<pid>.sock` whose process is pcbnew), never a KiCad project manager; otherwise it
  asks for the board to be closed. The prompt says beforehand which of the two happens.
- Import: `save()`, so it uses what the topo editor shows.
- Export with no editor on the topo board: start a new one with `get_kicad_binary_path("pcbnew")`
  (on macOS through `open -n -a pcbnew.app`, so it comes to the front), detached from the
  plugin. Checked live: it answers on its socket about 3 s later.
- When the board looks open (a `.lck` file) but no editor answers, Export refuses as before:
  save and close it first. If the reload fails, the summary says to reopen it.

## Shared coordinate frame

The topo board uses the source board's coordinates. The board outline is copied 1:1, and each
topo footprint starts at its group's bounding-box centre with 0° rotation. Its **reference
pose** `P_ref` is stored on the topo footprint (hidden fields) and in the state file.

- **Apply (topo → source)**: `D = P_topo · P_ref⁻¹`, applied to every owned item, then
  `P_ref := P_topo`. Guides need no transform because the frames are the same.
- **Refresh (source → topo)**: footprint contents = `P_ref⁻¹ · (owned items in source)`,
  drawn at the current `P_topo`. Moves in the topo board survive a refresh.
- **Whole group moved in the source** (not just rearranged inside): detected with a
  best-fit rigid transform of the member footprint poses against the last-sync snapshot. A
  small residual means the group moved as a whole, so the topo footprint follows. A large
  residual means the group was rearranged inside, so only its contents are rebuilt.

State lives in `Topo/topo-state.json`: last-sync poses of every topo footprint and every
member footprint, keyed by footprint UUID. If both sides changed the same group since the
last sync, it's a conflict, and Topo reports it instead of guessing.

## Assigning groups

KiCad 10's API can't create or assign component classes, and can't assign nets to net
classes, so Topo keeps its own assignments next to the ones KiCad already has:

| | Topo's own (set by the commands) | Also read from KiCad |
|---|---|---|
| component groups | footprint field `Topo` = bare name (`PSU` → `Topo_PSU`) | `Topo_*` component classes |
| net groups | `Topo/topo-nets.json` (beside the topo board) | `Topo_*` net classes |

If the two sources disagree about a footprint or a net, that's an error. A net in the JSON
that's no longer on the board is a warning (it was renamed or removed).

- **Topo: Assign group** works on the selected footprints. A dialog offers the existing groups
  in a dropdown, or takes a new name. Footprints already in a group are moved, and an empty name
  removes them from any group. The field is written through the API as one undoable commit.
- **Topo: Assign net group** works on the selected pads, tracks, vias and zones. Their nets go to the
  chosen group the same way, in `topo-nets.json`.
- Dialogs use Tk, which KiCad's Python includes on macOS and Windows. On Linux, the plugin needs the
  system's `python3-tk` package. On macOS they are native AppKit windows instead (`topo/macdialog.js`,
  run by `osascript -l JavaScript`): KiCad 10's Tk 8.6.12 loses most mouse clicks on recent macOS
  (keys still work), and a click test showed no way of opening a Tk window avoids it. `runModal` would
  centre the window on the main display, so the script runs its own event loop to keep it over the
  editor the action came from. Tk remains the fallback, and `TOPO_TK=1` forces it.
- Risk: *Update PCB from Schematic* with "update footprint fields" turned on may drop fields that
  aren't on the symbol. The state file records each member's group by its UUID, so lost fields
  can be restored.
- KiCad 11 adds `Project.set_net_class_assignments`. With it, net groups can become real
  `Topo_*` net classes (visible in KiCad, with colours and widths) and the JSON goes away.

## The topo board

A separate KiCad project in `Topo/`: `<name>-topo.kicad_pro` + `<name>-topo.kicad_pcb`.
Each group gets **one footprint**, embedded in the board (no library), with:

- **Reference** `Topo_<G>`. Hidden fields hold the class name, `P_ref` and the member UUIDs.
- **Courtyard**: the union of the members' courtyards (convex hull in v1) on F/B.CrtYd,
  so courtyard DRC works between groups.
- **Topo-net pads, as they are**: every member pad whose net is in a topo net class is
  copied with its own shape, layers and drill, at its real position. Its net becomes the
  topo net (one net per `Topo_<N>`, named like the class), and its number becomes the
  topo net name. The footprint has `duplicate_pad_numbers_are_jumpers`, so KiCad treats
  all of a topo net's pads in one group as connected. Routing to any one of them
  completes that group's connection, and the ratsnest shows one line per topo net between groups.
  All pads on other nets are left out.
- **Detail** (`Topo.Detail` user layer, non-blocking graphics): the members' other pads,
  silkscreen and fab outlines, and the owned tracks.
- **Obstacles** (`Topo.Obstacles` user layer, non-blocking graphics): the group's vias and
  through holes on nets that aren't topo nets. They show where routing through the group
  is constrained, without DRC treating them as copper.

Also copied: the board outline (Edge.Cuts) and the stackup, so layer names match.
- **Everything outside the groups** goes on `Topo.Obstacles` as plain board graphics,
  never as footprints or copper, so nothing blocks topo routing:
  - footprints in no group (connectors, mounting holes): courtyard, pads and holes;
  - tracks, vias and zones no group owns.
  The topo board is written as a file, so Topo names these user layers itself.
- **Topo net classes** in the topo `.kicad_pro`: one per topo net. Its track width is the
  bus width: each member net's own track width side by side, with the widest member
  clearance between them (`Σw + (n−1)·c`), so a topo trace takes up the space the real
  routing will need; a single 1.5 mm rail stays 1.5 mm. Each member's width is what KiCad
  routes it with: for each value, the highest-priority of its net classes that sets it,
  else Default (`netclasses.effective`; the live API gives the net's class names). Vias are
  the largest member via.
- The board has no schematic. Its connectivity is just the pad nets, and its ratsnest is the
  topo netlist. (*Update PCB from Schematic* must never be run on it; the README will say so.)

## Which items a group owns

1. Its member footprints.
2. Tracks, arcs, vias and zones on **internal nets**: nets whose pads all belong to the group.
3. Items on other nets that lie **entirely inside the group's courtyard hull**, such as
   fanout stubs and vias toward a bus.
4. Board graphics and text inside the hull, but only on non-copper user/fab layers (opt-in).

Items that cross the hull boundary on external nets aren't owned. They're left in place and
reported, because the move will disconnect them. That's expected: the guides show where they have to go.
Board-wide zones (GND planes) are never owned.

## Guides in the source board

Every track, arc and via in the topo board becomes a graphic on the source board's guide
layer for its copper layer, at the topo track width (vias as filled circles on each layer
they span). Since the API can't rename layers, guides go on plain user layers: from User.3
up, skipping layers that hold anything else or that the user renamed (unless the new name
starts with `TopoGuide`). The mapping is kept in `topo-state.json`, so it stays put, and
the report names it; rename the layers in Board Setup once if you like. Topo enables
missing guide layers (that step alone is outside the undo). Each Apply removes only the guides it
drew last time (their UUIDs are in the state) and draws them again.

## Apply topo, step by step

After the commit, if anything moved, Import toggles the global ratsnest twice
(`pcbnew.Control.showRatsnest`). KiCad keeps a local ratsnest flag on every pad, track and
zone, and with the global ratsnest off it draws a line when either end has the flag. Items
updated through the API come back with it on, so the moved nets showed their ratsnest.
Each toggle sets every item's flag to the global state (`BOARD::SetElementVisibility`), so
two leave the user's setting as it was and the flags in line with it. The toggles aren't
undo steps, so one Ctrl+Z still undoes the import.

1. Read the live source board, the saved topo board and `topo-state.json`.
2. Per group, compare the topo footprint's pose with the recorded reference pose (moved in
   the topo board?) and the members' poses with the recorded snapshot (moved in the source?
   Only when they all moved together; if any member stayed put the group was just rearranged).
   - Moved only in the topo board: move by `delta(ref, topo)`.
   - Moved only in the source, or on both sides to different places: kept, and Topo asks
     whether to move them to match the topo board anyway (then `delta(M·ref, topo)`, with M
     the source motion). An undone Apply looks like a source move, so this also redoes it.
3. Items owned by two moving groups stay put (reported). Rectangles turned by angles that
   aren't multiples of 90° stay put (reported).
4. One commit: moves, old guides removed, new guides created. One Ctrl+Z undoes it all.
5. Write the new state: moved groups' reference = their topo pose, snapshot = new poses.

## The outline

The topo board's Edge.Cuts holds copies of the source's own outline, and the outlines drawn
inside source footprints (cut-outs) mirrored as board graphics. The state keeps the UUIDs
of the mirrored ones and a geometry signature of each side's own outline at the last sync.
- Import: changed only in the topo board → the source's board-level Edge.Cuts graphics are
  replaced by the topo board's. Changed on both sides → kept unless the user confirms.
  Changed only in the source → kept. Mirrored cut-outs are never sent back.
- Export update: changed in the topo board (or on both sides) → the topo board's is kept;
  otherwise it is copied from the source again.

## Net colors

Each topo net class gets its own board color (`pcb_color`) from a 20-color palette of
distinct hues (then golden-angle hues), so routing of different topo nets is easy to tell
apart. The Default class keeps the layer colors. Updates keep each net's color, including
one the user picked in Board Setup, and give new nets colors not in use. A new topo board's
`.kicad_prl` shows net colors on the copper (`net_color_mode` 2: in the file 0 is off, 1
ratsnest, 2 all; the API's enum is shifted by one). The first update that brings colors to
an older topo board turns that on too; later updates leave the user's choice alone.

## Export as an update

When the topo board exists, Export asks, then rebuilds from the live source board:
- Rebuilt: each topo footprint's contents (in the group's frame from the state), the
  obstacles around the groups, the layers, the mirrored cut-outs, the topo net classes
  (the rest of the topo `.kicad_pro` is kept).
- Kept: each topo footprint's placement, all tracks, vias and zones, any other graphics,
  text and footprints added in the topo board, its board setup, its outline if edited there.
- A group moved as a whole in the source: its frame moves along (ref' = M·ref), and the topo
  footprint follows unless it was moved in the topo board too (then it stays, reported).
- New groups appear where they are; removed groups are dropped.
- The replaced files are copied to `Topo/backups/<time>/` (the last ten are kept).

## Validation (before every operation)

- A footprint in two `Topo_*` component classes, or a net in two `Topo_*` net classes.
- Empty classes, or topo nets with pads in only one group (nothing to connect).
- A topo footprint flipped to the other side (not supported in v1, reported).
- The topo board open in an editor Topo can't reach (`.lck` without an API answer).

## Live API results (KiCad 10.0.6, kicad-python 0.9.3, 2026-12-05)

Tested from a terminal against a copy of a real six-layer board (reverted afterwards):

| What | Result |
|---|---|
| `board.name` / `project.path` | bare file name / project folder |
| `get_as_string()` | whole board, unsaved edits included (1 MB in well under a second) |
| Add, change, remove a custom footprint field (`Topo`) via `update_items` | works |
| `run_action("common.Interactive.undo")` | undoes exactly one pushed commit |
| Rigid move of 40 footprints and 100 tracks in one commit | 0.07 s, one undo restores all |
| `create_items` with a copied `FootprintInstance` | works; pads keep nets; new net names are created |
| `create_items` with a graphic on `User.1` | works |
| `ParseAndCreateItemsFromString`, even with KiCad's own selection text | **creates nothing** (empty response) |
| User layer names | `User.1`… named by default; no rename API |

Consequences: a live refresh inside an open topo board would have to build topo footprints
as protobuf objects with `create_items` / `remove_items`, not text. Export updates the
closed file instead (below). `kicad-cli` leaves stale `~*.lck` files, so the
"is it open?" check can't rely on a lock file alone.

## Roadmap

0. **Spike in KiCad 10**: partly done, see "Live API results" below. Still open:
   dynamic component classes (Board Setup rules) in `get_as_string()`. (Separate API
   sockets: done, see "Reaching the topo board's editor".) (User layers can't be renamed: see Guides. Tk dialogs work
   once Tcl is pointed at KiCad's bundled library.)
1. **Core**: an S-expression reader/writer (pure Python, no dependencies), a model
   (groups, nets, owned items, rigid transforms), extraction from board text, and
   validation. Unit-tested on fixture boards, with no KiCad needed.
2. **Export to topo board**: write the topo project files from the source board.
3. **Import from topo board**: done (2026-12-05). Rigid moves, the outline and guides into the
   live source board, as one commit. Checked live on a real board: 326 items and 36 guides
   in 0.22 s; a 90° turn puts pads within 1 nm.
4. **Export as an update**: done (2026-12-05), on the topo board's file, with backups; an open
   topo board is saved first and reloaded after.
   Whole-group move detection and conflicts as below. A live refresh inside an open topo
   board is still possible later.
5. Later: flips, helpers to create the classes, concave courtyard hulls.

## Decisions

1. **Pads**: the original topo-net pads, renumbered to the topo net and joined as
   jumpers (2026-12-05). This replaced an earlier choice of one convex-hull pad per topo net:
   a test on a large board showed hulls of interleaved topo nets overlapping, which DRC
   reported as shorts, while real pads never overlap.
2. **Obstacles** (parts outside the groups, unowned routing, and non-topo vias and holes inside groups):
   non-blocking graphics on `Topo.Obstacles`, not locked footprints (2026-12-05).
3. **File names**: `Topo/<name>-topo.kicad_pcb` with its own `.kicad_pro`.
4. **Guide layers**: unnamed user layers from User.3 up, mapping kept in the state, since the
   API can't rename layers (2026-12-05).
5. **Command names**: Export to / Import from topo board (were Build / Apply), each action
   with its own icon drawn by `tools/make_icons.py` (2026-12-05).
