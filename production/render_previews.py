"""Render a small set of representative real 3D frames for editorial QA."""
from __future__ import annotations
import argparse
from pathlib import Path
import bpy
from PIL import Image, ImageDraw, ImageFont

p=argparse.ArgumentParser();p.add_argument("--project",type=Path,required=True);p.add_argument("--output",type=Path,required=True);p.add_argument("--frames",default="150,450,620,820,1060,1455,1690")
a=p.parse_args();a.project=a.project.resolve();a.output=a.output.resolve();a.output.mkdir(parents=True,exist_ok=True)
bpy.ops.wm.open_mainfile(filepath=str(a.project))
s=bpy.context.scene;s.render.engine="CYCLES";s.cycles.device="CPU";s.cycles.threads_mode="FIXED";s.cycles.threads=2;s.cycles.samples=4
s.render.resolution_percentage=50;s.render.image_settings.file_format="PNG";s.render.image_settings.color_mode="RGBA"
# Mid-shot frames keep each cut and reveal visible in the contact sheet.
frames=tuple(int(v) for v in a.frames.split(",") if v.strip())
paths=[]
for frame in frames:
    s.frame_set(frame);path=a.output/f"preview_{frame:04d}.png";s.render.filepath=str(path.with_suffix(""))
    bpy.ops.render.render(write_still=True)
    if not path.exists() or path.stat().st_size<1024:raise RuntimeError(f"Missing preview {path}")
    paths.append(path)
thumbs=[]
for frame,path in zip(frames,paths):
    im=Image.open(path).convert("RGB").resize((480,270),Image.Resampling.LANCZOS)
    thumbs.append((frame,im))
canvas=Image.new("RGB",(480*2,300*5),(14,17,19));draw=ImageDraw.Draw(canvas)
try:font=ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",14)
except Exception:font=ImageFont.load_default()
for i,(frame,im) in enumerate(thumbs):
    x=(i%2)*480;y=(i//2)*300
    canvas.paste(im,(x,y));draw.text((x+12,y+274),f"FRAME {frame:04d}  /  {frame/60:.2f}s",font=font,fill=(220,220,211))
out=a.output/"preview_contact_sheet.jpg";canvas.save(out,quality=91,subsampling=0)
print(f"PREVIEW_OK {out} frames={frames}")
