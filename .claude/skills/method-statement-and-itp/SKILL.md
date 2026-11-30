---
name: method-statement-and-itp
description: Generate a method statement plus matching inspection and test plan (hold/witness points) from templates; use when the user needs a method statement, ITP or QA checklist for an activity.
model: haiku
argument-hint: <SLUG> [element or notes]
---
## When to use
Generate a method statement plus matching inspection and test plan (hold/witness points) from templates; use when the user needs a method statement, ITP or QA checklist for an activity.

## Required inputs
ms_no, activity, project, revision, scope, references, resources, sequence, hazards, quality, itp_items (check, criteria, frequency, point H/W/R, record).
Never assume site data; anything missing is reported under Required inputs (verdict CHECK). See example_input.json.

## Steps
1. Write the input JSON (start from `.claude/skills/method-statement-and-itp/example_input.json`).
2. Run `ca run engine/report.py method-statement --input <json> --out <project>/09_reports`
3. Hand the results to the checker subagent before reporting.
4. Report outputs and any Required inputs to the user.

## Output files
method_statement_<no>.md/.docx and itp_checklist_<no>.md/.docx. All carry the DRAFT stamp and an Assumptions section/sheet.

## Limitations
Generic template; acceptance criteria must come from project specs. DRAFT only — must be reviewed and sealed by a licensed professional engineer.

Arguments: `$ARGUMENTS` — first word = project SLUG in projects/ (ask if missing), rest = element or notes.
