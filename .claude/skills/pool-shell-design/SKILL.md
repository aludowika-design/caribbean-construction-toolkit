---
name: pool-shell-design
description: Design an RC pool shell: cantilever wall (full/empty), floor uplift and flotation, marine cover, crack width. Use for any pool, tank or basin shell.
model: opus
argument-hint: <SLUG> [element or notes]
---
# pool-shell-design

## When to use
Design a swimming-pool RC shell: cantilever wall under water (full) and soil plus groundwater (empty), floor uplift and flotation, with marine cover and crack width; use for any pool, tank or basin shell.

## Required inputs
family, H_wall_m, t_wall_mm, t_floor_mm, pool_length_m, pool_width_m, fc_MPa, fy_MPa, bar_dia_mm, bar_spacing_mm, exposure, soil_unit_weight_kN_per_m3, soil_Ka, groundwater_depth_below_ground_m (REQUIRED, never assume); optional load_factor_uls, wk_limit_mm (0.2), flotation_FS (US 1.25).
Never assume exposure class, groundwater or soil data: if missing the result lists them under Required inputs (verdict CHECK). Ask the user.

## Steps
1. Write the input JSON (see example_input.json in this folder) into the project.
2. Run: `ca run engine/concrete.py pool --input <json> --out <project>/03_calcs`
3. Hand the input JSON and output .md/.json to the checker subagent before reporting.
4. Report verdict, governing utilization and Required inputs.

## Output files
<project>/03_calcs/pool_shell.md and .json (DRAFT stamp, Assumptions, steps, checks, verdict).

## Limitations
Wall as free cantilever (no top restraint, no two-way plate action); no surcharge/seismic/compaction; flotation ignores soil friction; floor one-way span.
All clauses marked "clause to be verified". DRAFT — must be reviewed and sealed by a licensed professional engineer before construction.

Arguments: `$ARGUMENTS` — first word = project SLUG in projects/ (ask if missing), rest = element or notes.
