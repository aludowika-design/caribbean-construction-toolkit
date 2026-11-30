---
name: mep-viewer
description: Interactive 3D MEP/coordination viewer (one self-contained HTML) plus assemble presentation video (MP4, Blender). Use to see, present, share or film the building/MEP model.
argument-hint: <SLUG> [html|video] [reels|landscape|both] [en|nl|es]
model: sonnet
context: fork
---
# /mep-viewer $ARGUMENTS
Concept coordination model — DRAFT. Not for construction.

## When to use
After /route-mep (and ideally /clash-check and /code-check) has written `<project>/05_bim/building_model.json`;
whenever the user wants to look at, present or share the model, or needs a short "the building builds itself" video.

## Required inputs
- `<project>/05_bim/building_model.json` (docs/specs/building_model_schema.md). Missing → run /route-mep first; never invent geometry.
- Optional `<project>/05_bim/code_check.json` from /code-check (shown as "X/Y checks passed · N clashes" with ✓/✗ lines).
- Language for labels/captions: en (default), nl or es — ask if the audience is unclear (the user's videos go out in NL/EN/ES).

## Steps
1. Viewer (seconds):
   `ca run engine/viewer.py html --input <project>/05_bim/building_model.json --checks <project>/05_bim/code_check.json --out <project>/05_bim/viewer [--lang nl]`
2. Open the HTML (double-click works). Check: counter reaches "Y / Y elements", every system toggles, the code-check panel matches code_check.json.
3. Video — preview first (a few seconds, low resolution):
   `ca run engine/viewer.py video --input <project>/05_bim/building_model.json --out <project>/09_reports/video --format landscape --preview`
4. Full video after the user approves the preview (default 36 s, 30 fps; ~5–6 min per format, ~11 min for both on this Mac, see viewer_readme.md render log):
   `ca run engine/viewer.py video --input <project>/05_bim/building_model.json --out <project>/09_reports/video --format both --seconds 36 [--lang es]`
5. Hand the model to the checker subagent before presenting results; show the files and the Assumptions to the user.

## Output files
- `<project>/05_bim/viewer/<project>_coordination_viewer.html` + `viewer_readme.md` (how to open, counts, Assumptions)
- `<project>/09_reports/video/<project>_assemble_reels.mp4` (1080x1920), `<project>_assemble_landscape.mp4` (1920x1080), H.264, + `viewer_readme.md` (render log, Assumptions)

## Limitations
- Concept coordination aid only, not for construction; every output carries "Concept coordination model — DRAFT".
- Schematic geometry: boxes and cylinders; slabs derived from level footprints (no shaft openings); cores as bounding boxes.
- The HTML loads three.js 0.160.0 from a pinned jsDelivr URL: offline it shows a clear message and only the panels.
- The video draws thin MEP at least 80 mm thick for legibility; it does not prove clearances, sizes or code compliance.
- Code-check results are displayed as read; the viewer does not re-check anything.
