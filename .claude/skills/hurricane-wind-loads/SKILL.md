---
name: hurricane-wind-loads
description: Hurricane wind pressures (EN 1991-1-4 or ASCE 7) and roof/canopy uplift. Use whenever wind, hurricane, cladding, roof or canopy uplift loads are needed.
model: opus
argument-hint: <SLUG> [element or notes]
---
# Hurricane wind loads

## When to use
Wind pressures on walls/roofs/cladding, canopy and roof hold-down/uplift checks.

## Required inputs
- EC: vb0_m_per_s, z_m, terrain (0, I, II, III, IV), surfaces [{name, cpe}], cpi
- US: V_m_per_s, z_m, exposure (B, C, D), surfaces [{name, GCp}], GCpi; optional Kzt, Kd, Ke
- Uplift: q_kPa, c_net, area_m2, gk_kPa, optional anchor_capacity_kN
Wind speed and terrain/exposure are site data: never assume; missing values go to required_inputs.

## Steps
1. Write the input JSON (see example_input.json).
2. `ca run engine/loads.py wind --input <json> --out <project>/03_calcs`
3. `ca run engine/loads.py uplift --input <json> --out <project>/03_calcs` using q_kPa from step 2.
4. Hand results to the checker subagent before reporting.

## Output files
loads_wind.md/.json, loads_uplift.md/.json (DRAFT stamp, Assumptions).

## Limitations
Flat terrain (co, Kzt = 1 default), no topography, no dynamic/gust response, cpe/GCp tables not built in (user supplies). Clauses unverified.

Arguments: `$ARGUMENTS` — first word = project SLUG in projects/ (ask if missing), rest = element or notes.
