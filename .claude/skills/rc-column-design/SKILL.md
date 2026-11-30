---
name: rc-column-design
description: Check rectangular RC columns for axial load plus uniaxial bending with strain-compatibility interaction and slenderness flag to EC2 or ACI 318; use whenever an RC column needs sizing or checking.
model: opus
argument-hint: <SLUG> [element or notes]
---
# rc-column-design

## When to use
Check rectangular RC columns for axial load plus uniaxial bending with strain-compatibility interaction and slenderness flag to EC2 or ACI 318; use whenever an RC column needs sizing or checking.

## Required inputs
family, b_mm, h_mm (bending depth), fc_MPa, fy_MPa, factored N_Ed_kN, M_Ed_kNm, bar_dia_mm, n_bars_per_face, exposure, l0_m (effective length), braced and M1_over_M2 (US).
Never assume exposure class, groundwater or soil data: if missing the result lists them under Required inputs (verdict CHECK). Ask the user.

## Steps
1. Write the input JSON (see example_input.json in this folder) into the project.
2. Run: `ca run engine/concrete.py column --input <json> --out <project>/03_calcs`
3. Hand the input JSON and output .md/.json to the checker subagent before reporting.
4. Report verdict, governing utilization and Required inputs.

## Output files
<project>/03_calcs/rc_column.md and .json (DRAFT stamp, Assumptions, steps, checks, verdict).

## Limitations
Bars on two faces only; no biaxial bending; second-order moments NOT computed (slender columns returned as CHECK).
All clauses marked "clause to be verified". DRAFT — must be reviewed and sealed by a licensed professional engineer before construction.

Arguments: `$ARGUMENTS` — first word = project SLUG in projects/ (ask if missing), rest = element or notes.
