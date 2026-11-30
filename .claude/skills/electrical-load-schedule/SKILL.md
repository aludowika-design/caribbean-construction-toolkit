---
name: electrical-load-schedule
description: Build an electrical load schedule (connected/demand load, 1-/3-phase current, cable size by ampacity and voltage drop, breaker); use when sizing circuits, feeders or the main supply of a building.
model: sonnet
argument-hint: <SLUG> [element or notes]
---
## When to use
Build an electrical load schedule (connected/demand load, 1-/3-phase current, cable size by ampacity and voltage drop, breaker); use when sizing circuits, feeders or the main supply of a building.

## Required inputs
V_3ph_V, V_1ph_V, circuits [{name, P_kW, qty, pf, phases, L_m, category, continuous}]; optional vd_limit_pct (3), derating_factor (1.0).
Missing site/design data is listed under "Required inputs" in the result (verdict CHECK) — ask the user, never assume.

## Steps
1. Build the input JSON (see example_input.json in this folder); set `family` to EC or US from project.yaml.
2. Run: `ca run engine/mep.py electrical --input <json> --out <project>/03_calcs`
3. Hand the input JSON and outputs to the `checker` subagent before reporting.

## Output files
mep_electrical.md, mep_electrical.json (both carry the DRAFT stamp and an Assumptions section).

## Limitations
Copper PVC only, reactance ignored, no short-circuit/discrimination check, no derating unless supplied. All tables in data/mep_tables.csv are typical values — verify with local code. DRAFT only.

Arguments: `$ARGUMENTS` — first word = project SLUG in projects/ (ask if missing), rest = element or notes.
