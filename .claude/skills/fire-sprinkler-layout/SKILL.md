---
name: fire-sprinkler-layout
description: Lay out sprinklers per hazard class (spacing, heads per room) and estimate hydraulic demand, NFPA 13 (US) or EN 12845 (EC). Use when planning sprinkler systems.
model: sonnet
argument-hint: <SLUG> [element or notes]
---
## When to use
Lay out fire sprinklers per hazard class (spacing, coverage, head count per room) and estimate density/area hydraulic demand with Hazen-Williams loss, NFPA 13-style (US) or EN 12845-style (EC); use when planning sprinkler systems.

## Required inputs
hazard (US: LH, OH1, OH2, EH1, EH2; EC: LH, OH1-OH4, HHP1), rooms [{name,L_m,W_m}], supply_pressure_bar (from flow test — ask); optional supply_flow_Lmin, K_factor, pipe {L_m,d_mm,C,dz_m}.
Missing site/design data is listed under "Required inputs" in the result (verdict CHECK) — ask the user, never assume.

## Steps
1. Build the input JSON (see example_input.json in this folder); set `family` to EC or US from project.yaml.
2. Run: `ca run engine/mep.py sprinkler --input <json> --out <project>/03_calcs`
3. Hand the input JSON and outputs to the `checker` subagent before reporting.

## Output files
mep_sprinkler.md, mep_sprinkler.json (both carry the DRAFT stamp and an Assumptions section).

## Limitations
Hazard values typical; single-path friction only — a full hydraulic calc and approved designer are required. All tables in data/mep_tables.csv are typical values — verify with local code. DRAFT only.

Arguments: `$ARGUMENTS` — first word = project SLUG in projects/ (ask if missing), rest = element or notes.
