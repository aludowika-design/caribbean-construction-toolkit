---
name: quantity-takeoff-boq
description: Quantity take-off (concrete m3, formwork m2, rebar kg, blockwork m2, excavation m3) from an element list into a BOQ Excel; use when the user needs quantities or a BOQ from dimensions.
model: haiku
argument-hint: <SLUG> [element or notes]
---
## When to use
Quantity take-off (concrete m3, formwork m2, rebar kg, blockwork m2, excavation m3) from an element list into a BOQ Excel; use when the user needs quantities or a BOQ from dimensions.

## Required inputs
Element list with id, kind (slab/beam/column/wall/footing/blockwork/excavation), L_m, B_m, H_m or D_m, count; rebar_kg_per_m3 per concrete element; bulking factor per excavation (soil-specific, never assumed).
Never assume site data; anything missing is reported under Required inputs (verdict CHECK). See example_input.json.

## Steps
1. Write the input JSON (start from `.claude/skills/quantity-takeoff-boq/example_input.json`).
2. Run `ca run engine/quantities.py takeoff --input <json> --out <project>/06_boq`
3. Hand the results to the checker subagent before reporting.
4. Report outputs and any Required inputs to the user.

## Output files
takeoff.md/.json, boq_takeoff.xlsx (sheets BOQ + Assumptions). All carry the DRAFT stamp and an Assumptions section/sheet.

## Limitations
Simple prismatic shapes only; rebar by kg/m3 rate; codes default to data/unit_rates_SAMPLE.csv codes (override via 'codes'). DRAFT only — must be reviewed and sealed by a licensed professional engineer.

Arguments: `$ARGUMENTS` — first word = project SLUG in projects/ (ask if missing), rest = element or notes.
