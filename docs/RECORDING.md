# Recording the workflow clips

The README has a slot for each clip (`<!-- clip: ... -->`). Put the GIFs in `docs/media/`
and replace each comment with `![What it shows](docs/media/<name>.gif)`.

## Setup

- Use a demo board you can publish: none of a real design's parts, nets or outline should
  show. A small board with 3–5 obvious blocks (power input, a regulator or two, an MCU, a
  connector) and a bus and a couple of rails reads best.
- Same window size and zoom for every clip; KiCad's default dark theme; hide panels you
  don't use (Properties, Search) so the board fills the frame.
- macOS: **Cmd+Shift+5 > Record Selected Portion**, and under Options turn on **Show Mouse
  Clicks**. Record only the KiCad window area.
- Convert: `tools/make_gif.sh recording.mov docs/media/<name>.gif` (960 px, 12 fps).

## Shot list (5–15 s each)

| Clip | Shows |
|---|---|
| `overview.gif` | The whole loop sped up: messy board → topo board → import, ~15 s. |
| `1-fresh-board.gif` | *Update PCB from Schematic*: the parts land packed in default order. |
| `2-arrange-blocks.gif` | Pulling the parts of each block together (speed up, 2–4×). |
| `3-assign-groups.gif` | Select a block, **Assign group**, type a name; show the `Topo` field in the properties once. |
| `4-assign-nets.gif` | Select a rail, **Assign net group**; then a bus. |
| `5-export.gif` | **Export**: the topo board opens with one footprint per block and thick colored ratsnest. |
| `6-plan-and-import.gif` | Move/rotate blocks on the topo board, route a rail and the bus, save, **Import** in the board: the blocks jump into place and the guides appear. End on one Ctrl+Z / Ctrl+Y to show it's a single undo step. |

## Tips

- Pause half a second before and after each click; GIFs have no audio, so the eye needs
  time to find the cursor.
- Keep each clip to one idea. Two short clips beat one long one.
- GitHub also plays MP4/MOV dropped into the README in its web editor (up to 10 MB);
  better quality for long clips, but they don't autoplay in every viewer. GIFs work
  everywhere.
