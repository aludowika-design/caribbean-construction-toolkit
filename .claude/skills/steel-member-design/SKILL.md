---
name: steel-member-design
description: Check steel I-beams/columns (IPE/W) for bending, shear, buckling, combined loads to EC3 or AISC 360. Use whenever a steel beam, column or post needs sizing or checking.
model: opus
argument-hint: <SLUG> [element or notes]
---
## When to use
Steel beam/column/post sizing or checking with factored design actions.
## Required inputs
family (EC|US), section (in data/steel_sections.csv), fy_MPa, L_m, K, N_kN (compression +), M_kNm, V_kN, buckling_curve (EC).
## Steps
1. Write input JSON (see example_input.json).
2. `ca run engine/steel.py member --input <json> --out <project>/03_calcs`
3. Hand results to the checker subagent before reporting.
## Output files
steel_member.md, steel_member.json (DRAFT stamp, Assumptions).
## Limitations
No lateral-torsional or local buckling; sections assumed Class 1/2 / compact; combined EC check is a simplified linear interaction; section table must be verified against manufacturer data.

Arguments: `$ARGUMENTS` — first word = project SLUG in projects/ (ask if missing), rest = element or notes.
