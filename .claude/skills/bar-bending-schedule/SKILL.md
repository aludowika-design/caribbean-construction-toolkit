---
name: bar-bending-schedule
description: Bar bending schedule (BS 8666 simple shapes 00/11/21, cut lengths, mass 0.00617 d^2 kg/m) to Excel; use when the user needs a BBS or rebar weights from bar marks.
model: haiku
argument-hint: <SLUG> [element or notes]
---
## When to use
Bar bending schedule (BS 8666 simple shapes 00/11/21, cut lengths, mass 0.00617 d^2 kg/m) to Excel; use when the user needs a BBS or rebar weights from bar marks.

## Required inputs
Bars with mark, member, d_mm, shape_code, A_mm/B_mm/C_mm, optional r_mm, n_members, n_bars.
Never assume site data; anything missing is reported under Required inputs (verdict CHECK). See example_input.json.

## Steps
1. Write the input JSON (start from `.claude/skills/bar-bending-schedule/example_input.json`).
2. Run `ca run engine/quantities.py bbs --input <json> --out <project>/03_calcs`
3. Hand the results to the checker subagent before reporting.
4. Report outputs and any Required inputs to the user.

## Output files
bbs.md/.json, bbs.xlsx (BBS + Assumptions). All carry the DRAFT stamp and an Assumptions section/sheet.

## Limitations
Only shapes 00, 11, 21; formulas and default bend radius must be verified against BS 8666; no wastage. DRAFT only — must be reviewed and sealed by a licensed professional engineer.

Arguments: `$ARGUMENTS` — first word = project SLUG in projects/ (ask if missing), rest = element or notes.
