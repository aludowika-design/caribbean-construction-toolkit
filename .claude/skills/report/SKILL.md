---
name: report
description: Assemble the calculation report (PDF/DOCX) or executive summary for a project.
argument-hint: <SLUG> [calc|summary]
disable-model-invocation: true
model: haiku
---
# /report $ARGUMENTS

Delegate to document-controller (skill calc-report) using reviewed results in 03_calcs and checker reviews. Every page DRAFT-stamped. Output 09_reports/.

All outputs DRAFT-stamped with an Assumptions section; write only inside projects/<SLUG>/.
