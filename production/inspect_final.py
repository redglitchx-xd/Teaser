"""Make a contact sheet from decoded frames of the actual encoded MP4."""
from __future__ import annotations
import argparse
import subprocess
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
import imageio_ffmpeg

p=argparse.ArgumentParser()
p.add_argument('video',type=Path)
p.add_argument('output',type=Path)
a=p.parse_args()
video=a.video.resolve();a.output=a.output.resolve();a.output.parent.mkdir(parents=True,exist_ok=True)
ffmpeg=imageio_ffmpeg.get_ffmpeg_exe()
seconds=(0.1,5.0,15.0,20.7,27.3,35.0,48.5,52.8,57.95)
thumbs=[]
for i,t in enumerate(seconds):
    cmd=[ffmpeg,'-hide_banner','-loglevel','error','-ss',str(t),'-i',str(video),'-frames:v','1','-vf','scale=800:450:flags=neighbor','-f','image2pipe','-vcodec','png','-']
    raw=subprocess.run(cmd,capture_output=True,check=True).stdout
    import io
    im=Image.open(io.BytesIO(raw)).convert('RGB')
    thumbs.append((t,im))
cols=3;cellw,cellh=800,480;rows=(len(thumbs)+cols-1)//cols
sheet=Image.new('RGB',(cols*cellw,rows*cellh),(12,14,16));draw=ImageDraw.Draw(sheet)
try:font=ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',20)
except OSError:font=ImageFont.load_default()
for i,(t,im) in enumerate(thumbs):
    x=(i%cols)*cellw;y=(i//cols)*cellh
    sheet.paste(im,(x,y));draw.text((x+16,y+454),f'ENCODED MP4 · {t:.2f} s',font=font,fill=(235,232,220))
sheet.save(a.output,quality=94)
print(f'ACTUAL_MP4_CONTACT_SHEET {a.output}')
