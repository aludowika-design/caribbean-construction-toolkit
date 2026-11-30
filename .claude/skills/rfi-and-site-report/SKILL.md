---
name: rfi-and-site-report
description: Generate an RFI or daily/weekly site report (Markdown + DOCX) from templates; use when the user needs to raise an RFI or record site progress.
model: haiku
argument-hint: <SLUG> [element or notes]
---
## When to use
Generate an RFI or daily/weekly site report (Markdown + DOCX) from templates; use when the user needs to raise an RFI or record site progress.

## Required inputs
Template fields (rfi: rfi_no, project, to, from, discipline, due_date, subject, question, references, proposed_solution, impact; site-report: report_no, weather, prepared_by, workforce, progress, inspections, hse, issues). Use command site-report for site reports.
Never assume site data; anything missing is reported under Required inputs (verdict CHECK). See example_input.json.

## Steps
1. Write the input JSON (start from `.claude/skills/rfi-and-site-report/example_input.json`).
2. Run `ca run engine/report.py rfi --input <json> --out <project>/09_reports`
3. Hand the results to the checker subagent before reporting.
4. Report outputs and any Required inputs to the user.

## Output files
rfi_<no>.md/.docx or site_report_<no>.md/.docx. All carry the DRAFT stamp and an Assumptions section/sheet.

## Limitations
Missing fields become TBC and are listed under Required inputs; not sent anywhere. DRAFT only — must be reviewed and sealed by a licensed professional engineer.

Arguments: `$ARGUMENTS` — first word = project SLUG in projects/ (ask if missing), rest = element or notes.
