# Load takedown by tributary area
_DRAFT — must be reviewed and sealed by a licensed professional engineer before construction._

Code family: US

## Inputs
- family: US
- floors: [{'name': 'Roof', 'gk_kPa': 5.85, 'qk_kPa': 0.96}, {'name': 'Level 1', 'gk_kPa': 7.15, 'qk_kPa': 1.92}]
- columns: [{'id': 'C_int (B2,B3)', 'trib_area_m2': 20.0, 'self_weight_kN_per_floor': 26.89}, {'id': 'C_edge_long (A2,A3,C2,C3)', 'trib_area_m2': 10.0, 'self_weight_kN_per_floor': 48.42}, {'id': 'C_edge_short (B1,B4)', 'trib_area_m2': 10.0, 'self_weight_kN_per_floor': 56.26}, {'id': 'C_corner (A1,A4,C1,C4)', 'trib_area_m2': 5.0, 'self_weight_kN_per_floor': 47.42}]
- _column_counts: {'C_int (B2,B3)': 2, 'C_edge_long (A2,A3,C2,C3)': 4, 'C_edge_short (B1,B4)': 2, 'C_corner (A1,A4,C1,C4)': 4}
- _note: gk/qk from data/load_tables.csv (typical/placeholder). self_weight_kN_per_floor = column 7.20 kN + beam stem 2.188 kN/m x tributary beam length + perimeter wall 6.750 kN/m x wall length (wall 2.5 kPa = ADDITIONAL PLACEHOLDER (not in brief, added for demo) — demo only, not site data). Roof live load Lr entered as qk (factored 1.6 by engine - conservative). Ground floor is slab-on-grade (not taken down to columns).

## Assumptions
- SITE DATA (PLACEHOLDER — demo only, not site data): island Example Island (demo); basic wind speed 60 m/s (≈134 mph), risk category II, exposure C; seismic Ss 0.30 g / S1 0.10 g, site class D; allowable bearing 150 kPa; groundwater 1.0 m below grade; marine exposure ACI C2, cover 50 mm. f'c 28 MPa, fy 420 MPa.
- ADDITIONAL PLACEHOLDERS added for the demo, not in the brief (PLACEHOLDER — demo only, not site data): soil unit weight 18 kN/m3, Ka 0.33, base friction 0.5, block wall 2.5 kPa, column k = 1.2, drift limit H/400, wind Cp/GCp coefficients, lap 40d, excavation working space 0.3 m; geometry and member sizes are demo trial sizes.
- Input assembly (tributary loads, unit conversions, governing-force selection) by projects/DEMO_villa/03_calcs/inputs/build_inputs.py; all design checks by engine/*.py.
- No live load reduction applied (conservative).
- Tributary areas supplied by user; continuity effects ignored.
- ULS = max of basic gravity combinations (G, Q only).

## Calculation
- C_int (B2,B3): footing G=313.78 kN, Q=57.6 kN, ULS=468.7 kN, SLS=371.38 kN
- C_edge_long (A2,A3,C2,C3): footing G=226.84 kN, Q=28.8 kN, ULS=318.29 kN, SLS=255.64 kN
- C_edge_short (B1,B4): footing G=242.52 kN, Q=28.8 kN, ULS=339.53 kN, SLS=271.32 kN
- C_corner (A1,A4,C1,C4): footing G=159.84 kN, Q=14.4 kN, ULS=223.78 kN, SLS=174.24 kN

## Checks
| Check | Demand | Capacity | Unit | Util. | Verdict | Clause |
|---|---|---|---|---|---|---|

**Overall verdict: CHECK**

_DRAFT — must be reviewed and sealed by a licensed professional engineer before construction._