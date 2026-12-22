#!/usr/bin/env bash
# Resource-aware native-resolution production: render, encode and free images
# in 2-second intra-starting segments so the full sequence fits the sandbox disk.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
BLEND=${BLEND:-$ROOT/deliverables/INTO_THE_UNKNOWN_2K60.blend}
AUDIO=${AUDIO:-$ROOT/deliverables/INTO_THE_UNKNOWN_AUDIO_MIX.wav}
OUTPUT=${OUTPUT:-$ROOT/deliverables/INTO_THE_UNKNOWN_OFFICIAL_TEASER_2K_60FPS.mp4}
WORK=${WORK:-/home/user/studio/native_2k60}
FRAME_DIR="$WORK/frames"
SEG_DIR="$WORK/segments"
LOG_DIR="$WORK/logs"
mkdir -p "$FRAME_DIR" "$SEG_DIR" "$LOG_DIR"
BLENDER_PY=${BLENDER_PY:-/home/user/studio/venv/bin/python}
FFMPEG=${FFMPEG:-$($BLENDER_PY -c 'import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())')}
FFPROBE=${FFPROBE:-/home/user/studio/ffprobe-python/ffmpeg/binaries/ffprobe}
export LD_LIBRARY_PATH="/home/user/studio/local_lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"

# 29 two-second GOP-aligned segments; only one 120-frame PNG batch is on disk.
for START in $(seq 1 120 3480); do
  END=$((START+119)); (( END > 3480 )) && END=3480
  COUNT=$((END-START+1))
  SEG=$(printf '%s/part_%04d_%04d.ts' "$SEG_DIR" "$START" "$END")
  if [[ -s "$SEG" ]]; then
    echo "SEGMENT_EXISTS $START-$END $(stat -c%s "$SEG") bytes"
    continue
  fi
  LOG=$(printf '%s/render_%04d_%04d.log' "$LOG_DIR" "$START" "$END")
  echo "RENDER_BEGIN $START-$END native=2560x1440 fps=60 samples=2"
  "$BLENDER_PY" -u "$ROOT/production/render_sequence.py" \
    --project "$BLEND" --frames "$FRAME_DIR" --start "$START" --end "$END" \
    --samples 2 --width 2560 --height 1440 >"$LOG" 2>&1 || {
      tail -80 "$LOG"; exit 1;
    }
  if [[ $(find "$FRAME_DIR" -maxdepth 1 -name 'frame_*.png' | wc -l) -ne "$COUNT" ]]; then
    echo "FAIL: incomplete PNG batch $START-$END" >&2; tail -80 "$LOG"; exit 1
  fi
  "$FFMPEG" -hide_banner -loglevel error -y \
    -framerate 60 -start_number "$START" -i "$FRAME_DIR/frame_%04d.png" \
    -frames:v "$COUNT" -an -c:v libx264 -preset medium -profile:v high -level:v 5.1 \
    -b:v 32M -maxrate:v 40M -bufsize:v 64M \
    -g 120 -keyint_min 120 -sc_threshold 0 -pix_fmt yuv420p -r 60 -fps_mode cfr \
    -color_primaries bt709 -color_trc bt709 -colorspace bt709 -color_range tv \
    -mpegts_flags +resend_headers -muxdelay 0 -f mpegts "$SEG"
  META=$("$FFPROBE" -v error -count_frames -select_streams v:0 \
    -show_entries stream=codec_name,profile,width,height,pix_fmt,r_frame_rate,nb_read_frames \
    -of csv=p=0 "$SEG")
  EXPECTED="h264,High,2560,1440,yuv420p,60/1,$COUNT"
  if [[ "$META" != "$EXPECTED" ]]; then
    echo "FAIL: segment probe mismatch $START-$END: $META" >&2; exit 1
  fi
  rm -f "$FRAME_DIR"/frame_*.png
  echo "SEGMENT_OK $START-$END frames=$COUNT probe=$META bytes=$(stat -c%s "$SEG")"
done

# Join the already-H.264 segments without another video encode; then add the
# 58-second PCM master as the single 48 kHz AAC stereo track.
LIST="$WORK/segments.txt"
: > "$LIST"
for SEG in "$SEG_DIR"/part_*.ts; do printf "file '%s'\n" "$SEG" >> "$LIST"; done
EXPECTED_SEGMENTS=29
ACTUAL_SEGMENTS=$(grep -c '^file ' "$LIST")
[[ "$ACTUAL_SEGMENTS" -eq "$EXPECTED_SEGMENTS" ]] || { echo "FAIL: $ACTUAL_SEGMENTS / $EXPECTED_SEGMENTS segments" >&2; exit 1; }
"$FFMPEG" -hide_banner -y -f concat -safe 0 -i "$LIST" -i "$AUDIO" \
  -map 0:v:0 -map 1:a:0 -c:v copy -c:a aac -b:a 320k -ar 48000 -ac 2 \
  -t 58 -movflags +faststart "$OUTPUT"
"$BLENDER_PY" "$ROOT/production/validate_teaser.py" "$OUTPUT"
"$BLENDER_PY" "$ROOT/production/inspect_final.py" "$OUTPUT" "$WORK/final_mp4_contact_sheet.jpg"
echo "NATIVE_RENDER_AND_ENCODE_COMPLETE $OUTPUT"
