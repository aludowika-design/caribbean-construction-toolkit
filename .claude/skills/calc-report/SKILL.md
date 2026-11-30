---
name: calc-report
description: Compile CalcResult JSON files into a calculation report PDF and DOCX with cover, index, assumptions, results and DRAFT stamp on every page; use when the user wants a calc report or package.
model: haiku
argument-hint: <SLUG> [element or notes]
---
## When to use
Compile CalcResult JSON files into a calculation report PDF and DOCX with cover, index, assumptions, results and DRAFT stamp on every page; use when the user wants a calc report or package.

## Required inputs
project name; results: list of CalcResult .json paths.
Never assume site data; anything missing is reported under Required inputs (verdict CHECK). See example_input.json.

## Steps
1. Write the input JSON (start from `.claude/skills/calc-report/example_input.json`).
2. Run `ca run engine/report.py calc-report --input <json> --out <project>/09_reports`
3. Hand the results to the checker subagent before reporting.
4. Report outputs and any Required inputs to the user.

## Output files
calc_report.pdf, calc_report.docx. All carry the DRAFT stamp and an Assumptions section/sheet.

## Limitations
Text-only layout; no figures embedded. DRAFT only — must be reviewed and sealed by a licensed professional engineer.

Arguments: `$ARGUMENTS` — first word = project SLUG in projects/ (ask if missing), rest = element or notes.
