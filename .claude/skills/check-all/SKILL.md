---
name: check-all
description: Run the independent checker subagent on every calc, model and report in ALL project folders under projects/. Use when the user asks to check, audit or review everything.
model: haiku
context: fork
---
1. List every folder under projects/ (skip `_TEMPLATE`). For each, list files in 03_calcs, 05_bim, 09_reports without a matching `*_checker_review.md`.
2. For each such file, delegate to the `checker` subagent with ONLY the input files and the output file (not the authoring reasoning).
3. Save each review next to the file as `<name>_checker_review.md`; summarise PASS/FAIL/CHECK per project. Never modify the user's original source files.
