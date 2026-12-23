"""Resumable, full-resolution Cycles CPU frame renderer for the saved .blend."""
from __future__ import annotations
import argparse
from pathlib import Path
import sys
import bpy

# Blender CLI passes script arguments after `--`; the installed bpy Python used
# by the local sandbox passes them directly. Support both execution modes.
argv=sys.argv[sys.argv.index("--")+1:] if "--" in sys.argv else sys.argv[1:]
p=argparse.ArgumentParser()
p.add_argument("--project",type=Path,required=True)
p.add_argument("--frames",type=Path,required=True)
p.add_argument("--start",type=int,default=1)
p.add_argument("--end",type=int,default=3480)
p.add_argument("--samples",type=int,default=None)
p.add_argument("--width",type=int,default=2560)
p.add_argument("--height",type=int,default=1440)
p.add_argument("--frame-retries",type=int,default=3,help="Additional attempts per frame after a render error")
a=p.parse_args(argv)
a.project=a.project.resolve();a.frames=a.frames.resolve();a.frames.mkdir(parents=True,exist_ok=True)
bpy.ops.wm.open_mainfile(filepath=str(a.project))
s=bpy.context.scene
s.render.engine="CYCLES"
s.cycles.device="CPU"
s.cycles.threads_mode="FIXED";s.cycles.threads=2
if a.samples is not None:s.cycles.samples=a.samples
# Efficient final profile for the native-resolution CPU render: the scene is
# matte Minecraft voxel geometry, with no reflective/transmissive effects.
# One sample plus denoising and bounded bounce depths cuts ray traversal while
# retaining the original UV textures, skins, geometry and image dimensions.
s.cycles.use_denoising=True
s.cycles.max_bounces=4
s.cycles.diffuse_bounces=1
s.cycles.glossy_bounces=1
s.cycles.transmission_bounces=0
s.cycles.volume_bounces=0
s.cycles.transparent_max_bounces=4
s.render.resolution_x=a.width;s.render.resolution_y=a.height;s.render.resolution_percentage=100
s.render.image_settings.file_format="PNG";s.render.image_settings.color_mode="RGBA"
s.render.image_settings.color_depth="8";s.render.film_transparent=False
s.render.filepath=str(a.frames/"frame_")
s.render.use_file_extension=True
for frame in range(a.start,a.end+1):
    path=a.frames/f"frame_{frame:04d}.png"
    valid=False
    if path.exists() and path.stat().st_size>1024:
        try:
            from PIL import Image
            with Image.open(path) as im:
                valid=im.size==(a.width,a.height) and im.format=="PNG"
                if valid: im.verify()
        except Exception:
            valid=False
    if valid:
        continue
    last_error=None
    for attempt in range(1,a.frame_retries+2):
        try:
            s.frame_set(frame)
            s.render.filepath=str((a.frames/f"frame_{frame:04d}").resolve())
            bpy.ops.render.render(write_still=True)
            if not path.exists() or path.stat().st_size<=1024:
                raise RuntimeError(f"Render failed or produced an empty frame: {path}")
            from PIL import Image
            with Image.open(path) as im:
                if im.size!=(a.width,a.height):
                    raise RuntimeError(f"Wrong image dimensions for {path}: {im.size}")
                im.verify()
            last_error=None
            if attempt>1:
                print(f"FRAME_RECOVERED {frame}/{a.end} attempt={attempt}",flush=True)
            break
        except Exception as exc:
            last_error=exc
            try: path.unlink(missing_ok=True)
            except OSError: pass
            print(f"FRAME_RETRY {frame}/{a.end} attempt={attempt}/{a.frame_retries+1} error={exc!r}",flush=True)
    if last_error is not None:
        raise RuntimeError(f"Frame {frame} failed after {a.frame_retries+1} attempts") from last_error
    if frame%10==1 or frame==a.end:
        print(f"FRAME_OK {frame}/{a.end} {path.stat().st_size} bytes",flush=True)
print(f"RENDER_COMPLETE frames={a.end-a.start+1} range={a.start}-{a.end} output={a.frames}",flush=True)
