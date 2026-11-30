# Roof / canopy wind uplift
_DRAFT — must be reviewed and sealed by a licensed professional engineer before construction._

Code family: US

## Inputs
- family: US
- q_kPa: 1.7092
- c_net: -1.08
- area_m2: 120.0
- gk_kPa: 5.85
- _note: Whole roof slab, MWFRS Cp -0.9 minus GCpi +0.18 (placeholders); q from wind_roof_cc (PLACEHOLDER — demo only, not site data).

## Assumptions
- SITE DATA (PLACEHOLDER — demo only, not site data): island Example Island (demo); basic wind speed 60 m/s (≈134 mph), risk category II, exposure C; seismic Ss 0.30 g / S1 0.10 g, site class D; allowable bearing 150 kPa; groundwater 1.0 m below grade; marine exposure ACI C2, cover 50 mm. f'c 28 MPa, fy 420 MPa.
- ADDITIONAL PLACEHOLDERS added for the demo, not in the brief (PLACEHOLDER — demo only, not site data): soil unit weight 18 kN/m3, Ka 0.33, base friction 0.5, block wall 2.5 kPa, column k = 1.2, drift limit H/400, wind Cp/GCp coefficients, lap 40d, excavation working space 0.3 m; geometry and member sizes are demo trial sizes.
- Input assembly (tributary loads, unit conversions, governing-force selection) by projects/DEMO_villa/03_calcs/inputs/build_inputs.py; all design checks by engine/*.py.
- Favourable dead factor 0.9, wind factor 1.0 (US).

## Calculation
- Uplift = |c_net| q A = 221.51 kN
- Dead = gk A = 702.00 kN
- Net design uplift = 1.0W - 0.9G = -410.29 kN

## Checks
| Check | Demand | Capacity | Unit | Util. | Verdict | Clause |
|---|---|---|---|---|---|---|
| Dead load resists uplift | 222 | 632 | kN | 0.35 | PASS | clause to be verified |

**Overall verdict: PASS**

_DRAFT — must be reviewed and sealed by a licensed professional engineer before construction._