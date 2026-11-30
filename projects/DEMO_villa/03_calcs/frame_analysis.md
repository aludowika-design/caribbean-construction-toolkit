# Frame analysis (US)
_DRAFT — must be reviewed and sealed by a licensed professional engineer before construction._

Code family: US

## Inputs
- nodes: {'A0': [0.0, 0.0, 0.0], 'A1': [0.0, 3.2, 0.0], 'A2': [0.0, 6.4, 0.0], 'B0': [5.0, 0.0, 0.0], 'B1': [5.0, 3.2, 0.0], 'B2': [5.0, 6.4, 0.0], 'C0': [10.0, 0.0, 0.0], 'C1': [10.0, 3.2, 0.0], 'C2': [10.0, 6.4, 0.0]}
- supports: {'A0': 'fixed', 'B0': 'fixed', 'C0': 'fixed'}
- combos: {'1.4D': {'D': 1.4}, '1.2D+1.6L+0.5Lr': {'D': 1.2, 'L': 1.6, 'Lr': 0.5}, '1.2D+1.6Lr+L': {'D': 1.2, 'Lr': 1.6, 'L': 1.0}, '1.2D+1.6Lr+0.5W': {'D': 1.2, 'Lr': 1.6, 'W': 0.5}, '1.2D+1.0W+L+0.5Lr': {'D': 1.2, 'W': 1.0, 'L': 1.0, 'Lr': 0.5}, '0.9D+1.0W': {'D': 0.9, 'W': 1.0}, 'SLS D+L': {'D': 1.0, 'L': 1.0, 'Lr': 1.0}, 'D only': {'D': 1.0}, 'W only': {'W': 1.0}, 'SLS drift 0.6W': {'W': 0.6}}
- plane: XY

## Assumptions
- SITE DATA (PLACEHOLDER — demo only, not site data): island Example Island (demo); basic wind speed 60 m/s (≈134 mph), risk category II, exposure C; seismic Ss 0.30 g / S1 0.10 g, site class D; allowable bearing 150 kPa; groundwater 1.0 m below grade; marine exposure ACI C2, cover 50 mm. f'c 28 MPa, fy 420 MPa.
- ADDITIONAL PLACEHOLDERS added for the demo, not in the brief (PLACEHOLDER — demo only, not site data): soil unit weight 18 kN/m3, Ka 0.33, base friction 0.5, block wall 2.5 kPa, column k = 1.2, drift limit H/400, wind Cp/GCp coefficients, lap 40d, excavation working space 0.3 m; geometry and member sizes are demo trial sizes.
- Input assembly (tributary loads, unit conversions, governing-force selection) by projects/DEMO_villa/03_calcs/inputs/build_inputs.py; all design checks by engine/*.py.
- Linear elastic first-order analysis (no P-Delta unless analysis='pdelta')
- Loads and combination factors are taken from the input (generate them with loads.py)
- Section/material properties as input; verify against manufacturer tables
- 2D frames ('plane': 'XY') restrain out-of-plane DOFs DZ, RX, RY at every node

## Calculation
- Analysed 9 nodes, 10 members, 10 combos

## Checks
| Check | Demand | Capacity | Unit | Util. | Verdict | Clause |
|---|---|---|---|---|---|---|
| Drift A1 1.4D | 0 | 0.0025 | - | 0.00 | PASS | clause to be verified |
| Drift A2 1.4D | 0 | 0.0025 | - | 0.00 | PASS | clause to be verified |
| Drift A1 1.2D+1.6L+0.5Lr | 0 | 0.0025 | - | 0.00 | PASS | clause to be verified |
| Drift A2 1.2D+1.6L+0.5Lr | 0 | 0.0025 | - | 0.00 | PASS | clause to be verified |
| Drift A1 1.2D+1.6Lr+L | 0 | 0.0025 | - | 0.00 | PASS | clause to be verified |
| Drift A2 1.2D+1.6Lr+L | 0 | 0.0025 | - | 0.00 | PASS | clause to be verified |
| Drift A1 1.2D+1.6Lr+0.5W | 0.0007 | 0.0025 | - | 0.28 | PASS | clause to be verified |
| Drift A2 1.2D+1.6Lr+0.5W | 0.0006 | 0.0025 | - | 0.24 | PASS | clause to be verified |
| Drift A1 1.2D+1.0W+L+0.5Lr | 0.0014 | 0.0025 | - | 0.56 | PASS | clause to be verified |
| Drift A2 1.2D+1.0W+L+0.5Lr | 0.0012 | 0.0025 | - | 0.48 | PASS | clause to be verified |
| Drift A1 0.9D+1.0W | 0.0014 | 0.0025 | - | 0.56 | PASS | clause to be verified |
| Drift A2 0.9D+1.0W | 0.0012 | 0.0025 | - | 0.48 | PASS | clause to be verified |
| Drift A1 SLS D+L | 0 | 0.0025 | - | 0.00 | PASS | clause to be verified |
| Drift A2 SLS D+L | 0 | 0.0025 | - | 0.00 | PASS | clause to be verified |
| Drift A1 D only | 0 | 0.0025 | - | 0.00 | PASS | clause to be verified |
| Drift A2 D only | 0 | 0.0025 | - | 0.00 | PASS | clause to be verified |
| Drift A1 W only | 0.0014 | 0.0025 | - | 0.56 | PASS | clause to be verified |
| Drift A2 W only | 0.0012 | 0.0025 | - | 0.48 | PASS | clause to be verified |
| Drift A1 SLS drift 0.6W | 0.0009 | 0.0025 | - | 0.36 | PASS | clause to be verified |
| Drift A2 SLS drift 0.6W | 0.0007 | 0.0025 | - | 0.28 | PASS | clause to be verified |

**Overall verdict: PASS**

_DRAFT — must be reviewed and sealed by a licensed professional engineer before construction._