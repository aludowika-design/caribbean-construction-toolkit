---
name: design-element
description: Design one structural element (beam, column, slab, footing, wall, pool wall, steel member, pergola).
argument-hint: <SLUG> <element> [description]
disable-model-invocation: true
model: opus
---
# /design-element $ARGUMENTS

1. Read projects/<SLUG>/project.yaml; stop with Required inputs if site data or code family missing.
2. Delegate to structural-engineer (or geotechnical-civil for footings/retaining) with the matching skill.
3. Send inputs + outputs only to the checker; save its review next to the calc.
4. Report verdict, utilizations and open items.

All outputs DRAFT-stamped with an Assumptions section; write only inside projects/<SLUG>/.
