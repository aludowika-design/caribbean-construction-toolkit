---
name: plumbing-sizing
description: Size water supply pipes (fixture units, velocity), drainage (DFU, slope) and vents; use when designing or checking plumbing for a dwelling, apartment or building zone.
model: sonnet
argument-hint: <SLUG> [element or notes]
---
## When to use
Size water supply pipes (fixture units, velocity), drainage (DFU, slope) and vents; use when designing or checking plumbing for a dwelling, apartment or building zone.

## Required inputs
fixtures {type: count} (types in data/mep_tables.csv wsfu/dfu), drain_slope_pct; optional v_max_m_s (1.5).
Missing site/design data is listed under "Required inputs" in the result (verdict CHECK) — ask the user, never assume.

## Steps
1. Build the input JSON (see example_input.json in this folder); set `family` to EC or US from project.yaml.
2. Run: `ca run engine/mep.py plumbing --input <json> --out <project>/03_calcs`
3. Hand the input JSON and outputs to the `checker` subagent before reporting.

## Output files
mep_plumbing.md, mep_plumbing.json (both carry the DRAFT stamp and an Assumptions section).

## Limitations
Single zone lumped sizing, tank WC demand curve, vent by half-diameter rule, no pressure-loss check. All tables in data/mep_tables.csv are typical values — verify with local code. DRAFT only.

Arguments: `$ARGUMENTS` — first word = project SLUG in projects/ (ask if missing), rest = element or notes.
