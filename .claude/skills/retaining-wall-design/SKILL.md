---
name: retaining-wall-design
description: Design cantilever RC retaining walls: Rankine/Coulomb earth pressure, surcharge, sliding, overturning, bearing and stem base forces; use whenever a retaining or basement/pool-side wall retains soil.
model: opus
argument-hint: <SLUG> [element or notes]
---
# retaining-wall-design

## When to use
Design cantilever RC retaining walls: Rankine/Coulomb earth pressure, surcharge, sliding, overturning, bearing and stem base forces; use whenever a retaining or basement/pool-side wall retains soil.

## Required inputs
family, H_m, phi_deg, gamma_soil_kN_per_m3, q_allow_kPa (all REQUIRED from soil data), B_m, toe_m, t_base_m, t_stem_m, q_surcharge_kPa, method (rankine/coulomb), mu_base, groundwater (state it; drained backfill assumed otherwise).
Never assume soil, groundwater, rainfall or traffic data: missing values become "Required inputs" (verdict CHECK). Ask the user.

## Steps
1. Write the input JSON (see example_input.json; null = still required) into the project.
2. Run: `ca run engine/retaining.py <cantilever | pressure> --input <json> --out <project>/03_calcs`
3. Hand the input JSON and output .md/.json to the checker subagent before reporting.
4. Report verdict, governing utilization and Required inputs.

## Output files
<project>/03_calcs/<command>.md and .json (DRAFT stamp, Assumptions, steps, checks, verdict).

## Limitations
Per metre run, vertical stem; no seismic earth pressure (Mononobe-Okabe) and no hydrostatic pressure unless added; stem reinforcement via rc-beam-design. Clauses 'clause to be verified'.
DRAFT — must be reviewed and sealed by a licensed professional engineer before construction.

Arguments: `$ARGUMENTS` — first word = project SLUG in projects/ (ask if missing), rest = element or notes.
