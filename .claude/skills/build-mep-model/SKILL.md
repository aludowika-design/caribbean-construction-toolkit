---
name: build-mep-model
description: Build the MEP model (ducts, pipes, conduits/trays, sprinklers) from blueprint JSON and plain-English system descriptions.
argument-hint: <SLUG> [descriptions file]
disable-model-invocation: true
model: sonnet
---
# /build-mep-model $ARGUMENTS

1. Need projects/<SLUG>/02_design/blueprint.json and system descriptions (draft them for the user to edit if missing: 01_brief/systems.md).
2. Delegate to bim-mep-modeler (skill text-to-mep-model) → 05_bim/model.ifc (+ Blender via MCP if connected).
3. Immediately run /clash-check, then the checker.

All outputs DRAFT-stamped with an Assumptions section; write only inside projects/<SLUG>/.
