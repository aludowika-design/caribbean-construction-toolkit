---
name: rc-beam-design
description: Design reinforced concrete rectangular or T beams for flexure, shear, cover by exposure class and crack control to EC2 or ACI 318; use whenever an RC beam needs sizing or checking.
model: opus
argument-hint: <SLUG> [element or notes]
---
# rc-beam-design

## When to use
Design reinforced concrete rectangular or T beams for flexure, shear, cover by exposure class and crack control to EC2 or ACI 318; use whenever an RC beam needs sizing or checking.

## Required inputs
family (EC/US), b_mm, h_mm, (bw_mm, hf_mm for T), fc_MPa, fy_MPa, factored M_Ed_kNm, V_Ed_kN, bar_dia_mm, n_bars, exposure (EC: XC1..XS3; US: cast_against_earth, weather_bar_ge_19, ...), Asw_mm2+s_mm (links), M_sls_kNm (EC crack width) or bar_spacing_mm (US).
Never assume exposure class, groundwater or soil data: if missing the result lists them under Required inputs (verdict CHECK). Ask the user.

## Steps
1. Write the input JSON (see example_input.json in this folder) into the project.
2. Run: `ca run engine/concrete.py beam --input <json> --out <project>/03_calcs`
3. Hand the input JSON and output .md/.json to the checker subagent before reporting.
4. Report verdict, governing utilization and Required inputs.

## Output files
<project>/03_calcs/rc_beam.md and .json (DRAFT stamp, Assumptions, steps, checks, verdict).

## Limitations
Singly reinforced only (K>K' flagged); no torsion, no deflection calc, no curtailment/anchorage.
All clauses marked "clause to be verified". DRAFT — must be reviewed and sealed by a licensed professional engineer before construction.

Arguments: `$ARGUMENTS` — first word = project SLUG in projects/ (ask if missing), rest = element or notes.
