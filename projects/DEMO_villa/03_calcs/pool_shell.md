# Pool shell design
_DRAFT — must be reviewed and sealed by a licensed professional engineer before construction._

Code family: US

## Inputs
- id: pool_shell
- family: US
- H_wall_m: 1.5
- t_wall_mm: 250.0
- t_floor_mm: 250.0
- pool_length_m: 8.0
- pool_width_m: 4.0
- fc_MPa: 28.0
- fy_MPa: 420.0
- bar_dia_mm: 12
- bar_spacing_mm: 150
- exposure: weather_bar_le_16
- cover_mm: 50.0
- soil_unit_weight_kN_per_m3: 18.0
- soil_Ka: 0.33
- groundwater_depth_below_ground_m: 1.0
- flotation_FS: 1.25
- _source: Groundwater 1.0 m and cover 50.0 mm = PLACEHOLDER — demo only, not site data; soil unit weight 18.0 and Ka 0.33 = ADDITIONAL PLACEHOLDER (not in brief, added for demo) — demo only, not site data.

## Assumptions
- SITE DATA (PLACEHOLDER — demo only, not site data): island Example Island (demo); basic wind speed 60 m/s (≈134 mph), risk category II, exposure C; seismic Ss 0.30 g / S1 0.10 g, site class D; allowable bearing 150 kPa; groundwater 1.0 m below grade; marine exposure ACI C2, cover 50 mm. f'c 28 MPa, fy 420 MPa.
- ADDITIONAL PLACEHOLDERS added for the demo, not in the brief (PLACEHOLDER — demo only, not site data): soil unit weight 18 kN/m3, Ka 0.33, base friction 0.5, block wall 2.5 kPa, column k = 1.2, drift limit H/400, wind Cp/GCp coefficients, lap 40d, excavation working space 0.3 m; geometry and member sizes are demo trial sizes.
- Input assembly (tributary loads, unit conversions, governing-force selection) by projects/DEMO_villa/03_calcs/inputs/build_inputs.py; all design checks by engine/*.py.
- ACI specified cover for 'weather_bar_le_16' = 40 mm
- Wall designed as vertical cantilever fixed at floor, 1 m strip; ULS factor 1.6 on water and soil (user may override load_factor_uls)
- Full case: water inside, backfill ignored. Empty case: active soil Ka + groundwater outside
- Surcharge, compaction pressure and seismic not included
- Flotation: no soil friction/skin resistance; walls + floor self weight only
- Floor uplift bending: one-way simply supported over pool width (conservative)
- Wall crack limit wk default 0.2 mm (water-retaining; verify tightness class)
- US flotation: FS = 1.25 on uplift (user-adjustable; not code-mandated here)

## Calculation
- Full: M = gw H^3/6 = 5.5 kNm/m, V = 11.0 kN/m
- Empty: hw outside = 0.50 m; M = 3.5 kNm/m, V = 7.5 kN/m
- Wall: d = h - c - phi_link - phi/2 = 194 mm; As,prov = 754 mm2
- Wall: a = 13 mm, c = 16 mm, eps_t = 0.0342, phi = 0.90, phiMn = 53.4 kNm
- Wall: Vc = 174.5 kN, Vs = 0.0 kN, phiVn = 130.9 kN
- Wall: ACI crack control: fs=2/3 fy=280 MPa, cc=50 mm, s_max=255 mm
- Uplift head = 0.75 m, U = 235 kN; G = floor 200 + walls 225 = 425 kN
- Floor net uplift = 1.1 kPa; M_Ed = 3.5 kNm/m

## Checks
| Check | Demand | Capacity | Unit | Util. | Verdict | Clause |
|---|---|---|---|---|---|---|
| Wall: Flexure Mu / phiMn | 8.83 | 53.4 | kNm | 0.17 | PASS | clause to be verified |
| Wall: Tension-controlled 0.005 / eps_t | 0.005 | 0.0342 | - | 0.15 | PASS | clause to be verified |
| Wall: As,min / As,prov | 647 | 754 | mm2 | 0.86 | PASS | clause to be verified |
| Wall: Shear Vu / phiVn | 17.7 | 131 | kN | 0.13 | PASS | clause to be verified |
| Wall: Bar spacing (crack control) | 150 | 255 | mm | 0.59 | PASS | clause to be verified |
| Flotation (pool empty) | 294 | 425 | kN | 0.69 | PASS | clause to be verified |
| Floor: Flexure Mu / phiMn | 3.54 | 53.4 | kNm/m | 0.07 | PASS | clause to be verified |
| Floor: Bar spacing / detailing max | 150 | 450 | mm | 0.33 | PASS | clause to be verified |
| Floor: Bar spacing (crack control) | 150 | 255 | mm | 0.59 | PASS | clause to be verified |

**Overall verdict: PASS**

_DRAFT — must be reviewed and sealed by a licensed professional engineer before construction._