# Seismic equivalent lateral force (simplified)
_DRAFT — must be reviewed and sealed by a licensed professional engineer before construction._

Code family: US

## Inputs
- family: US
- SDS: None
- SD1: None
- R: 3.0
- Ie: 1.0
- hn_m: 6.4
- W_kN: None
- TL_s: None
- _note: Ss = 0.30 g, S1 = 0.10 g, site class D (PLACEHOLDER — demo only, not site data). The engine needs SDS/SD1 and has no Ss/S1 -> SDS/SD1 conversion (site coefficients Fa/Fv); left REQUIRED. R = 3 (ordinary RC moment frame, clause to be verified). W_kN, TL_s required.

## Assumptions
- SITE DATA (PLACEHOLDER — demo only, not site data): island Example Island (demo); basic wind speed 60 m/s (≈134 mph), risk category II, exposure C; seismic Ss 0.30 g / S1 0.10 g, site class D; allowable bearing 150 kPa; groundwater 1.0 m below grade; marine exposure ACI C2, cover 50 mm. f'c 28 MPa, fy 420 MPa.
- ADDITIONAL PLACEHOLDERS added for the demo, not in the brief (PLACEHOLDER — demo only, not site data): soil unit weight 18 kN/m3, Ka 0.33, base friction 0.5, block wall 2.5 kPa, column k = 1.2, drift limit H/400, wind Cp/GCp coefficients, lap 40d, excavation working space 0.3 m; geometry and member sizes are demo trial sizes.
- Input assembly (tributary loads, unit conversions, governing-force selection) by projects/DEMO_villa/03_calcs/inputs/build_inputs.py; all design checks by engine/*.py.

## Required inputs
- SDS
- SD1
- W_kN
- TL_s

## Calculation

## Checks
| Check | Demand | Capacity | Unit | Util. | Verdict | Clause |
|---|---|---|---|---|---|---|

**Overall verdict: CHECK**

_DRAFT — must be reviewed and sealed by a licensed professional engineer before construction._