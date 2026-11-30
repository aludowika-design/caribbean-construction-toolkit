---
name: render
description: Concept renders (IFC/massing to Blender Cycles stills, tropical house style, day/golden/dusk, eye-level/aerial, DRAFT captions). Use for renders, 3D images or marketing visuals.
argument-hint: <SLUG> [views] [day|golden|dusk]
model: sonnet
context: fork
---
# /render $ARGUMENTS
Delegate to the **visualisation-3d** agent.
1. Find the model: projects/<SLUG>/05_bim/*.ifc (else ask for IFC/DWG/OBJ export, or build massing from blueprint JSON).
2. Write <project>/04_drawings/renders/render.json, e.g. {"ifc": "...", "views": ["eye_3q","raised","aerial"], "time": "golden", "samples": 128, "resolution": [2560,1440], "label": "<SLUG>"}.
3. Run `ca run engine/render.py still --input <render.json> --out <project>/04_drawings/renders` (preview first at 960x540, 16 samples).
4. Show the PNGs to the user; list placeholders. Use a neutral, realistic tropical style unless the project defines its own.
Video (assemble / build-itself animation, MP4 reels 1080x1920 + landscape 1920x1080) and the interactive 3D coordination viewer: use /mep-viewer (`engine/viewer.py video|html`). Longer walkthrough or construction-sequence films: plan the shot list per pipeline §4.
