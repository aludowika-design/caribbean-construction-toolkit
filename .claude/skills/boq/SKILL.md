---
name: boq
description: Produce quantity take-off / BOQ and bar bending schedule (Excel).
argument-hint: <SLUG> [from-drawings|from-model]
disable-model-invocation: true
model: haiku
---
# /boq $ARGUMENTS

Delegate to quantity-surveyor (skills quantity-takeoff-boq, model-quantities, bar-bending-schedule). Output 06_boq/*.xlsx with DRAFT stamp and assumptions sheet.

All outputs DRAFT-stamped with an Assumptions section; write only inside projects/<SLUG>/.
