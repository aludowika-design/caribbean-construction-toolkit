# Pad footing design
_DRAFT — must be reviewed and sealed by a licensed professional engineer before construction._

Code family: US

## Inputs
- family: US
- N_G_kN: 313.78
- N_Q_kN: 57.6
- q_allow_kPa: 150.0
- cx_mm: 300.0
- cy_mm: 300.0
- h_mm: 500.0
- cover_mm: 75.0
- bar_mm: 16
- fck_MPa: 28.0
- fy_MPa: 420.0
- M_kNm: 0.0
- B_m: 1.85
- soil_over_m: 0.5
- gamma_soil_kN_per_m3: 18.0

## Assumptions
- SITE DATA (PLACEHOLDER — demo only, not site data): island Example Island (demo); basic wind speed 60 m/s (≈134 mph), risk category II, exposure C; seismic Ss 0.30 g / S1 0.10 g, site class D; allowable bearing 150 kPa; groundwater 1.0 m below grade; marine exposure ACI C2, cover 50 mm. f'c 28 MPa, fy 420 MPa.
- ADDITIONAL PLACEHOLDERS added for the demo, not in the brief (PLACEHOLDER — demo only, not site data): soil unit weight 18 kN/m3, Ka 0.33, base friction 0.5, block wall 2.5 kPa, column k = 1.2, drift limit H/400, wind Cp/GCp coefficients, lap 40d, excavation working space 0.3 m; geometry and member sizes are demo trial sizes.
- Input assembly (tributary loads, unit conversions, governing-force selection) by projects/DEMO_villa/03_calcs/inputs/build_inputs.py; all design checks by engine/*.py.
- Square pad, column centric; uniform soil pressure for strength checks.
- Footing self-weight 25.0 kN/m3 concrete plus soil over footing included in bearing.
- Bearing check uses characteristic (service) loads against allowable pressure.
- Strength checks use net factored pressure (self-weight cancels its own shear/moment).
- No shear reinforcement; single layer each way at depth d = h - cover - bar.
- US strength factors 1.2D + 1.6L (ASCE 7 basic combination).

## Calculation
- N_sls = 371.4 kN; self-weight+overburden = 21.50 kPa
- B = 1.85 m (A = 3.42 m2); q_max = 130.0 kPa, q_min = 130.0 kPa
- N_Ed = 1.2*313.78 + 1.6*57.6 = 468.7 kN; q_u = 136.9 kPa
- d = 409 mm; cantilever from column face a = 0.775 m
- M_face = q_u a^2/2 = 41.1 kNm/m; As = 268, As,min = 900 -> As,req = 900 mm2/m
- One-way shear at d from face: V = 50.1 kN/m, capacity = 275.9 kN/m
- Punching at d/2: b0 = 2.836 m, Vu = 399.9 kN, vu = 0.345 MPa, phi vc = 1.310 MPa

## Checks
| Check | Demand | Capacity | Unit | Util. | Verdict | Clause |
|---|---|---|---|---|---|---|
| Bearing pressure (service) | 130 | 150 | kPa | 0.87 | PASS | clause to be verified |
| One-way shear at d from face | 50.1 | 276 | kN/m | 0.18 | PASS | clause to be verified |
| Punching shear at d/2 | 0.345 | 1.31 | MPa | 0.26 | PASS | clause to be verified |

**Overall verdict: PASS**

_DRAFT — must be reviewed and sealed by a licensed professional engineer before construction._