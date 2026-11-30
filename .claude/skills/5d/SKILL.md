---
name: 5d
description: Build a 5D model (3D + programme + cost) with cash-flow S-curve and a <project>-5D.html viewer. Use for 5D, 4D, cost-loaded programme, S-curve, 'link cost and programme', build sequence with costs.
argument-hint: <SLUG or project folder>
model: sonnet
context: fork
---
DRAFT — must be reviewed and sealed by a licensed professional engineer before construction.

## Inputs (read-only baseline - never overwritten)
Searched in `<project>/5d_inputs/`, `04_drawings/`, `05_bim/`, `07_cost/`, `08_schedule/`:
- Drawings: PDF / DXF sheets, IFC (preferred for 3D), blueprint JSON; `05_bim/building_model.json` from /route-mep for MEP.
- Cost plan: Excel/CSV with Description/Element + Amount columns (Ref, Code, Unit, Qty, Rate, Levels, Sheets optional).
- Programme: Excel/CSV (ID, Activity, Duration, Predecessors, Start/Finish) or MS Project / ProjectLibre XML (MSPDI). `.mpp`: export to XML first.
- Missing cost plan or programme: the engine DRAFTS one (quantities x data/unit_rates_SAMPLE.csv; standard sequence) into `5d/drafts/` and says so. Tell the user clearly and offer /boq + /estimate + /project-schedule for a proper one.

## Steps
1. Check the project folder; ask for the construction start date if neither the programme nor project.yaml gives it.
2. Run `ca run engine/fived.py build --project <project dir>`.
3. Report in chat: total (USD + XCG), completion, peak month, **top-3 exceptions by value** with their proposed mapping, and **at most 3 clarifying questions** exactly as printed. Do not silently accept mappings: they stay "assumed" until the user confirms.
4. Run `ca run engine/fived_html.py html --project <project dir>` and report whether the month-end spend check passes (it must: spend = cash flow at every month-end).
5. Offer to share the HTML as a private artifact; offer `developer` for the developer view:
   `ca run engine/fived.py developer --project <dir> --input dev.json` (land_usd, soft_cost_pct, contingency_pct, finance {rate_pct, ltc_pct, arrangement_fee_pct}, sales {units, price_per_unit_usd, months_after_completion, absorption_months} or rental {annual_net_rent_usd, exit_cap_rate_pct}). Label: "Draft for own review — not financial advice".
6. Demo: `ca run engine/fived.py sample --out projects/DEMO_5D_apartments` (6-storey, 24 units; builds, updates, developer view).

## Outputs (<project>/5d/)
- `01-alignment.xlsx` - cost element <-> activities (shares) <-> sheets/levels, Matrix, **Exceptions** (priced-not-programmed, programmed-not-priced, drawn-not-in-either: value + proposed mapping), Elements, Sources, Assumptions.
- `02-cash-flow.xlsx` - monthly value earned, cumulative S-curve chart, quarters, peak month, reconciliation to the cost plan total (difference 0), by-cost-line matrix, optional Payments (lag + retention), **Judgement log** (services 1st/2nd fix split, prelims/temporary works/risk spread, spend definition).
- `5d_data.json` (contract: docs/specs/5d_data_schema.md), `inputs_manifest.json` (change detection), `drafts/` when something was drafted, `<project>-5D.html`.
Every output carries the DRAFT stamp and an Assumptions section.

## Limitations
Keyword-based cost/activity mapping (always review the Exceptions sheet); FS logic only (SS/FF treated as FS + lag); 5-day calendar without holidays; geometry is bounding boxes; site context and temporary works are generated (schematic, not surveyed); value earned is not a payment forecast; DXF-only projects give slab outlines only (run /blueprint-to-json for more). DRAFT only.

Arguments: `$ARGUMENTS` — first word = project SLUG in projects/ (ask if missing), rest = element or notes.

**Big job rule:** first show the user a short plan (scope, inputs found/missing, outputs, rough run time) and wait for an explicit OK before running anything heavy.
