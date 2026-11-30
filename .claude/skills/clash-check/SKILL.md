---
name: clash-check
description: Run hard + clearance clash detection on the project IFC model and write the coordination report.
argument-hint: <SLUG>
disable-model-invocation: true
model: sonnet
---
# /clash-check $ARGUMENTS

Delegate to clash-coordinator (skill clash-detection) on projects/<SLUG>/05_bim/*.ifc; outputs clash list, reroutes, coordination report PDF in 05_bim/. Then checker review.

All outputs DRAFT-stamped with an Assumptions section; write only inside projects/<SLUG>/.
