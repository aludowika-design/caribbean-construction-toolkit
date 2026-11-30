---
name: pavement-design
description: Design road, driveway and parking pavements: AASHTO 1993 flexible structural number from ESALs and subgrade CBR, and Westergaard rigid slab stresses; use for any pavement or hardstanding.
model: opus
argument-hint: <SLUG> [element or notes]
---
# pavement-design

## When to use
Design road, driveway and parking pavements: AASHTO 1993 flexible structural number from ESALs and subgrade CBR, and Westergaard rigid slab stresses; use for any pavement or hardstanding.

## Required inputs
flexible: W18 (design ESALs, REQUIRED), cbr_pct (REQUIRED), layers [{name, D_mm, a, m}], reliability_pct. rigid: wheel load P_kN, tyre_kPa, slab h_mm, k_MN_per_m3 (REQUIRED), fck_MPa.
Never assume soil, groundwater, rainfall or traffic data: missing values become "Required inputs" (verdict CHECK). Ask the user.

## Steps
1. Write the input JSON (see example_input.json; null = still required) into the project.
2. Run: `ca run engine/pavement.py <flexible | rigid> --input <json> --out <project>/03_calcs`
3. Hand the input JSON and output .md/.json to the checker subagent before reporting.
4. Report verdict, governing utilization and Required inputs.

## Output files
<project>/03_calcs/<command>.md and .json (DRAFT stamp, Assumptions, steps, checks, verdict).

## Limitations
AASHTO 1993 empirical method (US units converted); MR from CBR correlation is approximate; rigid check is single wheel, unreinforced, no joints/fatigue analysis.
DRAFT — must be reviewed and sealed by a licensed professional engineer before construction.

Arguments: `$ARGUMENTS` — first word = project SLUG in projects/ (ask if missing), rest = element or notes.
