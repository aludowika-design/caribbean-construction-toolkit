# RC beam design
_DRAFT — must be reviewed and sealed by a licensed professional engineer before construction._

Code family: US

## Inputs
- id: rc_beam_B1
- family: US
- b_mm: 250.0
- h_mm: 500.0
- fc_MPa: 28.0
- fy_MPa: 420.0
- M_Ed_kNm: 124.91
- V_Ed_kN: 132.83
- bar_dia_mm: 16.0
- n_bars: 4
- exposure: weather_bar_le_16
- cover_mm: 50.0
- link_dia_mm: 10.0
- Asw_mm2: 157.1
- s_mm: 150
- bar_spacing_mm: 38.0
- _source: Mu from BAB1 / 1.2D+1.0W+L+0.5Lr; Vu from BAB1 / 1.2D+1.6L+0.5Lr (frame_analysis.json, member abs max incl. centreline values - conservative). Cover 50.0 mm = PLACEHOLDER — demo only, not site data (marine C2); engine has no 'C2' key for US, so ACI condition 'weather_bar_le_16' with cover override is used.

## Assumptions
- SITE DATA (PLACEHOLDER — demo only, not site data): island Example Island (demo); basic wind speed 60 m/s (≈134 mph), risk category II, exposure C; seismic Ss 0.30 g / S1 0.10 g, site class D; allowable bearing 150 kPa; groundwater 1.0 m below grade; marine exposure ACI C2, cover 50 mm. f'c 28 MPa, fy 420 MPa.
- ADDITIONAL PLACEHOLDERS added for the demo, not in the brief (PLACEHOLDER — demo only, not site data): soil unit weight 18 kN/m3, Ka 0.33, base friction 0.5, block wall 2.5 kPa, column k = 1.2, drift limit H/400, wind Cp/GCp coefficients, lap 40d, excavation working space 0.3 m; geometry and member sizes are demo trial sizes.
- Input assembly (tributary loads, unit conversions, governing-force selection) by projects/DEMO_villa/03_calcs/inputs/build_inputs.py; all design checks by engine/*.py.
- ACI specified cover for 'weather_bar_le_16' = 40 mm
- Actions M_Ed_kNm / V_Ed_kN are factored ULS values supplied by user

## Calculation
- d = h - c - phi_link - phi/2 = 432 mm; As,prov = 804 mm2
- a = 57 mm, c = 67 mm, eps_t = 0.0164, phi = 0.90, phiMn = 122.7 kNm
- Vc = 97.2 kN, Vs = 190.0 kN, phiVn = 215.4 kN
- ACI crack control: fs=2/3 fy=280 MPa, cc=60 mm, s_max=230 mm

## Checks
| Check | Demand | Capacity | Unit | Util. | Verdict | Clause |
|---|---|---|---|---|---|---|
| Flexure Mu / phiMn | 125 | 123 | kNm | 1.02 | FAIL | clause to be verified |
| Tension-controlled 0.005 / eps_t | 0.005 | 0.0164 | - | 0.30 | PASS | clause to be verified |
| As,min / As,prov | 360 | 804 | mm2 | 0.45 | PASS | clause to be verified |
| Shear Vu / phiVn | 133 | 215 | kN | 0.62 | PASS | clause to be verified |
| Bar spacing (crack control) | 38 | 230 | mm | 0.17 | PASS | clause to be verified |

**Overall verdict: FAIL**

_DRAFT — must be reviewed and sealed by a licensed professional engineer before construction._