---
name: blueprint-to-json
description: Extract grids, levels, rooms, walls, openings, dimensions from PDF/image drawings into validated blueprint JSON with source sheet and confidence. Use when drawings are supplied or a plan must be read or digitised.
model: sonnet
context: fork
argument-hint: <SLUG> [element or notes]
---
## When to use
User provides architectural/structural drawings (PDF or images) that must become data for BIM, quantities or clash checks.

## Required inputs
- Drawing files (PDF/PNG) and the sheet numbers. Scale or a known dimension to calibrate.
- Unreadable dimensions are NOT guessed: put them in `uncertain` and confidence low.

## Steps
1. Rasterise PDF pages: `ca run engine/blueprint.py rasterise --input <json {"pdf": "...", "dpi": 150}> --out <project>/02_drawings/raster`
2. Read each PNG; write blueprint JSON (schema: `ca run engine/blueprint.py schema --out <project>/02_drawings`). Every item: id, source_sheet, confidence (high/medium/low). Metres for coordinates.
3. Validate: `ca run engine/blueprint.py validate --input <blueprint.json> --out <project>/02_drawings`
4. Fix errors; list uncertain_items to the user as questions/RFIs.
5. Optional check plot: `ca run engine/blueprint.py plan --input <blueprint.json> --out <project>/02_drawings` and compare with the original.
6. Hand results to the checker subagent before reporting.
Demo data: `ca run engine/blueprint.py sample --out <dir>`.

## Output files
blueprint_validation.json (valid, errors, uncertain_items, stamp, assumptions), blueprint_schema.json, plan.png / sample_plan.png, raster PNGs.

## Limitations
No automatic OCR/vectorisation: the agent reads images. Walls must be orthogonal for BIM. Validation is structural (keys, ids, references), not dimensional correctness.

Arguments: `$ARGUMENTS` — first word = project SLUG in projects/ (ask if missing), rest = element or notes.
