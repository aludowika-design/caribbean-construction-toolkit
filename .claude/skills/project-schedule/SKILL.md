---
name: project-schedule
description: Build WBS, CPM schedule, critical path and Gantt.
argument-hint: <SLUG>
disable-model-invocation: true
model: haiku
---
# /project-schedule $ARGUMENTS

Delegate to planner-scheduler (skill cpm-schedule). Output 08_schedule/ (Excel + Gantt PNG).

All outputs DRAFT-stamped with an Assumptions section; write only inside projects/<SLUG>/.
