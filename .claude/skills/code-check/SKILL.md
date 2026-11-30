---
name: code-check
description: Draft building-code rule check on building_model.json (egress, stairs, sprinklers, alarms, venting, clashes, local zoning setbacks): 'X/Y passed' JSON/MD/PDF plus fixes. Use after route-mep/clash-check or for a code check or 'what fails the code'.
model: sonnet
context: fork
argument-hint: <SLUG> [element or notes]
---
DRAFT — must be reviewed and sealed by a licensed professional engineer before construction.

## When to use
After `/route-mep` and `/clash-check` (workflow: plans → route-mep → clash-check → **code-check** → mep-viewer → BOQ/cost), or whenever the user asks which code checks a model passes or fails.

## Required inputs
- `<project>/05_bim/building_model.json` (format: docs/specs/building_model_schema.md).
- Clash report `clashes.json` from engine/clash.py for the zero-clash rule (without it that rule is CHECK).
- Rule set(s): `US_generic` or `EC_generic` (from brief `code_family`), plus the local template set (`caribbean_template`, all clauses "to be verified") when the project is in the Caribbean. Never mix US and EC in one design.
- **Code PDFs + local rules from the user to verify clauses** (IBC/IFC, IPC/UPC, IMC/UMC, NFPA 13/14/72, NEC, or the national EU regulation + EN standards; the local building ordinance, zoning plan and setback lines from the planning authority, fire-department limits). Until supplied, every rule is unverified.
- For local/site rules: optional `site` block in building_model.json — `plot_polygon_m`, `front_edge_indices`, `lowest_original_ground_m`, `plot_area_m2`, `pools`, `outbuildings`, `main_buildings_count`, `parking_spaces`, `fire_wells_m`, `fire_access_points_m`, `confirmed_limits`. Missing data → CHECK with the input listed. Ask the user; never invent it.

## Steps
1. `ca run engine/code_check.py check --input <project>/05_bim/building_model.json --rules US_generic,caribbean_template --out <project>/05_bim/code_check --clashes <project>/05_bim/clash/clashes.json`
   (`--rules` may be omitted: taken from brief `code_family` + `jurisdiction`.)
2. Report the headline ("X/Y checks passed · N clashes"), every ✗ with its proposed fix, and every ? with its required input.
3. Proposed fixes are in `fixes.json` with `approved: false`. Ask the user which fixes to approve; only then re-route (route-mep / text-to-mep-model) and re-run clash-check and code-check. Never auto-apply.
4. Hand the model and results to the `checker` subagent before reporting.

## How to verify a rule
Only user-provided code text can verify a rule. When the user supplies the text (PDF/page):
1. Find the requirement in that text; read the exact clause/table number and limit.
2. In `data/code_rules/<set>.yaml` set `clause` (exact number as printed), `source_document` (file name + edition), `source_page` (page number), correct the param `value` and change its `limit_source` to "from <document> p<page>", then `verified: true`.
3. If the text differs from the typical value, say so to the user. If the clause cannot be found, leave `clause: "clause to be verified"` and `verified: false`.
4. Re-run the tests (`python -m pytest -q tests/test_code_check.py`); the test that forbids `verified: true` must then be updated to allow it only with `source_document` + `source_page` — ask the user before changing it.
The engine treats a rule as verified only if it has `verified: true`, a `source_document` and a real clause.

## Output files
In `--out`: `code_check.json` (machine-readable, for the mep-viewer code-check panel: summary, per-rule status/measured/limit/clause/verified/elements/fixes), `code_check.md` and `code_check.pdf` (headline, one line per check with ✓/✗/?, measured vs limit, clause, verified flag, fix; DRAFT stamp on every page; Assumptions; Required inputs), `fixes.json` (proposed fixes, not applied).

## Limitations
- **Never claims compliance.** All limits are typical start values ("typical value — confirm against code text"); clauses are "clause to be verified" until the user's code text is checked. PASS means "passes the typical value", not "complies".
- Travel distance: networkx over doors (Euclidean inside each room, most remote polygon point); straight line × 1.5 only where no door path exists. Furniture/internal obstacles ignored.
- Sprinklers checked by area per head only (no spacing, wall distance, obstruction or hydraulics — use fire-sprinkler-layout).
- The local rule set is a template: its values come from the user's own project files, not from any official text; project-specific values (height limit, density, parking, fire well) stay CHECK until confirmed per plot. Fire-department and utility-provider items are always CHECK until they answer.
- Window sizes are taken as clear opening; code exemptions (sprinklered, two exits) are not applied automatically.

Arguments: `$ARGUMENTS` — first word = project SLUG in projects/ (ask if missing), rest = element or notes.
