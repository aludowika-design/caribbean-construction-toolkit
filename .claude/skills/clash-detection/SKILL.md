---
name: clash-detection
description: Detect hard/clearance clashes between structure and MEP, suggest reroutes, write a coordination report PDF. Use after building or changing a BIM/MEP model or for clash/coordination checks.
model: sonnet
argument-hint: <SLUG> [element or notes]
---
## When to use
After text-to-mep-model, or whenever MEP/structure coordination is requested.

## Required inputs
elements.json from engine/bim.py. Clearances from data/mep_clearances.csv (placeholders until the project confirms them); pairs without a rule are listed as required inputs.

## Steps
1. `ca run engine/clash.py detect --input <project>/05_bim/elements.json --out <project>/05_bim/clash`
2. Review clashes; apply suggestions by editing the system spec and rebuilding.
3. Hand results to the checker subagent before reporting.

## Output files
clashes.json, clashes.csv (stamp + assumptions header), snapshots/C###.png (plan + section), coordination_report.pdf.

## Limitations
Axis-aligned boxes; same-system and structure-structure pairs skipped; reroute suggestions ignore knock-on clashes; snapshots limited to 20.

Arguments: `$ARGUMENTS` — first word = project SLUG in projects/ (ask if missing), rest = element or notes.
