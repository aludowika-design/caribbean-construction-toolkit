# RC column design
_DRAFT — must be reviewed and sealed by a licensed professional engineer before construction._

Code family: US

## Inputs
- id: rc_column_C1_maxN
- family: US
- b_mm: 300.0
- h_mm: 300.0
- fc_MPa: 28.0
- fy_MPa: 420.0
- N_Ed_kN: 445.39
- M_Ed_kNm: 10.69
- bar_dia_mm: 16
- n_bars_per_face: 3
- exposure: weather_bar_le_16
- cover_mm: 50.0
- link_dia_mm: 10
- l0_m: 3.24
- braced: False
- durability_exposure: ['C2']

## Assumptions
- ACI specified cover for 'weather_bar_le_16' = 40 mm
- ACI durability exposure C2 recorded (separate from cover condition 'weather_bar_le_16'): durability requirements (max w/cm, min f'c, cementitious type, air, chloride limits) for these classes to be verified against ACI 318 - clause to be verified
- min f'c / max w/cm for the durability classes not supplied (fc_min_durability_MPa, w_cm_max) - not checked
- Bars equally on the two faces perpendicular to bending; side bars ignored
- Second-order effects: computed only for slender columns (ACI non-sway moment magnifier / EC2 nominal curvature, simplified); US sway columns need a second-order analysis
- N_Ed_kN / M_Ed_kNm are factored ULS; M_Ed includes min. eccentricity by user
- ACI r = 0.3h; braced limit 34-12(M1/M2) <= 40 (M1/M2 default +1.0, conservative); sway limit 22; l0_m = k*lu supplied by user
- SLENDER SWAY column: sway magnification (delta_s) not computed here
- Re-run 2026-11-24 of inputs/column_maxN.json after engine fixes; inputs unchanged except below.
- ACI durability exposure C2 (marine) = PLACEHOLDER — demo only, not site data; cover condition stays 'weather_bar_le_16' with 50 mm cover override (PLACEHOLDER).

## Required inputs
- M_second_order_kNm (slender sway column: moment from a second-order / P-Delta frame analysis, or delta_s M2s; clause to be verified)

## Calculation
- d' = 68 mm, As per face = 603 mm2, N_max = 1362 kN
- Moment capacity at N_Ed = 73.7 kNm (strain compatibility)
- k lu / r = 36.0; limit = 22.0

## Checks
| Check | Demand | Capacity | Unit | Util. | Verdict | Clause |
|---|---|---|---|---|---|---|
| Axial N_Ed / N_max | 445 | 1.36e+03 | kN | 0.33 | PASS | clause to be verified |
| Moment M_Ed / M_Rd(N_Ed) | 10.7 | 73.7 | kNm | 0.14 | PASS | clause to be verified |
| Reinforcement ratio rho / rho_max | 0.0134 | 0.08 | - | 0.17 | PASS | clause to be verified |
| rho_min / rho | 0.01 | 0.0134 | - | 0.75 | PASS | clause to be verified |

**Overall verdict: CHECK**

_DRAFT — must be reviewed and sealed by a licensed professional engineer before construction._