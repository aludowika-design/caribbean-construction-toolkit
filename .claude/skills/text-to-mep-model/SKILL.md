---
name: text-to-mep-model
description: Turn a plain-English MEP description plus blueprint JSON into an IFC4 model with orthogonal routes and systems. Use to model, route or lay out MEP services or build an IFC/BIM model.
model: sonnet
argument-hint: <SLUG> [element or notes]
---
## When to use
For whole buildings use /route-mep.
User describes services ("600x300 supply duct along the corridor at 2.8 m, two 50 mm CW pipes 300 mm apart below it") or wants an IFC of the structure from blueprint JSON.

## Required inputs
Per system: system name, kind (duct|pipe|cable_tray|sprinkler), size_mm ([w,h] or diameter), elevation_m (centreline above floor), path_m (start, end, corner points), optional branches [{from_m,to_m}], parallel_runs + spacing_m. Sprinklers: area_m [[xmin,ymin],[xmax,ymax]], spacing_m. Missing values go to required_inputs; never assume.

## Steps
1. Parse the description into JSON {project, blueprint, systems:[...]} (see example_input.json). Ask for anything missing.
2. `ca run engine/bim.py build --input <spec.json> --out <project>/05_bim`
3. Run clash-detection on <project>/05_bim/elements.json.
4. Hand results to the checker subagent before reporting.

## Output files
model.ifc (IFC4; IfcProject pset Toolkit_Draft with Stamp + Assumptions; MEP pset Toolkit_MEP: system, size_mm, elevation), elements.json, model_summary.json.

## Limitations
Box geometry, no fittings/slopes/insulation; routes x-then-y; no sizing calc (use mep skills for sizing); orthogonal walls/beams only.

Arguments: `$ARGUMENTS` — first word = project SLUG in projects/ (ask if missing), rest = element or notes.
