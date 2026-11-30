---
name: footing-design
description: Size pad/strip footings: bearing, one-way shear, punching, flexure (EC2/ACI 318), overturning/sliding/uplift under hurricane wind. Use whenever a footing or foundation needs sizing or checking.
model: opus
argument-hint: <SLUG> [element or notes]
---
# footing-design

## When to use
Size pad/strip footings for allowable bearing, then one-way shear, punching and flexure (EC2 or ACI 318), plus overturning/sliding/uplift under hurricane wind; use whenever a footing or foundation needs sizing or checking.

## Required inputs
family (EC/US), N_G_kN, N_Q_kN (service), q_allow_kPa (REQUIRED from soil report), column cx_mm/cy_mm, h_mm, cover_mm (by exposure class), bar_mm, fck_MPa, fy_MPa, M_kNm, soil_over_m + gamma_soil_kN_per_m3. stability: B_m, L_m, G_kN, uplift_W_kN, lateral/overturning inputs.
Never assume soil, groundwater, rainfall or traffic data: missing values become "Required inputs" (verdict CHECK). Ask the user.

## Steps
1. Write the input JSON (see example_input.json; null = still required) into the project.
2. Run: `ca run engine/foundations.py <pad | strip | stability> --input <json> --out <project>/03_calcs`
3. Hand the input JSON and output .md/.json to the checker subagent before reporting.
4. Report verdict, governing utilization and Required inputs.

## Output files
<project>/03_calcs/<command>.md and .json (DRAFT stamp, Assumptions, steps, checks, verdict).

## Limitations
Concentric pads on uniform soil for strength checks; moments only in service bearing; no shear links; no settlement calc (ask geotechnical engineer). Clauses marked 'clause to be verified'.
DRAFT — must be reviewed and sealed by a licensed professional engineer before construction.

Arguments: `$ARGUMENTS` — first word = project SLUG in projects/ (ask if missing), rest = element or notes.
