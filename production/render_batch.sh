#!/usr/bin/env bash
# Render one independently resumable native 2K60 segment and encode to H.264 TS.
set -euo pipefail
if [[ $# -ne 3 ]]; then echo "Usage: $0 START_FRAME END_FRAME OUTPUT_DIR" >&2; exit 2; fi
START=$1; END=$2; OUT=$3
ROOT=$(cd "$(dirname "$0")/.." && pwd)
BLEND=${BLEND:-$ROOT/deliverables/INTO_THE_UNKNOWN_2K60.blend}
PYTHON_BIN=${PYTHON_BIN:-python3}
FFMPEG=${FFMPEG:-ffmpeg}; FFPROBE=${FFPROBE:-ffprobe}
SAMPLES=${SAMPLES:-2}; WIDTH=2560; HEIGHT=1440; FPS=60
[[ "$START" =~ ^[0-9]+$ && "$END" =~ ^[0-9]+$ && "$START" -ge 1 && "$END" -le 3480 && "$END" -ge "$START" ]] || { echo "Invalid frame range: $START-$END" >&2; exit 2; }
mkdir -p "$OUT/frames" "$OUT/segments" "$OUT/logs"
SEG=$(printf '%s/segments/part_%04d_%04d.ts' "$OUT" "$START" "$END")
if [[ -s "$SEG" ]]; then
  echo "RESUME: validated segment already exists: $SEG"
else
  LOG=$(printf '%s/logs/render_%04d_%04d.log' "$OUT" "$START" "$END")
  echo "BATCH_BEGIN frames=$START-$END resolution=${WIDTH}x${HEIGHT} fps=$FPS samples=$SAMPLES"
  echo "BLENDER PYTHON: $("$PYTHON_BIN" -c 'import bpy; print(bpy.app.version_string)')"
  RENDER_RC=1
  for BATCH_ATTEMPT in 1 2 3; do
    echo "BATCH_RENDER_ATTEMPT $BATCH_ATTEMPT/3 range=$START-$END"
    set +e
    "$PYTHON_BIN" -u "$ROOT/production/render_sequence.py" \
      --project "$BLEND" --frames "$OUT/frames" --start "$START" --end "$END" \
      --samples "$SAMPLES" --width "$WIDTH" --height "$HEIGHT" --frame-retries 3 2>&1 | tee -a "$LOG"
    RENDER_RC=${PIPESTATUS[0]}
    set -e
    if [[ "$RENDER_RC" -eq 0 ]]; then break; fi
    echo "BATCH_RENDER_RETRY rc=$RENDER_RC; valid frames remain and will be resumed"
  done
  [[ "$RENDER_RC" -eq 0 ]] || { echo "FAIL: render batch $START-$END failed after 3 attempts (rc=$RENDER_RC)" >&2; exit "$RENDER_RC"; }
  COUNT=$((END-START+1))
  PNG_COUNT=$(find "$OUT/frames" -maxdepth 1 -type f -name 'frame_*.png' | wc -l)
  [[ "$PNG_COUNT" -eq "$COUNT" ]] || { echo "FAIL: expected $COUNT PNGs, found $PNG_COUNT" >&2; exit 1; }
  echo "ENCODE_BEGIN segment=$SEG frames=$COUNT"
  "$FFMPEG" -hide_banner -loglevel warning -y \
    -framerate "$FPS" -start_number "$START" -i "$OUT/frames/frame_%04d.png" \
    -frames:v "$COUNT" -an -c:v libx264 -preset medium -profile:v high -level:v 5.1 \
    -b:v 32M -maxrate:v 40M -bufsize:v 64M -g 120 -keyint_min 120 -sc_threshold 0 \
    -pix_fmt yuv420p -r "$FPS" -fps_mode cfr \
    -color_primaries bt709 -color_trc bt709 -colorspace bt709 -color_range tv \
    -mpegts_flags +resend_headers -muxdelay 0 -f mpegts "$SEG"
  rm -f "$OUT/frames"/frame_*.png
fi
COUNT=$((END-START+1))
META=$("$FFPROBE" -v error -count_frames -select_streams v:0 \
  -show_entries stream=codec_name,profile,width,height,pix_fmt,r_frame_rate,nb_read_frames \
  -of csv=p=0 "$SEG")
EXPECTED="h264,High,2560,1440,yuv420p,60/1,$COUNT"
[[ "$META" == "$EXPECTED" ]] || { echo "FAIL: segment metadata mismatch: $META (expected $EXPECTED)" >&2; exit 1; }
echo "BATCH_COMPLETE range=$START-$END frames=$COUNT artifact=$SEG bytes=$(stat -c%s "$SEG")"
echo "SEGMENT_PROBE $META"
