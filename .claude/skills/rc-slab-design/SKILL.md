---
name: rc-slab-design
description: Design one-way and two-way RC slabs by the coefficient method with span/depth deflection and crack checks to EC2 or ACI 318; use whenever a floor/roof slab needs sizing or checking.
model: opus
argument-hint: <SLUG> [element or notes]
---
# rc-slab-design

## When to use
Design one-way and two-way RC slabs by the coefficient method with span/depth deflection and crack checks to EC2 or ACI 318; use whenever a floor/roof slab needs sizing or checking.

## Required inputs
family, h_mm, fc_MPa, fy_MPa, factored w_uls_kN_per_m2, lx_m (short span), ly_m (optional; two-way if ly/lx<=2), support (simple/end_span/interior_span/cantilever), bar_dia_mm, bar_spacing_mm, exposure, M_sls_kNm (EC crack).
Never assume exposure class, groundwater or soil data: if missing the result lists them under Required inputs (verdict CHECK). Ask the user.

## Steps
1. Write the input JSON (see example_input.json in this folder) into the project.
2. Run: `ca run engine/concrete.py slab --input <json> --out <project>/03_calcs`
3. Hand the input JSON and output .md/.json to the checker subagent before reporting.
4. Report verdict, governing utilization and Required inputs.

## Output files
<project>/03_calcs/rc_slab.md and .json (DRAFT stamp, Assumptions, steps, checks, verdict).

## Limitations
Two-way uses simply supported Grashof-Rankine coefficients only; no punching shear; one-way coefficients ACI-type for both families.
All clauses marked "clause to be verified". DRAFT — must be reviewed and sealed by a licensed professional engineer before construction.

Arguments: `$ARGUMENTS` — first word = project SLUG in projects/ (ask if missing), rest = element or notes.
