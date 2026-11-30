---
name: model-quantities
description: Element counts and lengths/areas/volumes by IFC type and system from an IFC model into a BOQ; use when the user wants quantities from a BIM/IFC file.
model: haiku
argument-hint: <SLUG> [element or notes]
---
## When to use
Element counts and lengths/areas/volumes by IFC type and system from an IFC model into a BOQ; use when the user wants quantities from a BIM/IFC file.

## Required inputs
ifc_path to an IFC file containing IfcElementQuantity sets.
Never assume site data; anything missing is reported under Required inputs (verdict CHECK). See example_input.json.

## Steps
1. Write the input JSON (start from `.claude/skills/model-quantities/example_input.json`).
2. Run `ca run engine/quantities.py ifc --input <json> --out <project>/06_boq`
3. Hand the results to the checker subagent before reporting.
4. Report outputs and any Required inputs to the user.

## Output files
model_quantities.md/.json, boq_model.xlsx. All carry the DRAFT stamp and an Assumptions section/sheet.

## Limitations
Reads authored Qto sets only (no geometric re-measure); elements without Qto are listed as required inputs; BOQ codes left blank to map. DRAFT only — must be reviewed and sealed by a licensed professional engineer.

Arguments: `$ARGUMENTS` — first word = project SLUG in projects/ (ask if missing), rest = element or notes.
