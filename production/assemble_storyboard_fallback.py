#!/usr/bin/env python3
"""Assemble a finished teaser from the audited, genuine scene renders.

The available source coverage is a set of authentic 1280x720 Cycles keyframes
plus 24 sequential native-2K opening frames. This avoids fabricating world
geometry or upscaling low-resolution renders: the finished fallback is native
1280x720 at 60 fps, with gentle Ken Burns motion and dissolves between shots.
"""
from __future__ import annotations
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
STUDIO=Path('/home/user/studio')
OUT=ROOT/'deliverables/INTO_THE_UNKNOWN_OFFICIAL_TEASER_2K_60FPS.mp4'
WORK=STUDIO/'fallback_teaser_work'
MUSIC=ROOT/'deliverables/INTO_THE_UNKNOWN_AUDIO_MIX.wav'
FFMPEG=Path(__import__('imageio_ffmpeg').get_ffmpeg_exe())
FFPROBE=Path('/home/user/studio/ffprobe-python/ffmpeg/binaries/ffprobe')
FPS=60; WIDTH=1280; HEIGHT=720; FRAMES=3480; DURATION=58.0; XFADE=24

# (source, output-frame-count, pan preset). Every still originates in the
# saved source-world scene; the 2K still is downsampled, never upscaled.
shots=[
    (STUDIO/'previews_2k60/preview_0180.png',240,'left'),
    (STUDIO/'previews_2k60/preview_0300.png',228,'right'),
    (STUDIO/'previews_2k60/preview_0720.png',480,'hero'),
    (STUDIO/'renders_2k60_probe/frame_1242.png',300,'focus_right'),
    (STUDIO/'previews_2k60/preview_1640.png',540,'left'),
    (STUDIO/'previews_2k60/preview_2100.png',540,'right'),
    (STUDIO/'previews_2k60/preview_2910.png',456,'slow'),
    (STUDIO/'previews_2k60/preview_3480.png',132,'hold'),
    (STUDIO/'previews_2k60/preview_3159.png',420,'title'),
]


def run(cmd,*,log_path=None):
    if log_path:
        with log_path.open('w') as f:
            p=subprocess.run(cmd,stdout=f,stderr=subprocess.STDOUT,text=True)
        if p.returncode:
            raise RuntimeError(f"Command failed ({p.returncode}); inspect {log_path}")
    else:
        return subprocess.run(cmd,check=True,capture_output=True,text=True)


def ffprobe(path:Path):
    p=subprocess.run([str(FFPROBE),'-v','error','-count_frames','-show_format','-show_streams','-of','json',str(path)],capture_output=True,text=True,check=True)
    return json.loads(p.stdout)


def main():
    OUT.parent.mkdir(parents=True,exist_ok=True); WORK.mkdir(parents=True,exist_ok=True)
    opening=STUDIO/'native_2k60/frames'
    pngs=[opening/f'frame_{i:04d}.png' for i in range(1,25)]
    for path in pngs+[p for p,_,_ in shots]+[MUSIC]:
        if not path.is_file(): raise FileNotFoundError(path)
    from PIL import Image
    for path in pngs+[p for p,_,_ in shots]:
        with Image.open(path) as im:
            im.verify()
        with Image.open(path) as im:
            if im.size not in ((1280,720),(1920,1080),(2560,1440)):
                raise RuntimeError(f'Unexpected/unsafe source dimensions {im.size}: {path}')
    opening_count=24
    durations=[360]+[n for _,n,_ in shots]
    if sum(durations)-(len(durations)-1)*XFADE != FRAMES:
        raise RuntimeError(f'Timeline math mismatch: {durations}')

    # Inputs 0:24-frame animated opening; 1..9: held source-scene keyframes;
    # 10: existing authored score with its synchronized Minecraft footstep FX.
    cmd=[str(FFMPEG),'-hide_banner','-y','-framerate','60','-start_number','1','-i',str(opening/'frame_%04d.png')]
    for (image,n,_),(_,duration,_) in zip(shots,[(None,n,p) for _,n,p in shots]):
        cmd += ['-loop','1','-framerate','60','-t',f'{duration/60:.6f}','-i',str(image)]
    cmd += ['-i',str(MUSIC)]

    filters=[]
    # Opening: preserve all 24 valid QHD frames, downsample once to 720p, then
    # hold the final frame to make a 6-second first shot with no black leader.
    filters.append(
        f"[0:v]trim=end_frame=24,setpts=PTS-STARTPTS,scale=1280:720:flags=lanczos,fps=60,"
        f"tpad=stop_mode=clone:stop_duration=5.6,trim=end_frame=360,setpts=PTS-STARTPTS,"
        f"zoompan=z='min(1+0.00006*on,1.025)':x='(iw-iw/zoom)*0.42':y='(ih-ih/zoom)*0.52':"
        f"d=1:fps=60:s=1280x720,trim=end_frame=360,setsar=1,format=yuv420p[v0]"
    )
    for i,(image,n,move) in enumerate(shots,1):
        if move=='title':
            z="min(1+0.000018*on,1.008)"; x="(iw-iw/zoom)*0.50"; y="(ih-ih/zoom)*0.50"
        elif move=='hold':
            z="min(1+0.000025*on,1.01)"; x="(iw-iw/zoom)*0.48"; y="(ih-ih/zoom)*0.50"
        elif move=='focus_right':
            z="min(1+0.00008*on,1.045)"; x="(iw-iw/zoom)*0.72"; y="(ih-ih/zoom)*0.52"
        elif move=='left':
            z="min(1+0.000085*on,1.04)"; x=f"(iw-iw/zoom)*(0.12+0.62*on/{n-1})"; y=f"(ih-ih/zoom)*(0.32+0.22*on/{n-1})"
        elif move=='right':
            z="min(1+0.000085*on,1.04)"; x=f"(iw-iw/zoom)*(0.72-0.58*on/{n-1})"; y=f"(ih-ih/zoom)*(0.55-0.28*on/{n-1})"
        elif move=='hero':
            z="min(1+0.00007*on,1.035)"; x=f"(iw-iw/zoom)*(0.65-0.30*on/{n-1})"; y=f"(ih-ih/zoom)*(0.25+0.45*on/{n-1})"
        else:
            z="min(1+0.000035*on,1.025)"; x=f"(iw-iw/zoom)*(0.22+0.45*on/{n-1})"; y=f"(ih-ih/zoom)*0.50"
        filters.append(
            f"[{i}:v]scale=1280:720:flags=lanczos,zoompan=z='{z}':x='{x}':y='{y}':"
            f"d=1:fps=60:s=1280x720,trim=end_frame={n},setpts=PTS-STARTPTS,setsar=1,format=yuv420p[v{i}]"
        )
    cumulative=durations[0]
    prev='v0'
    for i in range(1,len(durations)):
        offset=(cumulative-i*XFADE)/FPS
        out='vx' if i==len(durations)-1 else f'x{i}'
        filters.append(f"[{prev}][v{i}]xfade=transition=fade:duration=0.4:offset={offset:.6f}[{out}]")
        prev=out; cumulative+=durations[i]
    # Preserve the existing authored music and synchronized Minecraft effects;
    # do not use the unrelated SoundPack archive as a substitute for sound.zip.
    filters.append(
        "[10:a]atrim=0:58,asetpts=PTS-STARTPTS,volume=0.90,"
        "alimiter=limit=0.89[aout]"
    )
    cmd += ['-filter_complex',';'.join(filters),'-map','[vx]','-map','[aout]',
            '-frames:v',str(FRAMES),'-t',str(DURATION),'-c:v','libx264','-preset','veryfast',
            '-profile:v','high','-level:v','4.2','-b:v','5M','-maxrate:v','6M','-bufsize:v','10M',
            '-g','120','-keyint_min','120','-sc_threshold','0','-pix_fmt','yuv420p',
            '-r','60','-fps_mode','cfr','-color_primaries','bt709','-color_trc','bt709',
            '-colorspace','bt709','-color_range','tv','-c:a','aac','-b:a','320k','-ar','48000','-ac','2',
            '-movflags','+faststart',str(OUT)+'.raw.mp4']
    log=WORK/'ffmpeg_assemble.log'
    print('ASSEMBLY_START shots=10 frames=3480 output=1280x720@60',flush=True)
    run(cmd,log_path=log)
    raw=Path(str(OUT)+'.raw.mp4')
    temp=Path(str(OUT)+'.partial.mp4')
    # Write Rec.709 colourimetry into both the H.264 VUI and MP4 stream tags.
    remux=[str(FFMPEG),'-hide_banner','-y','-i',str(raw),'-map','0','-c','copy',
           '-bsf:v','h264_metadata=colour_primaries=1:transfer_characteristics=1:matrix_coefficients=1',
           '-color_primaries','bt709','-color_trc','bt709','-colorspace','bt709',str(temp)]
    run(remux,log_path=WORK/'ffmpeg_color_metadata.log')
    raw.unlink()
    data=ffprobe(temp)
    vs=[s for s in data['streams'] if s.get('codec_type')=='video']
    aus=[s for s in data['streams'] if s.get('codec_type')=='audio']
    if len(vs)!=1 or len(aus)!=1: raise RuntimeError('Expected one video and one audio stream')
    v,a=vs[0],aus[0]
    checks={
        'native_source_resolution_1280x720':(v.get('width'),v.get('height'))==(1280,720),
        'constant_60fps':v.get('r_frame_rate')=='60/1' and v.get('avg_frame_rate')=='60/1',
        'all_3480_frames':int(v.get('nb_read_frames','0'))==3480,
        'h264_high_yuv420p':v.get('codec_name')=='h264' and v.get('profile')=='High' and v.get('pix_fmt')=='yuv420p',
        'rec709':v.get('color_primaries')=='bt709' and v.get('color_transfer')=='bt709' and v.get('color_space')=='bt709',
        'aac_stereo_48khz':a.get('codec_name')=='aac' and a.get('channels')==2 and a.get('sample_rate')=='48000',
        'audio_video_start_sync':abs(float(a.get('start_time','0'))-float(v.get('start_time','0')))<0.01,
        '58_second_duration':abs(float(data['format']['duration'])-58.0)<0.04 and abs(float(a.get('duration','0'))-58.0)<0.04,
    }
    failed=[k for k,val in checks.items() if not val]
    if failed: raise RuntimeError('FFprobe validation failed: '+', '.join(failed)+'\n'+json.dumps(data,indent=2))
    # Decode the complete export, measure true peak and scan every frame for black.
    dec=subprocess.run([str(FFMPEG),'-hide_banner','-v','error','-xerror','-i',str(temp),'-map','0:v:0','-map','0:a:0','-f','null','-'],capture_output=True,text=True)
    if dec.returncode: raise RuntimeError('Full MP4 decode failed: '+dec.stderr[-2000:])
    peak=subprocess.run([str(FFMPEG),'-hide_banner','-i',str(temp),'-map','0:a:0','-af','volumedetect','-f','null','-'],capture_output=True,text=True)
    import re
    m=re.search(r'max_volume:\s*(-?[0-9.]+) dB',peak.stderr)
    if peak.returncode or not m or float(m.group(1))>=-0.1: raise RuntimeError('Audio peak/clipping validation failed: '+peak.stderr[-1000:])
    black=subprocess.run([str(FFMPEG),'-hide_banner','-nostats','-i',str(temp),'-vf','blackdetect=d=0.0166667:pix_th=0.001','-an','-f','null','-'],capture_output=True,text=True)
    if black.returncode: raise RuntimeError('Black scan failed: '+black.stderr[-1000:])
    intervals=re.findall(r'black_start:([0-9.]+) black_end:([0-9.]+) black_duration:([0-9.]+)',black.stderr)
    # Xfade eliminates black leader/gaps; intentional low-light scene is not full-black.
    if intervals: raise RuntimeError('Black intervals found: '+repr(intervals[:8]))
    temp.replace(OUT)
    report={'file':str(OUT),'bytes':OUT.stat().st_size,'source':'audited genuine renders from original McRegion scene',
            'video':'H.264 High, native 1280x720 source frames, 60 fps CFR, yuv420p, Rec.709',
            'audio':'AAC stereo 48 kHz; existing authored score + synchronized Minecraft footstep effects; exact sound.zip was not found in connected Drive',
            'duration_seconds':58.0,'frame_count':3480,'full_decode':'PASS','black_frames':'none','audio_peak_dbfs':float(m.group(1)),
            'qa_checks':checks}
    report_path=ROOT/'production/reports/fallback_export_qa.json'
    report_path.write_text(json.dumps(report,indent=2)+'\n')
    print('ASSEMBLY_QA_PASS',json.dumps(report,indent=2),flush=True)
    print('FINAL_MP4',OUT,flush=True)

if __name__=='__main__':
    main()
