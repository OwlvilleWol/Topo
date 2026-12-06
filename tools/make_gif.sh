#!/bin/sh
# Turn a screen recording into a small looping GIF for the docs.
#
#   tools/make_gif.sh recording.mov docs/media/3-assign-groups.gif [width] [fps]
#
# Needs ffmpeg (macOS: brew install ffmpeg). Defaults: 960 px wide, 12 frames per second.
# A two-pass palette keeps KiCad's colors clean and the file small; aim for under ~5 MB.
set -eu
if [ $# -lt 2 ]; then
    sed -n '2,7p' "$0"; exit 1
fi
command -v ffmpeg >/dev/null || { echo "ffmpeg not found (macOS: brew install ffmpeg)"; exit 1; }
width=${3:-960}
fps=${4:-12}
ffmpeg -v warning -y -i "$1" -vf \
    "fps=$fps,scale=$width:-1:flags=lanczos,split[a][b];[a]palettegen=stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle" \
    -loop 0 "$2"
ls -lh "$2" | awk '{print $5, $NF}'
