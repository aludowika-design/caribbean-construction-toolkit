---
name: brief
description: Interview the user and write/update the project brief before design: budget, plot, programme, style, codes, deadlines, financing, permits, risks. Use for 'brief', 'new project intake', 'start designing X' or REQUIRED INPUT fields in project.yaml.
argument-hint: <SLUG>
model: opus
disable-model-invocation: true
---
# /brief $ARGUMENTS
Interview with the AskUserQuestion tool (2–4 questions per round, options + "Other"); never guess an answer.
Read projects/<SLUG>/project.yaml first and ask only what is missing.

Rounds:
1. **Goal & money** — use (villa / apartments / hotel / commercial / pool / roads), target budget (USD + XCG), financing
   (equity / bank / presales), return target, land status.
2. **Site** — island and location, plot size and shape, local zoning (setbacks, height, coverage, parking), soil report?,
   flood / storm-surge level, access, utilities (utility provider), neighbours.
3. **Programme** — units/rooms and sizes, storeys, parking, pool and outdoor, MEP level (AC, solar, domotica), brand
   standards, accessibility.
4. **Design & codes** — style and references, materials, code family (EC or US — never mixed),
   wind speed, seismic data, exposure class.
5. **Time & team** — deadlines (permit, start, opening), architect, structural engineer of record (**who signs/seals**),
   contractor, approvals needed.
6. **Edge cases you raise yourself** (pick the relevant ones): hurricane-season start, groundwater/flotation, salt air,
   phasing and presales gates, OB/import duties, FX, supplier lead times, neighbour objections, insurance.

Then: write projects/<SLUG>/01_brief/brief.md (answers + open items + DRAFT stamp + Assumptions) and fill project.yaml
(code_family, basic_wind_speed, seismic_data, soil_data, exposure_class, budget, deadlines). Reply with ≤ 8 lines:
what is now known, what is still missing.
