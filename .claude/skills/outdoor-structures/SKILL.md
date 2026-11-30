---
name: outdoor-structures
description: Design pergolas, shade structures and decks: timber bending, shear, deflection (EC5 or NDS), wind and connection uplift. Use whenever an outdoor roof, pergola, shade frame or deck is sized.
model: opus
argument-hint: <SLUG> [element or notes]
---
## When to use
Pergola / shade structure / deck framing and tie-down (hold-down) design.
## Required inputs
beam: b_mm, h_mm, L_m, w_uls_kN_per_m, w_sls_kN_per_m, EC grade (C16/C24) or fm_k/fv_k/E; US Fb_MPa, Fv_MPa, E_MPa, CD/CM/CF. uplift: q_wind_kPa (site wind - never assumed), cp_net, roof_area_m2, n_posts, dead_kPa, connection_capacity_kN (manufacturer). Steel posts: use steel-member-design; frames: frame-analysis.
## Steps
1. Write JSON with "beam" and "uplift" blocks (example_input.json).
2. `ca run engine/timber.py pergola --input <json> --out <project>/03_calcs` (or `beam` / `uplift`)
3. Hand results to the checker subagent before reporting.
## Output files
timber_beam.md/.json, outdoor_uplift.md/.json (DRAFT stamp, Assumptions).
## Limitations
Simply supported UDL only; no creep, LTB, notch or bearing checks; uplift shared equally; EN 338/kmod values to be verified; clauses unverified.

Arguments: `$ARGUMENTS` — first word = project SLUG in projects/ (ask if missing), rest = element or notes.
