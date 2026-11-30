---
name: read-blueprint
description: Extract grids, levels, rooms, walls, openings and dimensions from blueprint photos/PDFs into JSON.
argument-hint: <SLUG> <file(s)>
disable-model-invocation: true
model: sonnet
context: fork
---
# /read-blueprint $ARGUMENTS

1. Delegate to blueprint-reader with skill blueprint-to-json; output projects/<SLUG>/02_design/blueprint.json.
2. Show the user the low-confidence items list and ask them to confirm/correct.

All outputs DRAFT-stamped with an Assumptions section; write only inside projects/<SLUG>/.
