---
name: frame-analysis
description: 2D/3D linear or P-Delta frame analysis (PyNite): member forces, reactions, displacements, drifts, PNG. Use whenever a beam, portal, frame or multi-member structure needs internal forces.
model: opus
argument-hint: <SLUG> [element or notes]
---
## When to use
Any structure needing analysis beyond single-span hand formulas.
## Required inputs
nodes, materials (E_MPa, G_MPa), sections (A_mm2, Iy_mm4, Iz_mm4, J_mm4), members, supports (fixed|pinned|roller_y|6 bools), node_loads/member_loads with case, combos (factors from loads.py), optional plane "XY", drift_nodes + drift_limit_ratio, analysis "pdelta".
## Steps
1. Build JSON (see example_input.json).
2. `ca run engine/frame.py analyze --input <json> --out <project>/03_calcs`
3. Feed member forces to steel-member-design / timber checks; hand results to the checker subagent before reporting.
## Output files
frame_analysis.md/.json, frame_members.csv, frame_reactions.csv, frame_displacements.csv, frame_drifts.csv, frame.png.
## Limitations
Linear elastic; units kN-m; plot is X-Y elevation only; drift limit must be supplied.

Arguments: `$ARGUMENTS` — first word = project SLUG in projects/ (ask if missing), rest = element or notes.
