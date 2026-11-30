# RC slab design
_DRAFT — must be reviewed and sealed by a licensed professional engineer before construction._

Code family: US

## Inputs
- id: rc_slab_S1
- family: US
- h_mm: 150.0
- fc_MPa: 28.0
- fy_MPa: 420.0
- w_uls_kN_per_m2: 11.652
- lx_m: 4.0
- ly_m: 5.0
- bar_dia_mm: 12
- bar_spacing_mm: 200
- exposure: weather_bar_le_16
- cover_mm: 50.0
- _source: Level 1 panel 4 x 5 m; w_uls = max ULS of engine.loads.combinations(US, G=7.15, Q=1.92). Cover 50.0 mm = PLACEHOLDER — demo only, not site data (soffit exposed to salt air).

## Assumptions
- SITE DATA (PLACEHOLDER — demo only, not site data): island Example Island (demo); basic wind speed 60 m/s (≈134 mph), risk category II, exposure C; seismic Ss 0.30 g / S1 0.10 g, site class D; allowable bearing 150 kPa; groundwater 1.0 m below grade; marine exposure ACI C2, cover 50 mm. f'c 28 MPa, fy 420 MPa.
- ADDITIONAL PLACEHOLDERS added for the demo, not in the brief (PLACEHOLDER — demo only, not site data): soil unit weight 18 kN/m3, Ka 0.33, base friction 0.5, block wall 2.5 kPa, column k = 1.2, drift limit H/400, wind Cp/GCp coefficients, lap 40d, excavation working space 0.3 m; geometry and member sizes are demo trial sizes.
- Input assembly (tributary loads, unit conversions, governing-force selection) by projects/DEMO_villa/03_calcs/inputs/build_inputs.py; all design checks by engine/*.py.
- ACI specified cover for 'weather_bar_le_16' = 40 mm
- Two-way: simply supported Grashof-Rankine coefficients; restrained/continuous edges not modelled (conservative for midspan)
- w_uls_kN_per_m2 is factored total load supplied by user
- ACI minimum thickness; two-way uses ln/30 (no drop panels, exterior)

## Calculation
- ly/lx = 1.25; alpha_sx = 0.0887, alpha_sy = 0.0568; M_x = 16.5 kNm/m, M_y = 10.6 kNm/m
- d = 94 mm, As = 565 mm2/m, phiMn = 19.0 kNm/m; h_min = l/30 x (0.4+fy/700) = 133 mm
- ACI crack control: fs=2/3 fy=280 MPa, cc=50 mm, s_max=255 mm

## Checks
| Check | Demand | Capacity | Unit | Util. | Verdict | Clause |
|---|---|---|---|---|---|---|
| Flexure Mu / phiMn | 16.5 | 19 | kNm/m | 0.87 | PASS | clause to be verified |
| Deflection h_min / h | 133 | 150 | mm | 0.89 | PASS | clause to be verified |
| Bar spacing / detailing max | 200 | 450 | mm | 0.44 | PASS | clause to be verified |
| Bar spacing (crack control) | 200 | 255 | mm | 0.78 | PASS | clause to be verified |

**Overall verdict: PASS**

_DRAFT — must be reviewed and sealed by a licensed professional engineer before construction._