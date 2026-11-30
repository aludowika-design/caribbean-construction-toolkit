---
name: load-takedown
description: Build load combinations (EN 1990 or ASCE 7 LRFD) and take dead/imposed loads down per floor to columns and footings by tributary area; use whenever a project needs column or footing design loads.
model: opus
argument-hint: <SLUG> [element or notes]
---
# Load takedown

## When to use
Column/footing sizing, foundation loads, or any load combination (incl. seismic base shear) for EC or US projects.

## Required inputs
- family: "EC" or "US"
- floors (top to bottom) with gk_kPa, qk_kPa (see data/load_tables.csv - typical/placeholder only)
- columns with trib_area_m2 (optional self_weight_kN_per_floor)
- Seismic: EC ag_g, S, TB_s, TC_s, TD_s, q, H_m, W_kN; US SDS, SD1, R, Ie, hn_m, W_kN, TL_s (site data, never assumed)

## Steps
1. Write the input JSON (see example_input.json).
2. `ca run engine/loads.py takedown --input <json> --out <project>/03_calcs`
3. Optional: `combinations` and `seismic` commands with the same pattern.
4. Hand results to the checker subagent before reporting.

## Output files
loads_<command>.md and .json (DRAFT stamp, Assumptions, Required inputs).

## Limitations
No live load reduction, no continuity/frame effects, simplified ELF only (no vertical distribution, no Cu cap, no S1 minimum). Clauses unverified.

Arguments: `$ARGUMENTS` — first word = project SLUG in projects/ (ask if missing), rest = element or notes.
