# CPM schedule
_DRAFT — must be reviewed and sealed by a licensed professional engineer before construction._

Code family: N/A

## Inputs
- activities: [{'id': 'A', 'wbs': '1.1', 'name': 'Mobilisation, site set-up, setting out', 'duration_d': 5}, {'id': 'B', 'wbs': '2.1', 'name': 'Excavate pads (+ dewatering, GW 1.0 m placeholder)', 'duration_d': 5, 'predecessors': ['A']}, {'id': 'C', 'wbs': '2.2', 'name': 'Blinding, pad footings F1 x12, column stubs', 'duration_d': 10, 'predecessors': ['B']}, {'id': 'D', 'wbs': '2.3', 'name': 'Tie/grade beams, backfill, slab-on-grade', 'duration_d': 10, 'predecessors': ['C']}, {'id': 'E', 'wbs': '3.1', 'name': 'GF columns', 'duration_d': 6, 'predecessors': ['D']}, {'id': 'F', 'wbs': '3.2', 'name': 'L1 beams + slab (form, rebar, pour)', 'duration_d': 12, 'predecessors': ['E']}, {'id': 'G', 'wbs': '3.3', 'name': 'FF columns', 'duration_d': 6, 'predecessors': ['F']}, {'id': 'H', 'wbs': '3.4', 'name': 'Roof beams + roof slab', 'duration_d': 12, 'predecessors': ['G']}, {'id': 'I', 'wbs': '3.5', 'name': 'Strike props, roof waterproofing', 'duration_d': 8, 'predecessors': ['H']}, {'id': 'J', 'wbs': '4.1', 'name': 'Blockwork infill GF', 'duration_d': 10, 'predecessors': ['F']}, {'id': 'K', 'wbs': '4.2', 'name': 'Blockwork infill FF', 'duration_d': 10, 'predecessors': ['H', 'J']}, {'id': 'L', 'wbs': '5.1', 'name': 'Pool excavation (+ dewatering)', 'duration_d': 4, 'predecessors': ['D']}, {'id': 'M', 'wbs': '5.2', 'name': 'Pool shell: floor + walls', 'duration_d': 10, 'predecessors': ['L']}, {'id': 'N', 'wbs': '5.3', 'name': 'Pool waterproofing, test fill, backfill', 'duration_d': 8, 'predecessors': ['M']}, {'id': 'O', 'wbs': '6.1', 'name': 'MEP rough-in', 'duration_d': 15, 'predecessors': ['K']}, {'id': 'P', 'wbs': '6.2', 'name': 'Plaster, screeds', 'duration_d': 15, 'predecessors': ['O', 'I']}, {'id': 'Q', 'wbs': '6.3', 'name': 'Windows, doors, finishes, MEP fit-off', 'duration_d': 25, 'predecessors': ['P']}, {'id': 'R', 'wbs': '7.1', 'name': 'Pool finishes + equipment, external works', 'duration_d': 10, 'predecessors': ['N', 'Q']}, {'id': 'S', 'wbs': '8.1', 'name': 'Snagging, handover', 'duration_d': 5, 'predecessors': ['R']}]

## Assumptions
- SITE DATA (PLACEHOLDER — demo only, not site data): island Example Island (demo); basic wind speed 60 m/s (≈134 mph), risk category II, exposure C; seismic Ss 0.30 g / S1 0.10 g, site class D; allowable bearing 150 kPa; groundwater 1.0 m below grade; marine exposure ACI C2, cover 50 mm. f'c 28 MPa, fy 420 MPa.
- ADDITIONAL PLACEHOLDERS added for the demo, not in the brief (PLACEHOLDER — demo only, not site data): soil unit weight 18 kN/m3, Ka 0.33, base friction 0.5, block wall 2.5 kPa, column k = 1.2, drift limit H/400, wind Cp/GCp coefficients, lap 40d, excavation working space 0.3 m; geometry and member sizes are demo trial sizes.
- Input assembly (tributary loads, unit conversions, governing-force selection) by projects/DEMO_villa/03_calcs/inputs/build_inputs.py; all design checks by engine/*.py.
- Durations are PLACEHOLDER planner values (demo), not a contractor programme.
- Finish-to-start links with zero lag only.
- Durations in working days; day 0 = project start; no calendar/holidays.
- Durations are user inputs; resource levelling not performed.

## Calculation
- A: ES=0 EF=5 LS=0 LF=5 TF=0
- B: ES=5 EF=10 LS=5 LF=10 TF=0
- C: ES=10 EF=20 LS=10 LF=20 TF=0
- D: ES=20 EF=30 LS=20 LF=30 TF=0
- E: ES=30 EF=36 LS=30 LF=36 TF=0
- L: ES=30 EF=34 LS=109 LF=113 TF=79
- F: ES=36 EF=48 LS=36 LF=48 TF=0
- M: ES=34 EF=44 LS=113 LF=123 TF=79
- G: ES=48 EF=54 LS=48 LF=54 TF=0
- J: ES=48 EF=58 LS=56 LF=66 TF=8
- N: ES=44 EF=52 LS=123 LF=131 TF=79
- H: ES=54 EF=66 LS=54 LF=66 TF=0
- I: ES=66 EF=74 LS=83 LF=91 TF=17
- K: ES=66 EF=76 LS=66 LF=76 TF=0
- O: ES=76 EF=91 LS=76 LF=91 TF=0
- P: ES=91 EF=106 LS=91 LF=106 TF=0
- Q: ES=106 EF=131 LS=106 LF=131 TF=0
- R: ES=131 EF=141 LS=131 LF=141 TF=0
- S: ES=141 EF=146 LS=141 LF=146 TF=0
- Project duration = 146 d; critical path = A -> B -> C -> D -> E -> F -> G -> H -> K -> O -> P -> Q -> R -> S

## Checks
| Check | Demand | Capacity | Unit | Util. | Verdict | Clause |
|---|---|---|---|---|---|---|

**Overall verdict: CHECK**

_DRAFT — must be reviewed and sealed by a licensed professional engineer before construction._