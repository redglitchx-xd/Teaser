#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 3 ]]; then
  echo "Usage: $0 FRAME_DIRECTORY MIX.wav OUTPUT.mp4" >&2
  exit 2
fi
FRAMES=$(realpath "$1")
AUDIO=$(realpath "$2")
OUTPUT=$3
mkdir -p "$(dirname "$OUTPUT")"
FFMPEG=${FFMPEG:-$(python -c 'import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())')}
"$FFMPEG" -hide_banner -y \
  -framerate 60 -start_number 1 -i "$FRAMES/frame_%04d.png" \
  -i "$AUDIO" \
  -map 0:v:0 -map 1:a:0 -frames:v 3480 -t 58 \
  -c:v libx264 -preset slow -profile:v high -level:v 5.1 \
  -b:v 32M -maxrate:v 40M -bufsize:v 64M \
  -g 120 -keyint_min 120 -sc_threshold 0 \
  -pix_fmt yuv420p -r 60 -fps_mode cfr \
  -color_primaries bt709 -color_trc bt709 -colorspace bt709 -color_range tv \
  -c:a aac -b:a 320k -ar 48000 -ac 2 \
  -movflags +faststart "$OUTPUT"

echo "ENCODED: $OUTPUT"
