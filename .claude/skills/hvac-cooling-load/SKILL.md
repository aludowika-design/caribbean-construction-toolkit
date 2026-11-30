---
name: hvac-cooling-load
description: Estimate cooling load in kW and tons (envelope, solar, people, lighting, equipment, ventilation) and size ducts by equal friction; use for tropical/Caribbean AC sizing of rooms or zones.
model: sonnet
argument-hint: <SLUG> [element or notes]
---
## When to use
Estimate cooling load in kW and tons (envelope, solar, people, lighting, equipment, ventilation) and size ducts by equal friction; use for tropical/Caribbean AC sizing of rooms or zones.

## Required inputs
area_m2, t_out_C, t_in_C, w_out_kg_kg, w_in_kg_kg (site design conditions — ask), walls/roof/glass with U, CLTD, SC, SHGF, people, vent_Ls. For ducts use command duct with ducts [{name,Q_m3s}], friction_Pa_m.
Missing site/design data is listed under "Required inputs" in the result (verdict CHECK) — ask the user, never assume.

## Steps
1. Build the input JSON (see example_input.json in this folder); set `family` to EC or US from project.yaml.
2. Run: `ca run engine/mep.py hvac --input <json> --out <project>/03_calcs`
3. Hand the input JSON and outputs to the `checker` subagent before reporting.

## Output files
mep_hvac.md/.json (and mep_duct.md/.json for `duct` command) (both carry the DRAFT stamp and an Assumptions section).

## Limitations
Simplified CLTD/area method, not hourly simulation; CLTD/SHGF values are user-supplied. All tables in data/mep_tables.csv are typical values — verify with local code. DRAFT only.

Arguments: `$ARGUMENTS` — first word = project SLUG in projects/ (ask if missing), rest = element or notes.
