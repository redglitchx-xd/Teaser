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
  echo "RENDER_BEGIN $START-$END native=2560x1440 fps=60 samples=1 denoise=on bounces=bounded"
  "$BLENDER_PY" -u "$ROOT/production/render_sequence.py" \
    --project "$BLEND" --frames "$FRAME_DIR" --start "$START" --end "$END" \
    --samples 1 --width 2560 --height 1440 >"$LOG" 2>&1 || {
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
  # The sandbox's bundled ffprobe crashes on MPEG-TS inputs; validate these
  # intermediate chunks by fully decoding and counting frames with FFmpeg.
  # The final MP4 still receives the strict FFprobe validation below.
  DECODE_RC=0
  DECODE_REPORT=$("$FFMPEG" -hide_banner -v error -i "$SEG" -map 0:v:0 \
    -f null - -progress pipe:1 2>&1) || DECODE_RC=$?
  DECODED=$(printf '%s\n' "$DECODE_REPORT" | sed -n 's/^frame=//p' | tail -1)
  if [[ "$DECODE_RC" -ne 0 || "$DECODED" != "$COUNT" ]]; then
    echo "FAIL: segment decode/count mismatch $START-$END got=${DECODED:-none} expected=$COUNT" >&2
    printf '%s\n' "$DECODE_REPORT" | tail -40 >&2
    exit 1
  fi
  rm -f "$FRAME_DIR"/frame_*.png
  echo "SEGMENT_OK $START-$END frames=$COUNT decode=PASS bytes=$(stat -c%s "$SEG")"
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

# Publish only after full MP4 validation and contact-sheet generation succeed.
# This repository is public; verify the uploaded asset appears through the
# unauthenticated Releases API before reporting success.
RELEASE_TAG=into-the-unknown-official-teaser
RELEASE_TITLE='INTO THE UNKNOWN — OFFICIAL TEASER'
if gh release view "$RELEASE_TAG" >/dev/null 2>&1; then
  echo "FAIL: release tag already exists; refusing to overwrite a published teaser" >&2
  exit 1
fi
gh release create "$RELEASE_TAG" "$OUTPUT" \
  --title "$RELEASE_TITLE" \
  --notes "Native 2560×1440, 60 FPS Minecraft teaser. Export validated from the encoded MP4 before publication."
"$BLENDER_PY" - "$RELEASE_TAG" "$OUTPUT" <<'PY'
import json,sys,urllib.request
from pathlib import Path
repo='redglitchx-xd/Teaser'; tag=sys.argv[1]; expected=Path(sys.argv[2])
url=f'https://api.github.com/repos/{repo}/releases/tags/{tag}'
req=urllib.request.Request(url,headers={'User-Agent':'Teaser-Release-QA','Accept':'application/vnd.github+json'})
with urllib.request.urlopen(req,timeout=30) as response:
    if response.status!=200: raise SystemExit(f'FAIL: public release API returned {response.status}')
    data=json.load(response)
assets=[a for a in data.get('assets',[]) if a.get('name')==expected.name]
if data.get('name')!='INTO THE UNKNOWN — OFFICIAL TEASER' or len(assets)!=1:
    raise SystemExit('FAIL: public release metadata/title/asset mismatch')
if assets[0].get('state')!='uploaded' or assets[0].get('size')!=expected.stat().st_size:
    raise SystemExit('FAIL: release asset upload is incomplete or size differs')
print('PUBLIC_RELEASE_VERIFIED',data['html_url'])
print('PUBLIC_MP4_URL',assets[0]['browser_download_url'])
print('PUBLIC_MP4_BYTES',assets[0]['size'])
PY
echo "NATIVE_RENDER_AND_RELEASE_COMPLETE $OUTPUT"
