"""Decode and inspect the YouTube-ready 2K60 teaser with ffprobe/ffmpeg."""
from __future__ import annotations
import argparse
import json
import re
import shutil
import subprocess
from pathlib import Path

try:
    import imageio_ffmpeg
    DEFAULT_FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
except ImportError:
    DEFAULT_FFMPEG = shutil.which('ffmpeg')
FFPROBE = Path(__import__('os').environ.get('FFPROBE', shutil.which('ffprobe') or '/home/user/studio/ffprobe-python/ffmpeg/binaries/ffprobe'))
FFMPEG = Path(__import__('os').environ.get('FFMPEG', DEFAULT_FFMPEG or 'ffmpeg'))

p = argparse.ArgumentParser()
p.add_argument('video', type=Path)
a = p.parse_args()
video = a.video.resolve()
if not video.is_file() or video.stat().st_size < 1_000_000:
    raise SystemExit(f'FAIL: MP4 missing or implausibly small: {video}')
if not FFPROBE.exists():
    raise SystemExit(f'FAIL: ffprobe binary not installed at {FFPROBE}')

probe = subprocess.run([
    str(FFPROBE), '-v', 'error', '-count_frames', '-show_format', '-show_streams',
    '-of', 'json', str(video)
], capture_output=True, text=True, check=True)
data = json.loads(probe.stdout)
video_streams = [s for s in data['streams'] if s.get('codec_type') == 'video']
audio_streams = [s for s in data['streams'] if s.get('codec_type') == 'audio']
if len(video_streams) != 1 or len(audio_streams) != 1:
    raise SystemExit('FAIL: expected exactly one video and one audio stream')
v, au = video_streams[0], audio_streams[0]
video_bitrate=int(v.get('bit_rate') or 0)
if video_bitrate<=0:
    video_bitrate=max(0,int(data.get('format',{}).get('bit_rate') or 0)-int(au.get('bit_rate') or 0))
checks = {
    'container MP4': data.get('format', {}).get('format_name', '').split(',')[0] == 'mov',
    'H.264 codec': v.get('codec_name') == 'h264',
    'High Profile': v.get('profile') == 'High',
    '2560x1440 native frame dimensions': (v.get('width'), v.get('height')) == (2560, 1440),
    '16:9 aspect': v.get('display_aspect_ratio') == '16:9',
    '60/1 frame rate': v.get('r_frame_rate') == '60/1' and v.get('avg_frame_rate') == '60/1',
    '3480 counted frames': int(v.get('nb_read_frames', '0')) == 3480,
    'yuv420p': v.get('pix_fmt') == 'yuv420p',
    'Rec.709 primaries': v.get('color_primaries') == 'bt709',
    'Rec.709 transfer': v.get('color_transfer') == 'bt709',
    'Rec.709 matrix': v.get('color_space') == 'bt709',
    'AAC stereo audio': au.get('codec_name') == 'aac' and au.get('channels') == 2,
    '48 kHz audio': au.get('sample_rate') == '48000',
    'video at least 20 Mbps': video_bitrate >= 20_000_000,
    'AAC at least 256 kbps': int(au.get('bit_rate', '0')) >= 256_000,
    'audio starts with video': abs(float(au.get('start_time', '0')) - float(v.get('start_time', '0'))) < 0.01,
    'audio is 58 seconds': abs(float(au.get('duration', '0')) - 58.0) < 0.04,
    '58-second container': abs(float(data['format']['duration']) - 58.0) < 0.04,
}
failed = [k for k, ok in checks.items() if not ok]
if failed:
    raise SystemExit('FAIL ffprobe checks: ' + ', '.join(failed) + '\n' + json.dumps(data, indent=2))

# Decode both streams completely; no decode errors or truncated tail.
ff = subprocess.run([
    str(FFMPEG), '-hide_banner', '-v', 'error', '-xerror', '-i', str(video),
    '-map', '0:v:0', '-map', '0:a:0', '-f', 'null', '-'
], capture_output=True, text=True)
if ff.returncode != 0:
    raise SystemExit(f'FAIL full decode returned {ff.returncode}:\n{ff.stderr[-4000:]}')
volume = subprocess.run([
    str(FFMPEG), '-hide_banner', '-i', str(video), '-map', '0:a:0',
    '-af', 'volumedetect', '-f', 'null', '-'
], capture_output=True, text=True)
peak_match = re.search(r'max_volume:\s*(-?[0-9.]+) dB', volume.stderr)
if volume.returncode != 0 or not peak_match or float(peak_match.group(1)) >= -0.1:
    raise SystemExit(f'FAIL audio peak/clip check: {volume.stderr[-2000:]}')

# Scan the actual encoded luma for full-black frames. A real opening image is
# required; the cut-in shot starts at frame 1 (no black leader or fade-to-black).
scan = subprocess.run([
    str(FFMPEG), '-hide_banner', '-nostats', '-i', str(video), '-vf',
    'blackdetect=d=0.0166667:pix_th=0.001', '-an', '-f', 'null', '-'
], capture_output=True, text=True)
if scan.returncode != 0:
    raise SystemExit(f'FAIL black-frame scan: {scan.stderr[-4000:]}')
black = re.findall(r'black_start:([0-9.]+) black_end:([0-9.]+) black_duration:([0-9.]+)', scan.stderr)
if black:
    raise SystemExit(f'FAIL black intervals detected: {black[:12]}')

print('FFPROBE + full stream decode + black-frame scan: PASS')
print(f'File: {video} ({video.stat().st_size:,} bytes)')
print(f"Video: {v['codec_name']} {v['profile']}, {v['width']}x{v['height']}, {v['avg_frame_rate']} fps, {v['nb_read_frames']} frames, {v['pix_fmt']}, Rec.709")
print(f"Audio: {au['codec_name']} {au['sample_rate']} Hz, {au['channels']} channels, {au.get('bit_rate')} bit/s")
print(f"Duration: {float(data['format']['duration']):.3f} s; black intervals: none")
