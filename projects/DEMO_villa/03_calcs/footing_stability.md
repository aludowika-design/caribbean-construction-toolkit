# Footing stability under wind
_DRAFT — must be reviewed and sealed by a licensed professional engineer before construction._

Code family: US

## Inputs
- family: US
- B_m: 1.85
- L_m: 1.85
- G_kN: 201.77
- uplift_W_kN: 26.89
- H_W_kN: 12.86
- M_W_kNm: 24.24
- mu_base: 0.5
- lever_H_m: 0.5
- q_allow_kPa: 150.0

## Assumptions
- SITE DATA (PLACEHOLDER — demo only, not site data): island Example Island (demo); basic wind speed 60 m/s (≈134 mph), risk category II, exposure C; seismic Ss 0.30 g / S1 0.10 g, site class D; allowable bearing 150 kPa; groundwater 1.0 m below grade; marine exposure ACI C2, cover 50 mm. f'c 28 MPa, fy 420 MPa.
- ADDITIONAL PLACEHOLDERS added for the demo, not in the brief (PLACEHOLDER — demo only, not site data): soil unit weight 18 kN/m3, Ka 0.33, base friction 0.5, block wall 2.5 kPa, column k = 1.2, drift limit H/400, wind Cp/GCp coefficients, lap 40d, excavation working space 0.3 m; geometry and member sizes are demo trial sizes.
- Input assembly (tributary loads, unit conversions, governing-force selection) by projects/DEMO_villa/03_calcs/inputs/build_inputs.py; all design checks by engine/*.py.
- US strength combination 0.9D + 1.0W (ASCE 7).
- Wind actions are characteristic values supplied by the user (site wind speed not assumed).

## Calculation
- Stabilising V = 0.9*201.77 = 181.6 kN; uplift = 26.9 kN
- M_overturning (about toe) = 55.5 kNm; M_resisting = 168.0 kNm
- Sliding resistance = mu (V_stb - uplift) = 77.4 kN vs 12.9 kN

## Checks
| Check | Demand | Capacity | Unit | Util. | Verdict | Clause |
|---|---|---|---|---|---|---|
| Uplift | 26.9 | 182 | kN | 0.15 | PASS | clause to be verified |
| Overturning | 55.5 | 168 | kNm | 0.33 | PASS | clause to be verified |
| Sliding | 12.9 | 77.4 | kN | 0.17 | PASS | clause to be verified |
| Bearing under wind (service) | 80.2 | 150 | kPa | 0.53 | PASS | clause to be verified |

**Overall verdict: PASS**

_DRAFT — must be reviewed and sealed by a licensed professional engineer before construction._