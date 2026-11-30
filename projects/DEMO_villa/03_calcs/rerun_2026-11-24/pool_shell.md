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
- flood_gw_depth_below_ground_m: 0.0
- durability_exposure: ['C2']

## Assumptions
- ACI specified cover for 'weather_bar_le_16' = 40 mm
- ACI durability exposure C2 recorded (separate from cover condition 'weather_bar_le_16'): durability requirements (max w/cm, min f'c, cementitious type, air, chloride limits) for these classes to be verified against ACI 318 - clause to be verified
- min f'c / max w/cm for the durability classes not supplied (fc_min_durability_MPa, w_cm_max) - not checked
- Wall designed as vertical cantilever fixed at floor, 1 m strip; ULS factor 1.6 on water and soil (user may override load_factor_uls)
- Full case: water inside, backfill ignored. Empty case: active soil Ka + groundwater outside
- Surcharge, compaction pressure and seismic not included
- Flotation: outer footprint uplift; no soil friction/skin resistance; self weight (+ soil on toe in service cases only)
- Floor uplift bending: one-way simply supported over pool width (conservative)
- Wall crack limit wk default 0.2 mm (water-retaining; verify tightness class)
- US flotation: FS = 1.25 on uplift (user-adjustable; not code-mandated here)
- Re-run 2026-11-24 of inputs/pool.json with flotation fix (outer footprint, groundwater cases).
- Design GWL 1.0 m below grade = PLACEHOLDER — demo only, not site data; flood / high-tide case GWL at grade (0.0 m) = PLACEHOLDER — demo only, not site data.
- Construction stage: empty, before backfill, GWL = design GWL (engine default), no soil friction.
- No floor toe projection (floor_toe_m = 0) - outer footprint = inner plan + 2 x wall thickness.
- ACI durability exposure C2 = PLACEHOLDER — demo only, not site data.

## Calculation
- Groundwater cases (depth below grade): design 1.0 m, flood/high tide 0.0 m, construction 1.0 m; walls/floor use governing 0.0 m
- Full: M = gw H^3/6 = 5.5 kNm/m, V = 11.0 kN/m
- Empty: hw outside = 1.50 m; M = 7.0 kNm/m, V = 14.1 kN/m
- Wall: d = h - c - phi_link - phi/2 = 194 mm; As,prov = 754 mm2
- Wall: a = 13 mm, c = 16 mm, eps_t = 0.0342, phi = 0.90, phiMn = 53.4 kNm
- Wall: Vc = 174.5 kN, Vs = 0.0 kN, phiVn = 130.9 kN
- Wall: ACI crack control: fs=2/3 fy=280 MPa, cc=50 mm, s_max=255 mm
- Flotation [design GWL]: GWL 1.0 m below grade, outer footprint 8.50 x 4.50 m, head = 0.75 m, U = 281 kN; G = floor 239 + walls 234 + soil on toe 0 = 473 kN
- Flotation [flood / high tide]: GWL 0.0 m below grade, outer footprint 8.50 x 4.50 m, head = 1.75 m, U = 657 kN; G = floor 239 + walls 234 + soil on toe 0 = 473 kN
- Flotation [construction stage (before backfill)]: GWL 1.0 m below grade, outer footprint 8.50 x 4.50 m, head = 0.75 m, U = 281 kN; G = floor 239 + walls 234 + soil on toe 0 = 473 kN
- Floor net uplift = 10.9 kPa; M_Ed = 34.9 kNm/m

## Checks
| Check | Demand | Capacity | Unit | Util. | Verdict | Clause |
|---|---|---|---|---|---|---|
| Wall: Flexure Mu / phiMn | 11.3 | 53.4 | kNm | 0.21 | PASS | clause to be verified |
| Wall: Tension-controlled 0.005 / eps_t | 0.005 | 0.0342 | - | 0.15 | PASS | clause to be verified |
| Wall: As,min / As,prov | 647 | 754 | mm2 | 0.86 | PASS | clause to be verified |
| Wall: Shear Vu / phiVn | 22.5 | 131 | kN | 0.17 | PASS | clause to be verified |
| Wall: Bar spacing (crack control) | 150 | 255 | mm | 0.59 | PASS | clause to be verified |
| Flotation (pool empty) - design GWL | 352 | 473 | kN | 0.74 | PASS | clause to be verified |
| Flotation (pool empty) - flood / high tide | 821 | 473 | kN | 1.73 | FAIL | clause to be verified |
| Flotation (pool empty) - construction stage (before backfill) | 352 | 473 | kN | 0.74 | PASS | clause to be verified |
| Floor: Flexure Mu / phiMn | 34.9 | 53.4 | kNm/m | 0.65 | PASS | clause to be verified |
| Floor: Bar spacing / detailing max | 150 | 450 | mm | 0.33 | PASS | clause to be verified |
| Floor: Bar spacing (crack control) | 150 | 255 | mm | 0.59 | PASS | clause to be verified |

**Overall verdict: FAIL**

_DRAFT — must be reviewed and sealed by a licensed professional engineer before construction._