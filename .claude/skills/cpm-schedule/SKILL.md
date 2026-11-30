---
name: cpm-schedule
description: Critical path schedule (WBS, ES/EF/LS/LF, floats, critical path) with Gantt PNG, Excel and MS Project CSV; use when the user needs a programme, schedule or critical path.
model: haiku
argument-hint: <SLUG> [element or notes]
---
## When to use
Critical path schedule (WBS, ES/EF/LS/LF, floats, critical path) with Gantt PNG, Excel and MS Project CSV; use when the user needs a programme, schedule or critical path.

## Required inputs
Activities with id, name, wbs, duration_d (working days), predecessors (finish-to-start).
Never assume site data; anything missing is reported under Required inputs (verdict CHECK). See example_input.json.

## Steps
1. Write the input JSON (start from `.claude/skills/cpm-schedule/example_input.json`).
2. Run `ca run engine/schedule.py cpm --input <json> --out <project>/08_schedule`
3. Hand the results to the checker subagent before reporting.
4. Report outputs and any Required inputs to the user.

## Output files
schedule.md/.json, gantt.png, schedule.xlsx, schedule_msproject.csv. All carry the DRAFT stamp and an Assumptions section/sheet.

## Limitations
FS links, zero lag, no calendars or resource levelling; one critical path reported if several tie. DRAFT only — must be reviewed and sealed by a licensed professional engineer.

Arguments: `$ARGUMENTS` — first word = project SLUG in projects/ (ask if missing), rest = element or notes.
