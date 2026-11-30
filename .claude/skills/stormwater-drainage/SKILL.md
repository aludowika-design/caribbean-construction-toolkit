---
name: stormwater-drainage
description: Stormwater design for heavy tropical rain: rational-method flow, Manning capacity, pipe sizing, soakaway/retention volume. Use for site, roof, road or parking drainage and flood checks.
model: opus
argument-hint: <SLUG> [element or notes]
---
# stormwater-drainage

## When to use
Stormwater design for heavy tropical rainfall: rational-method peak flow, Manning pipe/channel capacity, pipe sizing, soakaway/retention volume; use for site drainage, roofs, roads, parking or flood/storm-surge checks.

## Required inputs
Design rainfall intensity i_mm_per_h and IDF points for the return period (REQUIRED, never assumed), catchment areas with runoff C, pipe slope S, Manning n, infiltration rate (REQUIRED for soakaways), storm surge/flood level if coastal.
Never assume soil, groundwater, rainfall or traffic data: missing values become "Required inputs" (verdict CHECK). Ask the user.

## Steps
1. Write the input JSON (see example_input.json; null = still required) into the project.
2. Run: `ca run engine/hydraulics.py <rational | pipe | channel | size | storage> --input <json> --out <project>/03_calcs`
3. Hand the input JSON and output .md/.json to the checker subagent before reporting.
4. Report verdict, governing utilization and Required inputs.

## Output files
<project>/03_calcs/<command>.md and .json (DRAFT stamp, Assumptions, steps, checks, verdict).

## Limitations
Rational method for small catchments only; no hydrograph routing or tailwater analysis; storm surge levels must come from the user/authority.
DRAFT — must be reviewed and sealed by a licensed professional engineer before construction.

Arguments: `$ARGUMENTS` — first word = project SLUG in projects/ (ask if missing), rest = element or notes.
