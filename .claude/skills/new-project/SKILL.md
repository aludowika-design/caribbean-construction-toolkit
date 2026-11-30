---
name: new-project
description: Start a new project from projects/_TEMPLATE.
argument-hint: <SLUG>
disable-model-invocation: true
model: opus
---
# /new-project $ARGUMENTS

1. Copy projects/_TEMPLATE to projects/<SLUG>/ and fill project.yaml with the REQUIRED INPUT fields (island/country, code family, wind, seismic, soil, exposure class). Ask for anything missing; never guess.
2. Run the /brief interview (rounds: money, site, programme, design & codes, time & team, edge cases). Never design before the brief exists.
3. Ask the project-manager agent for the task plan.

All outputs DRAFT-stamped with an Assumptions section; write only inside projects/<SLUG>/.

**Big job rule:** first show the user a short plan (scope, inputs found/missing, outputs, rough run time) and wait for an explicit OK before running anything heavy.
