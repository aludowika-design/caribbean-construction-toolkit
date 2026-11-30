---
name: route-mep
description: Auto-route a whole building's MEP (HVAC, DWV, water, sprinklers, electrical, fire alarm) from per-level blueprint JSON plus a brief; outputs building_model.json, IFC, DXF/PDF, clash report, BOQ, USD/XCG estimate. Use for whole multi-storey buildings, not a single run.
argument-hint: <SLUG> [brief.json]
model: sonnet
context: fork
---
DRAFT — must be reviewed and sealed by a licensed professional engineer before construction.

## When to use
The user has floor plans for a whole building and wants all MEP systems placed and routed on every level
(apartments, hotel floors, offices with typical floors), or asks for a coordinated MEP/BIM model, riser
diagram, coordination plans or an MEP BOQ for the building. For one or two described runs use
/text-to-mep-model instead. Workflow: plans → **/route-mep** → /clash-check → /code-check → /mep-viewer → BOQ/cost.

## Required inputs
- Per-level plans as blueprint JSON (rooms with `type` and `unit`; cores as rooms of type
  stair / elevator / shaft; walls; door/window openings). PDF, image or DXF plans: run /blueprint-to-json
  first — the router lists non-JSON plans under required_inputs and stops.
- Brief JSON: `project, use, storeys, units_per_floor, code_family (US|EC), jurisdiction, floor_to_floor_m,
  slab_thickness_mm, plans [...]`; optional `site` (plot polygon, ground level, fire access points),
  `electrical {V_1ph_V, V_3ph_V}`, `hvac {cooling_W_per_m2}`, `sprinkler_hazard`.
- Ask, never guess: utility water/sewer/electric connection points, supply voltage, fire water flow test,
  cooling loads, condensing-unit locations, sprinkler K-factor/listing, code PDFs. They appear in
  `required_inputs` of building_model.json until supplied.
- Demo/sample: `ca run engine/route_mep.py sample-plans --out <project>/02_design/plans`
  writes a 5-storey, 4 x 2-bed/1-bath per floor sample (plans JSON + DRAFT PNGs + brief.json).

## Steps
1. Check the brief and plans (rooms typed, one shaft sharing a wall line with each unit's bathroom). Ask for missing items.
2. `ca run engine/route_mep.py route --input <project>/01_brief/brief.json --out <project>/05_bim`
   — prints `placed X / Y elements — <system> x/y` while it places; ~15 s for 5 storeys / 20 units.
3. /clash-check on `<project>/05_bim` (the router already writes `clash/clashes.json`; penetrations through
   walls/slabs are listed separately as sleeves/firestops, not clashes).
4. /code-check: `ca run engine/code_check.py check --input <project>/05_bim/building_model.json --out <project>/05_bim/code_check --clashes <project>/05_bim/clash/clashes.json`
5. /mep-viewer for the 3D coordination viewer / assemble video.
6. Hand building_model.json, model.ifc and the clash report to the `checker` subagent before reporting.
7. Report: element counts per system, clashes, penetrations, code-check headline, required inputs, run time.

## Output files (in <project>/05_bim)
- `building_model.json` (docs/specs/building_model_schema.md: levels, spaces, walls, doors, windows, cores,
  fixtures, devices, segments, connections, counts, stamp, assumptions, required_inputs, site, summary)
- `model.ifc` (IFC4: walls, slabs, landings, stair flights, doors, windows, all MEP segments, devices,
  fixtures, IfcDistributionSystem per system, pset Toolkit_Draft), `elements.json` (clash boxes)
- `clash_summary.json`, `clash/clashes.json|csv`, `clash/coordination_report.pdf`, `clash/penetrations.csv`
- `plans/L<n>_coordination.dxf|pdf` (layer + colour per system, legend, title block, DRAFT, Assumptions)
- `boq_mep.xlsx` (lengths per system/size, device and fixture counts) and `cost/boq_mep_estimate.*`
  (USD + XCG; MEP codes not in data/unit_rates_SAMPLE.csv are Required inputs — no invented prices)
- `route_summary.json`

## Limitations
- Concept coordination model, not a design: orthogonal runs, no fittings, hangers, insulation, access or
  maintenance zones; rectangular rooms (others by bounding box); wet zones must sit on a shaft wall line.
- Sizing from engine/mep.py tables (typical values) plus placeholders (HVAC W/m2 until /hvac-cooling-load,
  conduit sizes, pipe-schedule sprinkler sizes). No hydraulic calc, load schedule or voltage drop on the model.
- Fixed elevation bands per system in the ceiling plenum; plenum depth from the brief floor-to-floor height.
- Condensing units, refrigerant and condensate lines, telecom and lightning protection are not modelled.
- Code limits are typical values ("clause to be verified"); single-stair buildings above the typical
  single-exit limit fail the exits rule in /code-check — a design decision for the architect.

Arguments: `$ARGUMENTS` — first word = project SLUG in projects/ (ask if missing), rest = element or notes.

**Big job rule:** first show the user a short plan (scope, inputs found/missing, outputs, rough run time) and wait for an explicit OK before running anything heavy.

- Drawings from this skill: use layers, text/dim styles and the title block (empty seal box, DRAFT on X-DRAFT) from `data/cad_standards.csv` via `engine/cad_standards.py`.
