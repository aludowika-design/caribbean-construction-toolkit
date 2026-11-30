"""Toolkit engine: render. DRAFT — concept visualisation, not for construction.

Project-independent render look (warm white palette): IFC model -> GLB with the material scheme ->
headless Blender 4.5 Cycles stills with Nishita tropical sky, AgX grading and the
standard camera set (eye level 1.85 m, raised ~5 m, aerial 30 m).

Commands:
  export  --input {"ifc": "...", "scheme": "warm_white"}            -> model.glb
  still   --input {"ifc"|"glb": "...", "views": [...], "time": "day|golden|dusk",
                   "resolution": [2560, 1440], "samples": 128, "label": "..."} -> PNGs
"""
from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

BLENDER = Path("/Applications/Blender.app/Contents/MacOS/Blender")
CONCEPT_STAMP = "Concept visualisation — DRAFT, not for construction"

# Approved palette (hex) per IFC class / MEP system; source: the default palette
SCHEMES = {
    "warm_white": {
        "IfcWall": "#EDE1CD", "IfcWallStandardCase": "#EDE1CD", "IfcSlab": "#F4F1EA",
        "IfcRoof": "#F4F1EA", "IfcColumn": "#D1C8B5", "IfcBeam": "#F4F1EA",
        "IfcFooting": "#D1C8B5", "IfcWindow": "#9DB8B0", "IfcDoor": "#8A5A3B",
        "IfcRailing": "#9DB8B0", "IfcStair": "#D1C8B5", "IfcCovering": "#D9CBB0",
        "default": "#E6E0D4",
    },
}
MEP_COLOURS = {  # colour per system for coordination views (no blue in chrome; blue allowed for water)
    "supply_air": "#4FA3D9", "return_air": "#8BC34A", "exhaust": "#9E9E9E",
    "cold_water": "#1E64C8", "hot_water": "#D84315", "drainage": "#6D4C41", "vent": "#A1887F",
    "sprinkler": "#E53935", "standpipe": "#B71C1C", "electrical": "#FBC02D", "fire_alarm": "#8E24AA",
}
GLASS_CLASSES = {"IfcWindow", "IfcRailing"}
TIMES = {"day": (55.0, 135.0, 1.0), "golden": (8.0, 250.0, 0.9), "dusk": (-2.0, 265.0, 0.25)}


def _hex_rgba(h: str) -> list[float]:
    h = h.lstrip("#")
    return [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)] + [1.0]


def _srgb_to_linear(rgba: list[float]) -> list[float]:
    """glTF baseColorFactor is linear; palette hex values are sRGB."""
    def f(c: float) -> float:
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    return [f(c) for c in rgba[:3]] + rgba[3:]


def export_glb(ifc_path: Path, out_dir: Path, scheme: str = "warm_white") -> Path:
    """Tessellate the IFC with ifcopenshell and write one GLB with a material per class/system."""
    import ifcopenshell
    import ifcopenshell.geom
    import numpy as np
    import trimesh

    pal = SCHEMES[scheme]
    model = ifcopenshell.open(str(ifc_path))
    settings = ifcopenshell.geom.settings()
    settings.set("use-world-coords", True)
    scene = trimesh.Scene()
    it = ifcopenshell.geom.iterator(settings, model)
    if it.initialize():
        while True:
            shape = it.get()
            el = model.by_guid(shape.guid)
            v = np.array(shape.geometry.verts).reshape(-1, 3)
            f = np.array(shape.geometry.faces).reshape(-1, 3)
            if len(f):
                system = _system_of(el)
                colour = MEP_COLOURS.get(system) or pal.get(el.is_a(), pal["default"])
                rgba = _srgb_to_linear(_hex_rgba(colour))
                if el.is_a() in GLASS_CLASSES:
                    rgba[3] = 0.35
                mat = trimesh.visual.material.PBRMaterial(
                    name=f"{el.is_a()}_{system or 'arch'}", baseColorFactor=rgba,
                    roughnessFactor=0.1 if rgba[3] < 1 else 0.7,
                    alphaMode="BLEND" if rgba[3] < 1 else "OPAQUE")
                mesh = trimesh.Trimesh(v, f, process=False)
                mesh.visual = trimesh.visual.TextureVisuals(material=mat)
                scene.add_geometry(mesh, node_name=f"{el.is_a()}_{el.id()}",
                                   metadata={"ifc_class": el.is_a(), "system": system})
            if not it.next():
                break
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / "model.glb"
    scene.export(out)
    (out_dir / "model_meta.json").write_text(json.dumps(
        {"source_ifc": str(ifc_path), "scheme": scheme, "stamp": CONCEPT_STAMP,
         "assumptions": ["Colours from default warm white scheme; replace with project/brand scheme if supplied.",
                         "Geometry tessellated from IFC; no textures, vegetation or people."]}, indent=2))
    return out


def _system_of(el) -> str | None:
    for rel in getattr(el, "HasAssignments", []) or []:
        grp = getattr(rel, "RelatingGroup", None)
        if grp is not None and grp.is_a("IfcSystem"):
            name = (grp.Name or "").lower().replace(" ", "_")
            return next((k for k in MEP_COLOURS if k in name), name or None)
    return None


BLENDER_SCRIPT = r'''
import bpy, json, math, mathutils, sys
cfg = json.loads(sys.argv[sys.argv.index("--") + 1])
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=cfg["glb"])
objs = [o for o in bpy.context.scene.objects if o.type == "MESH"]
mn = mathutils.Vector((1e9, 1e9, 1e9)); mx = -mn
for o in objs:
    for c in o.bound_box:
        w = o.matrix_world @ mathutils.Vector(c)
        mn = mathutils.Vector(map(min, mn, w)); mx = mathutils.Vector(map(max, mx, w))
ctr = (mn + mx) / 2; size = (mx - mn).length
sc = bpy.context.scene
sc.render.engine = "CYCLES"
prefs = bpy.context.preferences.addons["cycles"].preferences
try:
    prefs.compute_device_type = "METAL"; prefs.get_devices(); sc.cycles.device = "GPU"
except Exception:
    pass
sc.cycles.samples = cfg["samples"]; sc.cycles.use_denoising = True
sc.render.resolution_x, sc.render.resolution_y = cfg["resolution"]
sc.view_settings.view_transform = "AgX"
try: sc.view_settings.look = "AgX - Medium High Contrast"
except Exception: pass
# ground
bpy.ops.mesh.primitive_plane_add(size=size * 6, location=(ctr.x, ctr.y, mn.z - 0.01))
g = bpy.context.object; gm = bpy.data.materials.new("ground"); gm.use_nodes = True
gm.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.78, 0.74, 0.66, 1)
g.data.materials.append(gm)
# Nishita sky + sun
elev, azim, strength = cfg["sun"]
world = bpy.data.worlds.new("sky"); sc.world = world; world.use_nodes = True
nt = world.node_tree; sky = nt.nodes.new("ShaderNodeTexSky"); sky.sky_type = "NISHITA"
sky.sun_elevation = math.radians(max(elev, -5)); sky.sun_rotation = math.radians(azim)
sky.air_density = 1.5; sky.dust_density = 1.2
nt.links.new(sky.outputs[0], nt.nodes["Background"].inputs[0])
nt.nodes["Background"].inputs[1].default_value = strength
# cameras
def cam(name, loc, lens):
    c = bpy.data.objects.new(name, bpy.data.cameras.new(name)); sc.collection.objects.link(c)
    c.location = loc; c.data.lens = lens; c.data.clip_end = size * 20
    d = ctr - mathutils.Vector(loc); c.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
    return c
r = size * 0.9
views = {
    "eye_3q": ((ctr.x + r, ctr.y - r, mn.z + 1.85), 24),
    "eye_front": ((ctr.x, ctr.y - r * 1.2, mn.z + 1.85), 28),
    "raised": ((ctr.x - r, ctr.y - r, mn.z + 5.0), 24),
    "aerial": ((ctr.x + r * 0.8, ctr.y - r * 0.8, mn.z + max(30.0, size)), 32),
}
for v in cfg["views"]:
    loc, lens = views[v]
    sc.camera = cam(v, loc, lens)
    sc.render.filepath = f'{cfg["out"]}/{cfg["label"]}_{v}_{cfg["time"]}.png'
    bpy.ops.render.render(write_still=True)
'''


def render_stills(cfg: dict, out_dir: Path) -> list[Path]:
    from PIL import Image, ImageDraw

    if not BLENDER.exists():
        raise SystemExit(f"Blender not found at {BLENDER}")
    glb = Path(cfg["glb"]) if cfg.get("glb") else export_glb(Path(cfg["ifc"]), out_dir, cfg.get("scheme", "warm_white"))
    time = cfg.get("time", "day")
    run_cfg = {"glb": str(glb), "out": str(out_dir), "label": cfg.get("label", "render"),
               "views": cfg.get("views", ["eye_3q", "raised", "aerial"]), "time": time,
               "sun": TIMES[time], "samples": int(cfg.get("samples", 128)),
               "resolution": cfg.get("resolution", [2560, 1440])}
    script = out_dir / "_blender_render.py"
    out_dir.mkdir(parents=True, exist_ok=True)
    script.write_text(BLENDER_SCRIPT)
    subprocess.run([str(BLENDER), "-b", "--factory-startup", "-P", str(script), "--", json.dumps(run_cfg)],
                   check=True, capture_output=True, timeout=3600)
    pngs = [out_dir / f"{run_cfg['label']}_{v}_{time}.png" for v in run_cfg["views"]]
    for p in pngs:  # caption bottom-left, keep uncaptioned original
        img = Image.open(p).convert("RGB")
        img.save(p.with_name(p.stem + "_raw.png"))
        d = ImageDraw.Draw(img)
        h = img.height
        d.text((int(h * 0.02), int(h * 0.95)), f"{CONCEPT_STAMP} · {run_cfg['label']}", fill=(255, 255, 255))
        img.save(p)
    (out_dir / "render_assumptions.md").write_text(
        f"# Render log\n_{CONCEPT_STAMP}_\n\n## Assumptions\n- Default warm white palette and lighting "
        f"(default settings), time preset '{time}' sun {TIMES[time]}.\n"
        "- No vegetation/people/context; massing from IFC only.\n- Not a design approval; design changes "
        "must come from drawings, never from images.\n")
    return pngs


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Toolkit render (concept, DRAFT)")
    p.add_argument("command", choices=["export", "still"])
    p.add_argument("--input", required=True)
    p.add_argument("--out", required=True)
    a = p.parse_args(argv)
    cfg = json.loads(Path(a.input).read_text())
    out = Path(a.out)
    if a.command == "export":
        print(export_glb(Path(cfg["ifc"]), out, cfg.get("scheme", "warm_white")))
    else:
        for png in render_stills(cfg, out):
            print(png)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
