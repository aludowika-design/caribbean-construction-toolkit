# RC column design
_DRAFT — must be reviewed and sealed by a licensed professional engineer before construction._

Code family: US

## Inputs
- id: rc_column_C1_maxM
- family: US
- b_mm: 300.0
- h_mm: 300.0
- fc_MPa: 28.0
- fy_MPa: 420.0
- N_Ed_kN: 170.05
- M_Ed_kNm: 44.23
- bar_dia_mm: 16
- n_bars_per_face: 3
- exposure: weather_bar_le_16
- cover_mm: 50.0
- link_dia_mm: 10
- l0_m: 3.24
- braced: False
- _source: CC1 / 1.2D+1.0W+L+0.5Lr from frame_analysis.json; l0 = k lu = 1.2 x 2.7 m (k PLACEHOLDER, sway frame). M_Ed = max(frame Mz 44.2264 kNm, ACI min Pu(15+0.03h) = 4.08 kNm). Cover 50.0 mm = PLACEHOLDER — demo only, not site data.

## Assumptions
- SITE DATA (PLACEHOLDER — demo only, not site data): island Example Island (demo); basic wind speed 60 m/s (≈134 mph), risk category II, exposure C; seismic Ss 0.30 g / S1 0.10 g, site class D; allowable bearing 150 kPa; groundwater 1.0 m below grade; marine exposure ACI C2, cover 50 mm. f'c 28 MPa, fy 420 MPa.
- ADDITIONAL PLACEHOLDERS added for the demo, not in the brief (PLACEHOLDER — demo only, not site data): soil unit weight 18 kN/m3, Ka 0.33, base friction 0.5, block wall 2.5 kPa, column k = 1.2, drift limit H/400, wind Cp/GCp coefficients, lap 40d, excavation working space 0.3 m; geometry and member sizes are demo trial sizes.
- Input assembly (tributary loads, unit conversions, governing-force selection) by projects/DEMO_villa/03_calcs/inputs/build_inputs.py; all design checks by engine/*.py.
- ACI specified cover for 'weather_bar_le_16' = 40 mm
- Bars equally on the two faces perpendicular to bending; side bars ignored
- Second-order effects NOT computed; slenderness only flagged
- N_Ed_kN / M_Ed_kNm are factored ULS; M_Ed includes min. eccentricity by user
- ACI r = 0.3h; braced limit 34-12(M1/M2) <= 40 (M1/M2 default +1.0, conservative); sway limit 22; l0_m = k*lu supplied by user
- SLENDER column: second-order moments must be added - result is CHECK

## Required inputs
- second-order analysis (column is slender)

## Calculation
- d' = 68 mm, As per face = 603 mm2, N_max = 1362 kN
- Moment capacity at N_Ed = 66.0 kNm (strain compatibility)
- k lu / r = 36.0; limit = 22.0

## Checks
| Check | Demand | Capacity | Unit | Util. | Verdict | Clause |
|---|---|---|---|---|---|---|
| Axial N_Ed / N_max | 170 | 1.36e+03 | kN | 0.12 | PASS | clause to be verified |
| Moment M_Ed / M_Rd(N_Ed) | 44.2 | 66 | kNm | 0.67 | PASS | clause to be verified |
| Reinforcement ratio rho / rho_max | 0.0134 | 0.08 | - | 0.17 | PASS | clause to be verified |
| rho_min / rho | 0.01 | 0.0134 | - | 0.75 | PASS | clause to be verified |

**Overall verdict: CHECK**

_DRAFT — must be reviewed and sealed by a licensed professional engineer before construction._