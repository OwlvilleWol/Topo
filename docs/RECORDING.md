# Workflow clips

The README shows a short clip for each workflow step. The clips are MP4 files in
`docs/media/`, one per step:

| Clip | Shows |
|---|---|
| `1-sch-to-pcb.mp4` | *Update PCB from Schematic*: the parts land packed in default order. |
| `2-arrange-blocks.mp4` | Pulling the parts of each block together. |
| `3-assign-groups.mp4` | Making the blocks topo groups. |
| `4-assign-nets.mp4` | Making the rails and buses topo nets. |
| `5-export.mp4` | **Export**: the topo board opens with one footprint per block and thick colored ratsnest. |
| `6-edit-topo.mp4` | Moving the blocks and routing the topo nets on the topo board. |
| `7-import.mp4` | **Import** in the board: the blocks jump into place and the guides appear. |

## Showing them in the README

GitHub doesn't play a `<video>` tag that points at a file in the repository, not even
through its raw link. It does play a video uploaded through its web editor:

1. On github.com, open `README.md` and click the pencil (Edit).
2. Drag a clip from `docs/media/` onto the editor, on the line of its
   `<!-- clip: ... -->` comment. GitHub uploads it and inserts a
   `https://github.com/user-attachments/assets/...` link.
3. Delete the comment, keeping the link on a line of its own, with a blank line above and below.
4. Repeat for each clip, then commit.

The files in `docs/media/` stay as the originals: replace one there, then upload it again
the same way.

## Recording a new clip

- Use a demo board you can publish: none of a real design's parts, nets or outline should
  show.
- Same window size and zoom for every clip; KiCad's default dark theme; hide panels you
  don't use (Properties, Search) so the board fills the frame.
- macOS: **Cmd+Shift+5 > Record Selected Portion**, and under Options turn on **Show Mouse
  Clicks**. Record only the KiCad window area.
- Export as H.264 MP4, which every browser plays. GitHub takes uploads up to 10 MB.
- Pause half a second before and after each click, and keep each clip to one idea.
- For a GIF instead (it shows anywhere, also with a plain relative path, but has no pause
  button and grows large for long clips): `tools/make_gif.sh recording.mov docs/media/<name>.gif`
  (needs ffmpeg: `brew install ffmpeg`).
