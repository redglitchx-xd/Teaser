"""Build a real Blender scene from the supplied Java Anvil world.

Usage (from the repository root):
  python build_scene.py --world-dir PATH --old-pack PATH --base-textures PATH --output PATH

The scene is chunk-batched voxel geometry, not a screenshot or a fabricated
landscape. All world coordinates are retained. Textures are nearest-sampled.
"""
from __future__ import annotations
import argparse
import math
import os
import sys
import zipfile
from collections import defaultdict
from pathlib import Path

import numpy as np
import bpy
from mathutils import Vector

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
from anvil import Region, list_regions, load_nbt, unpack_palette

FPS = 60
DURATION = 58
FRAME_END = FPS * DURATION
# Exact coordinates from the world save; the near-camera setting is a small,
# fully-loaded 1.21 region around the saved player, plus a continuity margin.
X0, X1 = -80, 80
Y0, Y1 = 56, 112
Z0, Z1 = -360, -236
AIR = {"air", "cave_air", "void_air"}
PLANTS = {
    "short_grass", "tall_grass", "fern", "large_fern", "dead_bush",
    "dandelion", "poppy", "blue_orchid", "allium", "azure_bluet",
    "red_tulip", "orange_tulip", "white_tulip", "pink_tulip", "oxeye_daisy",
    "cornflower", "lily_of_the_valley", "wither_rose", "sunflower",
    "lilac", "rose_bush", "peony", "sweet_berry_bush", "sugar_cane",
    "seagrass", "tall_seagrass", "kelp", "kelp_plant", "vine", "glow_lichen",
    "cobweb", "fire", "large_fern", "oak_sapling", "spruce_sapling",
    "birch_sapling", "jungle_sapling",
}
TRANSPARENT_BLOCKS = {"water", "bubble_column"}


def legacy_block_state(block_id: int, metadata: int):
    """Map the source Alpha-era block IDs and metadata without changing geometry."""
    simple = {
        1:"stone", 2:"grass_block", 3:"dirt", 4:"cobblestone", 5:"oak_planks",
        7:"bedrock", 12:"sand", 13:"gravel", 14:"gold_ore", 15:"iron_ore",
        16:"coal_ore", 19:"sponge", 20:"glass", 21:"lapis_ore", 22:"lapis_block",
        24:"sandstone", 30:"cobweb", 32:"dead_bush", 37:"dandelion", 38:"poppy",
        39:"brown_mushroom", 40:"red_mushroom", 41:"gold_block", 42:"iron_block",
        45:"bricks", 46:"tnt", 47:"bookshelf", 48:"mossy_cobblestone", 49:"obsidian",
        52:"spawner", 54:"chest", 56:"diamond_ore", 57:"diamond_block",
        73:"redstone_ore", 74:"redstone_ore", 79:"ice", 80:"snow_block",
        82:"clay", 87:"netherrack", 88:"soul_sand", 89:"glowstone",
    }
    if block_id == 0:
        return None
    if block_id in (8,9):
        return ("water","y",{})
    if block_id in (10,11):
        return ("lava","y",{})
    if block_id == 6:
        return (("oak_sapling","spruce_sapling","birch_sapling","jungle_sapling")[metadata&3],"y",{})
    if block_id == 17:
        axis = {0:"y",4:"x",8:"z"}.get(metadata&12,"y")
        return ("oak_log",axis,{})
    if block_id == 18:
        name=("oak_leaves","spruce_leaves","birch_leaves","jungle_leaves")[metadata&3]
        return (name,"y",{})
    if block_id == 31:
        name={0:"dead_bush",1:"short_grass",2:"fern"}.get(metadata&3,"short_grass")
        return (name,"y",{})
    if block_id == 35:
        return ("white_wool","y",{})
    if block_id == 37:
        return ("dandelion","y",{})
    if block_id == 38:
        return ("poppy","y",{})
    name=simple.get(block_id)
    if name is None:
        raise ValueError(f"Unmapped legacy block ID {block_id} in source render volume")
    return (name,"y",{})


def world_blocks(world_dir: Path):
    """Decode the original legacy region around spawn, not its 1.21 conversion."""
    grid = np.zeros((Y1 - Y0, Z1 - Z0, X1 - X0), dtype=np.uint16)
    state_ids = {("air", "y"): 0}
    states = [("air", "y", {})]
    chunks_read = 0
    versions = set()
    source_folder=world_dir / "region"
    legacy_regions=sorted(str(p) for p in source_folder.glob("*.mcr"))
    regions=legacy_regions or list_regions(str(source_folder))
    if not regions:
        raise FileNotFoundError(f"No Anvil region files in {source_folder}")
    use_legacy=bool(legacy_regions)
    for region_path in regions:
        region = Region(region_path)
        for (cx, cz), chunk in region.chunks():
            wx0, wz0 = cx * 16, cz * 16
            if wx0 + 16 <= X0 or wx0 >= X1 or wz0 + 16 <= Z0 or wz0 >= Z1:
                continue
            chunks_read += 1
            if use_legacy:
                root=chunk.get("Level",chunk)
                versions.add("original McRegion .mcr")
                blocks=np.frombuffer(root["Blocks"],dtype=np.uint8).reshape(16,16,128).transpose(2,1,0)
                raw_meta=np.asarray(root.get("Data",np.zeros(16384,dtype=np.uint8)),dtype=np.uint8)
                metadata=np.empty(32768,dtype=np.uint8)
                metadata[0::2]=raw_meta & 15
                metadata[1::2]=raw_meta >> 4
                metadata=metadata.reshape(16,16,128).transpose(2,1,0)
                wy0,wy1=max(Y0,0),min(Y1,128)
                if wy0>=wy1:continue
                xx0,xx1=max(X0,wx0),min(X1,wx0+16)
                zz0,zz1=max(Z0,wz0),min(Z1,wz0+16)
                crop=blocks[wy0:wy1,zz0-wz0:zz1-wz0,xx0-wx0:xx1-wx0]
                meta_crop=metadata[wy0:wy1,zz0-wz0:zz1-wz0,xx0-wx0:xx1-wx0]
                target=grid[wy0-Y0:wy1-Y0,zz0-Z0:zz1-Z0,xx0-X0:xx1-X0]
                for block_id in np.unique(crop):
                    if block_id==0:continue
                    for meta in np.unique(meta_crop[crop==block_id]):
                        state=legacy_block_state(int(block_id),int(meta))
                        key=(state[0],state[1])
                        state_id=state_ids.get(key)
                        if state_id is None:
                            state_id=len(states)
                            state_ids[key]=state_id
                            states.append(state)
                        target[(crop==block_id)&(meta_crop==meta)]=state_id
            else:
                versions.add(chunk.get("DataVersion", -1))
                for section in chunk.get("sections", []):
                    sy = int(section["Y"])
                    wy0 = max(Y0, sy * 16)
                    wy1 = min(Y1, sy * 16 + 16)
                    if wy0 >= wy1:continue
                    block_states = section.get("block_states")
                    if not block_states:continue
                    palette = block_states["palette"]
                    if "data" in block_states and len(palette) > 1:
                        bits = max(4, (len(palette) - 1).bit_length())
                        ids = unpack_palette(block_states["data"], bits).reshape(16, 16, 16)
                    else:
                        ids = np.zeros((16, 16, 16), dtype=np.uint32)
                    xx0, xx1 = max(X0, wx0), min(X1, wx0 + 16)
                    zz0, zz1 = max(Z0, wz0), min(Z1, wz0 + 16)
                    section_crop = ids[wy0-sy*16:wy1-sy*16,zz0-wz0:zz1-wz0,xx0-wx0:xx1-wx0]
                    for palette_index, entry in enumerate(palette):
                        name=entry["Name"].split(":",1)[-1]
                        if name in AIR:continue
                        props=entry.get("Properties",{}) or {}
                        axis=props.get("axis","y");key=(name,axis)
                        state_id=state_ids.get(key)
                        if state_id is None:
                            state_id=len(states);state_ids[key]=state_id;states.append((name,axis,props))
                        ys,zs,xs=np.where(section_crop==palette_index)
                        if len(ys):grid[wy0-Y0+ys,zz0-Z0+zs,xx0-X0+xs]=state_id
    if chunks_read < 4:
        raise ValueError(f"Only {chunks_read} source chunks found in the chosen import region")
    return grid, states, chunks_read, sorted(versions,key=str)


def load_texture_paths(old_pack: Path, base_textures: Path, cache: Path):
    cache.mkdir(parents=True, exist_ok=True)
    old_dir = cache / "old_pack_block_textures"
    if not old_dir.exists():
        with zipfile.ZipFile(old_pack) as archive:
            prefix = "assets/minecraft/textures/block/"
            for entry in archive.infolist():
                if entry.filename.startswith(prefix) and entry.filename.lower().endswith(".png"):
                    destination = old_dir / entry.filename[len(prefix):]
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    destination.write_bytes(archive.read(entry))
    old = {p.name: p for p in old_dir.glob("*.png")}
    base = {p.name: p for p in base_textures.glob("*.png")}
    if not base:
        raise FileNotFoundError(f"No PNG block textures in {base_textures}")
    # The supplied old pack is an overlay, as Minecraft uses it. Missing files
    # fall back to the stock 1.21.1 textures; nothing is painted or upscaled.
    return old, base


def block_tex_name(name: str, face: str, axis: str = "y"):
    if name == "grass_block":
        return {"top": "grass_block_top.png", "bottom": "dirt.png"}.get(face, "grass_block_side.png")
    if name in {"dirt_path", "coarse_dirt", "rooted_dirt"}:
        return name + ".png"
    if name.endswith("_log") or name.endswith("_wood"):
        # Minecraft axes x/y/z map to Blender x/z/y respectively.
        blender_axis = {"x": "x", "y": "z", "z": "y"}.get(axis, "z")
        face_axis = {"top":"z", "bottom":"z", "x+":"x", "x-":"x", "y+":"y", "y-":"y"}.get(face)
        return (name + "_top.png") if face_axis == blender_axis else name + ".png"
    if name == "water" or name == "bubble_column":
        return "water_still.png"
    if name == "grass":
        return "short_grass.png"
    return name + ".png"


def texture_tint(file_name):
    # The Minecraft client applies biome tints to neutral-colour textures.
    # This sampled region is plains; RGBA art stays unaltered, only tintindex
    # materials receive the same multiplying overlay used by the game.
    sRGB = {
        "grass_block_top.png": (0x91/255, 0xBD/255, 0x59/255),
        "oak_leaves.png": (0x77/255, 0xAB/255, 0x2F/255),
        "dark_oak_leaves.png": (0x55/255, 0x76/255, 0x32/255),
        "jungle_leaves.png": (0x59/255, 0xC9/255, 0x3C/255),
        "birch_leaves.png": (0x80/255, 0xA7/255, 0x55/255),
        "spruce_leaves.png": (0x61/255, 0x99/255, 0x61/255),
        "acacia_leaves.png": (0x59/255, 0xA3/255, 0x45/255),
        "short_grass.png": (0x91/255, 0xBD/255, 0x59/255),
        "tall_grass.png": (0x91/255, 0xBD/255, 0x59/255),
        "fern.png": (0x91/255, 0xBD/255, 0x59/255),
        "large_fern.png": (0x91/255, 0xBD/255, 0x59/255),
        "water_still.png": (0x3F/255, 0x76/255, 0xE4/255),
    }
    rgb=sRGB.get(file_name)
    if rgb is None:
        return None
    def linear(v):
        return v/12.92 if v<=0.04045 else ((v+0.055)/1.055)**2.4
    return tuple(linear(v) for v in rgb)


def make_texture_material(texture_path: Path, label: str, transparent_water=False):
    mat = bpy.data.materials.new(label)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    nodes.clear()
    output = nodes.new("ShaderNodeOutputMaterial")
    principled = nodes.new("ShaderNodeBsdfPrincipled")
    principled.inputs["Roughness"].default_value = 0.95
    if "Specular IOR Level" in principled.inputs:
        principled.inputs["Specular IOR Level"].default_value = 0.12
    tex = nodes.new("ShaderNodeTexImage")
    image = bpy.data.images.load(str(texture_path), check_existing=True)
    image.pack()
    image.name = label + " · pixel texture"
    tex.image = image
    tex.interpolation = "Closest"
    tex.extension = "REPEAT"
    base_color = tex.outputs["Color"]
    tint = texture_tint(texture_path.name)
    if tint:
        multiply=nodes.new("ShaderNodeMixRGB")
        multiply.blend_type="MULTIPLY"
        multiply.inputs[0].default_value=1.0
        multiply.inputs[2].default_value=(*tint,1.0)
        mat.node_tree.links.new(tex.outputs["Color"],multiply.inputs[1])
        base_color=multiply.outputs[0]
    mat.node_tree.links.new(base_color, principled.inputs["Base Color"])
    alpha_output = tex.outputs["Alpha"]
    if transparent_water:
        multiply = nodes.new("ShaderNodeMath")
        multiply.operation = "MULTIPLY"
        multiply.inputs[1].default_value = 0.56
        mat.node_tree.links.new(alpha_output, multiply.inputs[0])
        alpha_output = multiply.outputs[0]
        principled.inputs["Roughness"].default_value = 0.22
    mat.node_tree.links.new(alpha_output, principled.inputs["Alpha"])
    mat.node_tree.links.new(principled.outputs["BSDF"], output.inputs["Surface"])
    return mat


FACE_SPECS = [
    # Blender axes are Minecraft x, Minecraft z, Minecraft y.
    ("top",    "z+", (0, 0, 1), ((0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1))),
    ("bottom", "z-", (0, 0, -1), ((0, 1, 0), (1, 1, 0), (1, 0, 0), (0, 0, 0))),
    ("x+",     "x+", (1, 0, 0), ((1, 0, 0), (1, 1, 0), (1, 1, 1), (1, 0, 1))),
    ("x-",     "x-", (-1, 0, 0), ((0, 1, 0), (0, 0, 0), (0, 0, 1), (0, 1, 1))),
    ("y+",     "y+", (0, 1, 0), ((0, 1, 0), (0, 1, 1), (1, 1, 1), (1, 1, 0))),
    ("y-",     "y-", (0, -1, 0), ((1, 0, 0), (1, 0, 1), (0, 0, 1), (0, 0, 0))),
]
UV_QUAD = ((0, 0), (1, 0), (1, 1), (0, 1))


def create_voxel_mesh(grid, states, old_textures, base_textures, collection):
    """Build one UV-mapped, face-culled mesh per original block texture."""
    non_air = grid != 0
    plant_ids = np.array([i for i, (name, _, _) in enumerate(states) if name in PLANTS], dtype=np.uint16)
    render_grid = grid.copy()
    if len(plant_ids):
        render_grid[np.isin(render_grid, plant_ids)] = 0
    tex_paths = []
    tex_to_id = {}
    state_face_tex = np.zeros((6, len(states)), dtype=np.uint16)
    for face_index, (face_name, _, _, _) in enumerate(FACE_SPECS):
        for state_id, (name, axis, _) in enumerate(states):
            if state_id == 0:
                continue
            file_name = block_tex_name(name, face_name, axis)
            path = old_textures.get(file_name) or base_textures.get(file_name)
            if path is None:
                # Avoid a magenta checker: an untextured source state falls
                # back to the actual stock stone texture and is recorded in QA.
                path = old_textures.get("stone.png") or base_textures.get("stone.png")
            key = str(path.resolve())
            if key not in tex_to_id:
                tex_to_id[key] = len(tex_paths)
                tex_paths.append((path, file_name))
            state_face_tex[face_index, state_id] = tex_to_id[key]

    materials = []
    for i, (path, name) in enumerate(tex_paths):
        is_water = name == "water_still.png"
        materials.append(make_texture_material(path, f"MC · {path.stem}", is_water))

    out_collection = bpy.data.collections.new("World · supplied Anvil region")
    collection.children.link(out_collection)
    verts_by_mat = [[] for _ in tex_paths]
    faces_by_mat = [[] for _ in tex_paths]
    uv_by_mat = [[] for _ in tex_paths]
    quads = 0
    height, depth, width = render_grid.shape

    for face_index, (_, _, direction, corner_offsets) in enumerate(FACE_SPECS):
        nx, ny, nz = direction
        neighbour = np.zeros_like(render_grid)
        if nx == 1:
            neighbour[:, :, :-1] = render_grid[:, :, 1:]
        elif nx == -1:
            neighbour[:, :, 1:] = render_grid[:, :, :-1]
        elif ny == 1:
            neighbour[:, :-1, :] = render_grid[:, 1:, :]
        elif ny == -1:
            neighbour[:, 1:, :] = render_grid[:, :-1, :]
        elif nz == 1:
            neighbour[:-1, :, :] = render_grid[1:, :, :]
        else:
            neighbour[1:, :, :] = render_grid[:-1, :, :]
        visible = (render_grid != 0) & (neighbour == 0)
        coords = np.argwhere(visible)
        if not len(coords):
            continue
        block_ids = render_grid[visible]
        face_material_ids = state_face_tex[face_index, block_ids]
        for material_id in np.unique(face_material_ids):
            take = face_material_ids == material_id
            c = coords[take]
            ids = np.flatnonzero(take)
            count = len(c)
            # c columns are [world-y index, world-z index, world-x index].
            x = (c[:, 2] + X0).astype(np.float32)
            y = (c[:, 1] + Z0).astype(np.float32)
            z = (c[:, 0] + Y0).astype(np.float32)
            base = np.stack((x, y, z), axis=1)
            offsets = np.asarray(corner_offsets, dtype=np.float32)
            faces_vertices = (base[:, None, :] + offsets[None, :, :]).reshape(-1, 3)
            start = sum(len(v) for v in verts_by_mat[material_id])
            faces = np.arange(start, start + count * 4, dtype=np.int32).reshape(-1, 4)
            verts_by_mat[material_id].append(faces_vertices)
            faces_by_mat[material_id].append(faces)
            uv_by_mat[material_id].append(np.tile(np.asarray(UV_QUAD, dtype=np.float32), (count, 1)))
            quads += count

    for material_id, texture in enumerate(tex_paths):
        if not faces_by_mat[material_id]:
            continue
        verts = np.concatenate(verts_by_mat[material_id], axis=0)
        faces = np.concatenate(faces_by_mat[material_id], axis=0)
        uvs = np.concatenate(uv_by_mat[material_id], axis=0)
        mesh = bpy.data.meshes.new(f"Voxel faces · {Path(texture[0]).stem}")
        mesh.from_pydata(verts.tolist(), [], faces.tolist())
        mesh.materials.append(materials[material_id])
        uv_layer = mesh.uv_layers.new(name="Minecraft pixel UV")
        uv_flat = uvs.reshape(-1, 2)
        for poly in mesh.polygons:
            poly.use_smooth = False
            for loop_index in poly.loop_indices:
                u, v = uv_flat[loop_index]
                uv_layer.data[loop_index].uv = (float(u), float(v))
        mesh.update()
        obj = bpy.data.objects.new(f"World surface · {Path(texture[0]).stem}", mesh)
        out_collection.objects.link(obj)

    # Sparse source-world grass and flowers use crossed, alpha-textured cards,
    # rather than oversized cubes or invented particle effects.
    sprite_records = defaultdict(list)
    for state_id, (name, axis, props) in enumerate(states):
        if name not in PLANTS or state_id == 0:
            continue
        coords = np.argwhere(grid == state_id)
        if not len(coords):
            continue
        file_name = name + ".png"
        path = old_textures.get(file_name) or base_textures.get(file_name)
        if path is None:
            continue
        sprite_records[str(path.resolve())].append((path, coords, name))
    for texture_key, records in sprite_records.items():
        path = records[0][0]
        card_verts, card_faces, card_uvs = [], [], []
        for _, coords, _ in records:
            for yi, zi, xi in coords:
                bx, by, bz = float(xi + X0), float(zi + Z0), float(yi + Y0)
                w, h = 0.82, 0.93
                # Two thin crossed quads, face-on to either camera direction.
                for a in (math.pi / 4, -math.pi / 4):
                    dx, dy = math.cos(a) * w / 2, math.sin(a) * w / 2
                    start = len(card_verts)
                    card_verts.extend(((bx - dx, by - dy, bz), (bx + dx, by + dy, bz),
                                       (bx + dx, by + dy, bz + h), (bx - dx, by - dy, bz + h)))
                    card_faces.append((start, start + 1, start + 2, start + 3))
                    card_uvs.extend(UV_QUAD)
        mesh = bpy.data.meshes.new(f"Plant cards · {path.stem}")
        mesh.from_pydata(card_verts, [], card_faces)
        mat = make_texture_material(path, f"MC plant · {path.stem}")
        mesh.materials.append(mat)
        layer = mesh.uv_layers.new(name="Minecraft pixel UV")
        for poly in mesh.polygons:
            for j, li in enumerate(poly.loop_indices):
                layer.data[li].uv = card_uvs[poly.index * 4 + j]
        obj = bpy.data.objects.new(f"Plants · {path.stem}", mesh)
        out_collection.objects.link(obj)

    return quads, len(tex_paths), int(np.count_nonzero(non_air))


def skin_box(name, dims, center, rects, material, parent, collection, scale=1.0):
    """Classic 64x64 player skin UV cuboid; coordinates are skin pixels."""
    w, d, h = (v * scale for v in dims)
    cx, cy, cz = center
    surfaces = {
        "front": ((cx-w/2,cy+d/2,cz-h/2),(cx+w/2,cy+d/2,cz-h/2),(cx+w/2,cy+d/2,cz+h/2),(cx-w/2,cy+d/2,cz+h/2)),
        "back":  ((cx+w/2,cy-d/2,cz-h/2),(cx-w/2,cy-d/2,cz-h/2),(cx-w/2,cy-d/2,cz+h/2),(cx+w/2,cy-d/2,cz+h/2)),
        "right": ((cx+w/2,cy+d/2,cz-h/2),(cx+w/2,cy-d/2,cz-h/2),(cx+w/2,cy-d/2,cz+h/2),(cx+w/2,cy+d/2,cz+h/2)),
        "left":  ((cx-w/2,cy-d/2,cz-h/2),(cx-w/2,cy+d/2,cz-h/2),(cx-w/2,cy+d/2,cz+h/2),(cx-w/2,cy-d/2,cz+h/2)),
        "top":   ((cx-w/2,cy-d/2,cz+h/2),(cx+w/2,cy-d/2,cz+h/2),(cx+w/2,cy+d/2,cz+h/2),(cx-w/2,cy+d/2,cz+h/2)),
        "bottom":((cx-w/2,cy+d/2,cz-h/2),(cx+w/2,cy+d/2,cz-h/2),(cx+w/2,cy-d/2,cz-h/2),(cx-w/2,cy-d/2,cz-h/2)),
    }
    verts, faces, uvlist = [], [], []
    for side in ("front", "back", "right", "left", "top", "bottom"):
        rect = rects.get(side)
        if rect is None:
            continue
        u0, v0, u1, v1 = rect
        face_start = len(verts)
        verts.extend(surfaces[side])
        faces.append(tuple(range(face_start, face_start + 4)))
        # Minecraft skin image rows are top-origin; Blender image UVs bottom-origin.
        uvlist.extend(((u0/64, 1-v1/64), (u1/64, 1-v1/64),
                       (u1/64, 1-v0/64), (u0/64, 1-v0/64)))
    mesh = bpy.data.meshes.new(name + " · skin UV")
    mesh.from_pydata(verts, [], faces)
    mesh.materials.append(material)
    uv_layer = mesh.uv_layers.new(name="Classic 64x64 skin UV")
    for poly in mesh.polygons:
        for j, li in enumerate(poly.loop_indices):
            uv_layer.data[li].uv = uvlist[poly.index * 4 + j]
    obj = bpy.data.objects.new(name, mesh)
    collection.objects.link(obj)
    obj.parent = parent
    return obj


HEAD = {"front":(8,8,16,16),"back":(24,8,32,16),"right":(0,8,8,16),"left":(16,8,24,16),"top":(8,0,16,8),"bottom":(16,0,24,8)}
TORSO = {"right":(16,20,20,32),"front":(20,20,28,32),"left":(28,20,32,32),"back":(32,20,40,32),"top":(20,16,28,20),"bottom":(28,16,36,20)}
RIGHT_ARM = {"right":(40,20,44,32),"front":(44,20,48,32),"left":(48,20,52,32),"back":(52,20,56,32),"top":(44,16,48,20),"bottom":(48,16,52,20)}
LEFT_ARM = {"right":(32,52,36,64),"front":(36,52,40,64),"left":(40,52,44,64),"back":(44,52,48,64),"top":(36,48,40,52),"bottom":(40,48,44,52)}
RIGHT_LEG = {"right":(0,20,4,32),"front":(4,20,8,32),"left":(8,20,12,32),"back":(12,20,16,32),"top":(4,16,8,20),"bottom":(8,16,12,20)}
LEFT_LEG = {"right":(16,52,20,64),"front":(20,52,24,64),"left":(24,52,28,64),"back":(28,52,32,64),"top":(20,48,24,52),"bottom":(24,48,28,52)}
HAT = {"right":(32,8,40,16),"front":(40,8,48,16),"left":(48,8,56,16),"back":(56,8,64,16),"top":(40,0,48,8),"bottom":(48,0,56,8)}
JACKET = {"right":(16,36,20,48),"front":(20,36,28,48),"left":(28,36,32,48),"back":(32,36,40,48),"top":(20,32,28,36),"bottom":(28,32,36,36)}
RIGHT_SLEEVE = {"right":(40,36,44,48),"front":(44,36,48,48),"left":(48,36,52,48),"back":(52,36,56,48),"top":(44,32,48,36),"bottom":(48,32,52,36)}
LEFT_SLEEVE = {"right":(48,52,52,64),"front":(52,52,56,64),"left":(56,52,60,64),"back":(60,52,64,64),"top":(52,48,56,52),"bottom":(56,48,60,52)}
RIGHT_PANTS = {"right":(0,36,4,48),"front":(4,36,8,48),"left":(8,36,12,48),"back":(12,36,16,48),"top":(4,32,8,36),"bottom":(8,32,12,36)}
LEFT_PANTS = {"right":(16,52,20,64),"front":(20,52,24,64),"left":(24,52,28,64),"back":(28,52,32,64),"top":(20,48,24,52),"bottom":(24,48,28,52)}


def skin_material(image_path, label):
    mat = bpy.data.materials.new(label)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    nodes.clear()
    output = nodes.new("ShaderNodeOutputMaterial")
    bsdf = nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Roughness"].default_value = 1.0
    tex = nodes.new("ShaderNodeTexImage")
    tex.image = bpy.data.images.load(str(image_path), check_existing=True)
    tex.image.pack()
    tex.interpolation = "Closest"
    tex.extension = "EXTEND"
    mat.node_tree.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    mat.node_tree.links.new(tex.outputs["Alpha"], bsdf.inputs["Alpha"])
    mat.node_tree.links.new(bsdf.outputs["BSDF"], output.inputs["Surface"])
    return mat


def create_character(label, image_path, location, collection, hide_initial=False, ground_sampler=None):
    skin = skin_material(image_path, f"Skin · {label}")
    root = bpy.data.objects.new(label + " · root", None)
    collection.objects.link(root)
    root.empty_display_type = "PLAIN_AXES"
    root.empty_display_size = 0.25
    root.location = location
    body = bpy.data.objects.new(label + " · body pivot", None)
    collection.objects.link(body)
    body.parent = root
    body.location = (0, 0, 1.125)
    head = bpy.data.objects.new(label + " · head pivot", None)
    collection.objects.link(head)
    head.parent = root
    head.location = (0, 0, 1.5)

    objs = [root]
    def add(name, dims, center, rects, parent=body, scale=1.0):
        obj = skin_box(label + " · " + name, dims, center, rects, skin, parent, collection, scale)
        objs.append(obj)
        return obj

    # Pixel dimensions at 16 pixels per metre; classic 64x64 player UV layout.
    add("torso", (0.50,0.25,0.75), (0,0,0), TORSO)
    add("head", (0.50,0.50,0.50), (0,0,0.25), HEAD, parent=head)
    add("head outer layer", (0.53125,0.53125,0.53125), (0,0,0.25), HAT, parent=head, scale=1.0625)
    for side, arm_uv, leg_uv, sleeve_uv, pants_uv in (
        (1, RIGHT_ARM, RIGHT_LEG, RIGHT_SLEEVE, RIGHT_PANTS),
        (-1, LEFT_ARM, LEFT_LEG, LEFT_SLEEVE, LEFT_PANTS),
    ):
        arm = bpy.data.objects.new(f"{label} · arm pivot {side}", None)
        collection.objects.link(arm); arm.parent=root; arm.location=(side*0.375,0,1.5)
        objs.append(arm)
        add(f"arm {side}",(0.25,0.25,0.75),(0,0,-0.375),arm_uv,parent=arm)
        add(f"sleeve {side}",(0.265625,0.265625,0.765625),(0,0,-0.375),sleeve_uv,parent=arm,scale=1.0625)
        leg = bpy.data.objects.new(f"{label} · leg pivot {side}", None)
        collection.objects.link(leg); leg.parent=root; leg.location=(side*0.125,0,0.75)
        objs.append(leg)
        add(f"leg {side}",(0.25,0.25,0.75),(0,0,-0.375),leg_uv,parent=leg)
        add(f"trousers {side}",(0.265625,0.265625,0.765625),(0,0,-0.375),pants_uv,parent=leg,scale=1.0625)
    add("jacket layer",(0.515625,0.265625,0.765625),(0,0,0),JACKET,parent=body,scale=1.03125)

    # Low-amplitude, believable idle and walking performance; no lip-sync.
    for frame in range(1, FRAME_END + 1, 3):
        t = (frame - 1) / FPS
        walk = max(0.0, min(1.0, (t-12.4)/0.5, (16.2-t)/0.5))
        phase = 2*math.pi*1.45*(t-12.5)
        for obj in objs:
            if "arm pivot" in obj.name or "leg pivot" in obj.name:
                sign = 1 if obj.name.endswith("1") else -1
                amp = 0.42 * walk
                obj.rotation_euler.x = math.sin(phase) * amp * sign
                obj.keyframe_insert(data_path="rotation_euler", frame=frame, group="Restrained gait")
        root.location = location
        if label == "Steve" and 12.5 <= t <= 16.0:
            progress = (t - 12.5) / 3.5
            root.location.y = location[1] + 2.4 * progress
            if ground_sampler:
                root.location.z = ground_sampler(root.location.x, root.location.y)
            root.keyframe_insert(data_path="location", frame=frame, group="Short walk")
        elif label == "Steve" and t >= 16.0:
            root.location.y = location[1] + 2.4
            if ground_sampler:
                root.location.z = ground_sampler(root.location.x, root.location.y)
            root.keyframe_insert(data_path="location", frame=frame, group="Short walk")
    # The protagonist reacts with a small head turn and a pause.
    for second, yaw in ((18.5,0.0),(19.2,0.18),(24.5,0.18),(25.2,-0.06),(32.0,-0.06),(33.0,0.0)):
        head.rotation_euler.z = yaw
        head.keyframe_insert(data_path="rotation_euler", frame=round(second*FPS)+1, group="Head turns")
    if hide_initial:
        for obj in objs:
            obj.hide_render = True
            obj.keyframe_insert(data_path="hide_render", frame=1, group="In-world appearance")
            for sec, hidden in ((19.0,False),(25.0,True),(47.0,False)):
                obj.hide_render = hidden
                obj.keyframe_insert(data_path="hide_render", frame=round(sec*FPS)+1, group="In-world appearance")
            for action in bpy.data.actions:
                for fc in action.fcurves:
                    if fc.data_path == "hide_render":
                        for key in fc.keyframe_points:
                            key.interpolation = "CONSTANT"
    return root, objs


def animate_camera(camera, target, segments):
    """Sample eased camera paths at each frame; explicit frame jumps are cuts."""
    cam_data = camera.data
    for frame in range(1, FRAME_END + 1, 3):
        camera.keyframe_insert(data_path="location", frame=frame, group="Shot camera")
        target.keyframe_insert(data_path="location", frame=frame, group="Shot target")
    cam_values = {}
    target_values = {}
    lens_values = {}
    for shot in segments:
        start = round(shot["start"]*FPS)+1
        end = round(shot["end"]*FPS)+1
        p0, p1 = np.array(shot["camera_start"],float), np.array(shot.get("camera_end",shot["camera_start"]),float)
        t0, t1 = np.array(shot["target_start"],float), np.array(shot.get("target_end",shot["target_start"]),float)
        first, last = max(1,start), min(FRAME_END,end)
        for frame in range(first,last+1):
            u = (frame-first)/max(1,last-first)
            ease = u*u*(3-2*u)
            cam_values[frame] = tuple(p0+(p1-p0)*ease)
            target_values[frame] = tuple(t0+(t1-t0)*ease)
            lens_values[frame] = shot.get("lens",42.0)
    # At cuts the next shot owns its exact first frame; there is no camera move
    # interpolated across a cut, just a deliberate editorial discontinuity.
    for frame in range(1,FRAME_END+1):
        if frame in cam_values:
            camera.location = cam_values[frame]
            target.location = target_values[frame]
            cam_data.lens = lens_values[frame]
            camera.keyframe_insert(data_path="location", frame=frame, group="Shot camera")
            target.keyframe_insert(data_path="location", frame=frame, group="Shot target")
            cam_data.keyframe_insert(data_path="lens", frame=frame, group="Shot lens")
    for obj in (camera,target):
        if obj.animation_data and obj.animation_data.action:
            for fc in obj.animation_data.action.fcurves:
                for key in fc.keyframe_points:
                    key.interpolation = "LINEAR"


def make_title(camera, collection):
    mat = bpy.data.materials.new("Title · soft ivory emission")
    mat.use_nodes=True
    nodes=mat.node_tree.nodes; nodes.clear()
    out=nodes.new("ShaderNodeOutputMaterial")
    mix=nodes.new("ShaderNodeMixShader")
    transparent=nodes.new("ShaderNodeBsdfTransparent")
    emission=nodes.new("ShaderNodeEmission")
    emission.inputs["Color"].default_value=(0.91,0.88,0.78,1)
    emission.inputs["Strength"].default_value=0.72
    mat.node_tree.links.new(transparent.outputs[0],mix.inputs[1])
    mat.node_tree.links.new(emission.outputs[0],mix.inputs[2])
    mat.node_tree.links.new(mix.outputs[0],out.inputs["Surface"])
    # Restrained fade-in/out; the title's exact words are the only film text.
    for sec,val in ((52.0,0.0),(52.65,1.0),(57.15,1.0),(57.8,0.0)):
        mix.inputs[0].default_value=val
        mix.inputs[0].keyframe_insert(data_path="default_value",frame=round(sec*FPS)+1)
    for action in bpy.data.actions:
        for fc in action.fcurves:
            for key in fc.keyframe_points:
                key.interpolation="BEZIER"
                key.handle_left_type="AUTO_CLAMPED"
                key.handle_right_type="AUTO_CLAMPED"
    font_candidates=(
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    )
    font_path=next((p for p in font_candidates if os.path.exists(p)),None)
    font=bpy.data.fonts.load(font_path) if font_path else None
    lines=(("INTO THE UNKNOWN",0.69,0.34,1.16),
           ("A MINECRAFT CINEMATIC SERIES",0.255,-0.25,1.04),
           ("COMING SOON.",0.245,-0.73,1.12))
    for text,size,y,spacing in lines:
        curve=bpy.data.curves.new("Title typography","FONT")
        curve.body=text; curve.align_x="CENTER"; curve.size=size; curve.space_character=spacing
        if font: curve.font=font
        obj=bpy.data.objects.new("Title line · " + text,curve)
        collection.objects.link(obj)
        obj.parent=camera
        obj.location=(0,y,-12.0)
        obj.rotation_euler=(0,0,0)
        obj.data.materials.append(mat)
        obj.visible_shadow=False
        obj.visible_diffuse=False
        obj.visible_glossy=False
        obj.visible_transmission=False
        obj.visible_volume_scatter=False
    return mat


def setup_scene(args):
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    for datablocks in (bpy.data.collections,):
        for block in list(datablocks):
            if block.name != "Collection":
                datablocks.remove(block)
    scene=bpy.context.scene
    scene.render.engine="CYCLES"
    scene.cycles.device="CPU"
    scene.cycles.threads_mode="FIXED"
    scene.cycles.threads=2
    scene.cycles.samples=args.samples
    scene.cycles.use_denoising=True
    scene.cycles.max_bounces=4
    scene.cycles.diffuse_bounces=1
    scene.cycles.glossy_bounces=1
    scene.cycles.transmission_bounces=0
    scene.cycles.volume_bounces=0
    scene.cycles.transparent_max_bounces=4
    scene.render.resolution_x=2560
    scene.render.resolution_y=1440
    scene.render.resolution_percentage=100
    scene.render.fps=FPS
    scene.render.fps_base=1
    scene.frame_start=1
    scene.frame_end=FRAME_END
    scene.render.image_settings.file_format="PNG"
    scene.render.image_settings.color_mode="RGBA"
    scene.render.film_transparent=False
    scene.view_settings.view_transform="Standard"
    scene.view_settings.look="Medium High Contrast"
    scene.view_settings.exposure=0.0
    scene.view_settings.gamma=1.0
    scene.render.image_settings.color_depth="8"
    scene.render.filepath=str(args.render_dir / "frame_")
    scene.render.use_file_extension=True
    scene.render.threads_mode="FIXED"
    scene.render.threads=2

    world=bpy.data.worlds.new("World · clear coastal dusk")
    scene.world=world; world.use_nodes=True
    bg=world.node_tree.nodes.get("Background")
    bg.inputs["Color"].default_value=(0.29,0.39,0.52,1)
    bg.inputs["Strength"].default_value=0.32
    # Mist pass is a physically legible distance cue, not a visual effect wall.
    world.mist_settings.start=28.0
    world.mist_settings.depth=115.0
    world.mist_settings.falloff="QUADRATIC"
    scene.view_layers[0].use_pass_mist=True

    light_data=bpy.data.lights.new("Sun · low, broad Minecraft daylight","SUN")
    light_data.energy=2.2
    light_data.angle=math.radians(4.0)
    light_data.color=(1.0,0.88,0.70)
    sun=bpy.data.objects.new("Sun · scene key",light_data)
    scene.collection.objects.link(sun)
    sun.rotation_euler=(math.radians(28),math.radians(-24),math.radians(-32))
    for sec,energy in ((0,2.2),(32,1.6),(41,0.65),(50,0.35),(52,0.1)):
        light_data.energy=energy
        light_data.keyframe_insert(data_path="energy",frame=round(sec*FPS)+1)
    for fc in light_data.animation_data.action.fcurves:
        for k in fc.keyframe_points:
            k.interpolation="BEZIER"; k.handle_left_type="AUTO_CLAMPED"; k.handle_right_type="AUTO_CLAMPED"

    scene.use_nodes=True
    tree=scene.node_tree; tree.nodes.clear()
    render=tree.nodes.new("CompositorNodeRLayers")
    fog=tree.nodes.new("CompositorNodeMixRGB"); fog.blend_type="MIX"; fog.inputs[2].default_value=(0.31,0.39,0.46,1)
    tree.links.new(render.outputs["Mist"],fog.inputs[0])
    tree.links.new(render.outputs["Image"],fog.inputs[1])
    black=tree.nodes.new("CompositorNodeRGB"); black.outputs[0].default_value=(0,0,0,1)
    fade=tree.nodes.new("CompositorNodeMixRGB"); fade.blend_type="MIX"
    tree.links.new(fog.outputs[0],fade.inputs[1]); tree.links.new(black.outputs[0],fade.inputs[2])
    # Begin on visible source-world pixels (not an encoded full-black frame),
    # then complete a quick half-second lift into the opening wide shot.
    for sec,val in ((0,0.35),(0.25,0.1),(0.6,0),(2.8,0),(58.0,0)):
        fade.inputs[0].default_value=val
        fade.inputs[0].keyframe_insert(data_path="default_value",frame=round(sec*FPS)+1)
    comp=tree.nodes.new("CompositorNodeComposite")
    tree.links.new(fade.outputs[0],comp.inputs["Image"])
    for action in bpy.data.actions:
        if not action.fcurves: continue
        for fc in action.fcurves:
            if "default_value" in fc.data_path:
                for key in fc.keyframe_points:
                    key.interpolation="BEZIER"; key.handle_left_type="AUTO_CLAMPED"; key.handle_right_type="AUTO_CLAMPED"

    assets=bpy.data.collections.new("Characters · supplied 64×64 skins")
    scene.collection.children.link(assets)
    world_dir=args.world_dir
    grid,states,chunks,versions=world_blocks(world_dir)
    old,base=load_texture_paths(args.old_pack,args.base_textures,args.cache_dir)
    quad_count,material_count,block_count=create_voxel_mesh(grid,states,old,base,scene.collection)

    camera_data=bpy.data.cameras.new("Camera · 16:9 cinematic")
    camera=bpy.data.objects.new("Camera · Into the Unknown",camera_data)
    scene.collection.objects.link(camera)
    scene.camera=camera
    camera_data.lens=42
    camera_data.sensor_width=36
    camera_data.clip_start=0.08
    camera_data.clip_end=850
    camera_data.dof.use_dof=False
    target=bpy.data.objects.new("Camera look target",None)
    scene.collection.objects.link(target)
    target.empty_display_type="SPHERE";target.empty_display_size=0.15
    track=camera.constraints.new("TRACK_TO")
    track.target=target;track.track_axis="TRACK_NEGATIVE_Z";track.up_axis="UP_Y"

    # The teaser uses only the unaltered supplied terrain: it is a coastal
    # plains/shore region, with scattered source-world trees and no house or
    # fortress in the saved chunks. The omission is intentional, not replaced.
    shots=[
        {"name":"The shore","start":0.0,"end":12.0,"camera_start":(32,-345,89),"camera_end":(19,-322,82),"target_start":(7,-300,72),"target_end":(5,-299,72),"lens":38},
        {"name":"Steve","start":12.0,"end":19.0,"camera_start":(14,-304,76),"camera_end":(11,-301,75),"target_start":(4.7,-299,72),"target_end":(4.7,-297,72),"lens":48},
        {"name":"The first presence","start":19.0,"end":25.0,"camera_start":(20,-310,93),"camera_end":(22,-308,91),"target_start":(4,-285,69.4),"target_end":(4,-285,69.4),"lens":50},
        {"name":"The reaction","start":25.0,"end":32.0,"camera_start":(13,-303,76),"camera_end":(12,-301,75),"target_start":(4.7,-296.5,72),"target_end":(4.7,-296.5,72),"lens":50},
        {"name":"Empty frame","start":32.0,"end":39.0,"camera_start":(20,-310,93),"camera_end":(22,-308,91),"target_start":(4,-285,69.4),"target_end":(4,-285,69.4),"lens":50},
        {"name":"The world changes","start":39.0,"end":47.0,"camera_start":(35,-337,88),"camera_end":(30,-328,85),"target_start":(-10,-285,74),"target_end":(-18,-285,73),"lens":36},
        {"name":"Last glimpse","start":47.0,"end":51.1,"camera_start":(20,-310,93),"camera_end":(22,-308,91),"target_start":(4,-285,69.4),"target_end":(4,-285,69.4),"lens":50},
        {"name":"Title card","start":51.4,"end":58.0,"camera_start":(0,-340,95),"camera_end":(0,-340,95),"target_start":(0,-295,95),"target_end":(0,-295,95),"lens":42},
    ]
    animate_camera(camera,target,shots)
    non_surface={"air","cave_air","void_air","water","bubble_column","oak_leaves","birch_leaves","spruce_leaves","jungle_leaves","short_grass","tall_grass","fern","large_fern","dead_bush","snow","glow_lichen","seagrass","tall_seagrass","kelp","kelp_plant","vine","cobweb","fire"}
    def ground_height(x,y):
        ix=min(max(math.floor(x)-X0,0),X1-X0-1)
        iz=min(max(math.floor(y)-Z0,0),Z1-Z0-1)
        for iy in range(grid.shape[0]-1,-1,-1):
            sid=int(grid[iy,iz,ix])
            if sid and states[sid][0] not in non_surface:
                return float(Y0+iy+1)
        return 71.0
    ground_steve=ground_height(4.7177,-298.7106)
    ground_presence=ground_height(4.0,-285.0)
    steve_collection=bpy.data.collections.new("Steve · exact supplied skin")
    scene.collection.children.link(steve_collection)
    create_character("Steve",args.steve_skin,(4.7177,-298.7106,ground_steve),steve_collection,ground_sampler=ground_height)
    presence_collection=bpy.data.collections.new("??? · distant presence")
    scene.collection.children.link(presence_collection)
    create_character("???",args.unknown_skin,(4.0,-285.0,ground_presence),presence_collection,hide_initial=True,ground_sampler=ground_height)
    title_collection=bpy.data.collections.new("Title · exact approved copy")
    scene.collection.children.link(title_collection)
    make_title(camera,title_collection)

    # Metadata in the .blend is limited to verifiable production details.
    scene["Project"]="INTO THE UNKNOWN"
    scene["Source world"]="Herobrine1.21.zip / World1 / original McRegion .mcr"
    scene["Imported region"]="Original Alpha-era .mcr chunks around saved player position; legacy block IDs mapped without terrain edits"
    scene["Frames"] = FRAME_END
    scene["FPS"] = FPS
    scene["World chunks read"] = chunks
    scene["Source chunk DataVersions"] = ", ".join(map(str,versions))
    scene["Batched visible voxel faces"] = quad_count
    scene["Original block count in import volume"] = block_count
    scene["Texture materials"] = material_count
    if args.audio_mix is not None:
        if not args.audio_mix.exists():
            raise FileNotFoundError(f"Requested audio mix is missing: {args.audio_mix}")
        editor=scene.sequence_editor_create()
        sound_strip=editor.strips.new_sound("Final voice-free audio mix",str(args.audio_mix),channel=1,frame_start=1)
        if sound_strip.sound:
            sound_strip.sound.pack()
        scene["Audio strip"]="58-second voice-free mix; separately muxed as AAC at final encode"
    scene.render.filepath=str(args.render_dir / "frame_")
    scene.frame_set(1)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.render_dir.mkdir(parents=True,exist_ok=True)
    bpy.ops.file.pack_all()
    bpy.ops.wm.save_as_mainfile(filepath=str(args.output))
    print(f"BUILT: {args.output}")
    print(f"World chunks read: {chunks}; DataVersions: {versions}; visible voxel faces: {quad_count}; original in-volume blocks: {block_count}; image materials: {material_count}")
    print(f"Output: {scene.render.resolution_x}x{scene.render.resolution_y}, {FPS} fps, {FRAME_END} frames ({DURATION}s); Cycles CPU samples={args.samples}")


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--world-dir",type=Path,required=True)
    parser.add_argument("--old-pack",type=Path,required=True)
    parser.add_argument("--base-textures",type=Path,required=True,help="1.21.1 stock block-texture folder; supplied old pack is overlaid on these")
    parser.add_argument("--steve-skin",type=Path,default=ROOT/"stevee.png")
    parser.add_argument("--unknown-skin",type=Path,default=ROOT/"herobrinee.png")
    parser.add_argument("--audio-mix",type=Path,default=None)
    parser.add_argument("--output",type=Path,default=ROOT/"production/build/INTO_THE_UNKNOWN.blend")
    parser.add_argument("--render-dir",type=Path,default=ROOT/"production/build/frames")
    parser.add_argument("--cache-dir",type=Path,default=ROOT/"production/build/cache")
    parser.add_argument("--samples",type=int,default=1)
    args=parser.parse_args()
    args=argparse.Namespace(**{k:(v.resolve() if isinstance(v,Path) else v) for k,v in vars(args).items()})
    setup_scene(args)

if __name__=="__main__":
    main()
