# Quantity take-off
_DRAFT — must be reviewed and sealed by a licensed professional engineer before construction._

Code family: N/A

## Inputs
- elements: [{'id': 'F1 pad footings', 'kind': 'footing', 'L_m': 1.85, 'B_m': 1.85, 'H_m': 0.5, 'count': 12, 'rebar_kg_per_m3': 80}, {'id': "GB tie/grade beams 250x500 (kind 'footing' = side formwork only)", 'kind': 'footing', 'L_m': 76.0, 'B_m': 0.25, 'H_m': 0.5, 'count': 1, 'rebar_kg_per_m3': 150}, {'id': "SOG slab-on-grade 150 (kind 'footing' = edge formwork only)", 'kind': 'footing', 'L_m': 12.0, 'B_m': 10.0, 'H_m': 0.15, 'count': 1, 'rebar_kg_per_m3': 19.74}, {'id': 'C1 column stubs footing->grade', 'kind': 'column', 'L_m': 0.3, 'B_m': 0.3, 'H_m': 0.5, 'count': 12, 'rebar_kg_per_m3': 150}, {'id': 'C1 columns GF+FF', 'kind': 'column', 'L_m': 0.3, 'B_m': 0.3, 'H_m': 3.2, 'count': 24, 'rebar_kg_per_m3': 150}, {'id': 'B1 beam stems below slab, L1 + roof', 'kind': 'beam', 'L_m': 76.0, 'B_m': 0.25, 'H_m': 0.35, 'count': 2, 'rebar_kg_per_m3': 150}, {'id': 'S1 suspended slabs L1 + roof 150', 'kind': 'slab', 'L_m': 12.0, 'B_m': 10.0, 'H_m': 0.15, 'count': 2, 'rebar_kg_per_m3': 100}, {'id': 'PW1 pool long walls', 'kind': 'wall', 'L_m': 8.5, 'B_m': 0.25, 'H_m': 1.5, 'count': 2, 'rebar_kg_per_m3': 120}, {'id': 'PW2 pool short walls', 'kind': 'wall', 'L_m': 4.0, 'B_m': 0.25, 'H_m': 1.5, 'count': 2, 'rebar_kg_per_m3': 120}, {'id': "PF pool floor (kind 'footing' = edge formwork only)", 'kind': 'footing', 'L_m': 8.5, 'B_m': 4.5, 'H_m': 0.25, 'count': 1, 'rebar_kg_per_m3': 120}, {'id': 'BW 200 block infill, perimeter, 2 storeys (openings NOT deducted)', 'kind': 'blockwork', 'L_m': 44.0, 'H_m': 2.7, 'openings_m2': 0.0, 'count': 2}, {'id': 'E1 pad excavations', 'kind': 'excavation', 'L_m': 2.45, 'B_m': 2.45, 'D_m': 1.0, 'bulking': None, 'count': 12}, {'id': 'E2 pool excavation', 'kind': 'excavation', 'L_m': 9.5, 'B_m': 5.5, 'D_m': 1.8, 'bulking': None, 'count': 1}]

## Assumptions
- SITE DATA (PLACEHOLDER — demo only, not site data): island Example Island (demo); basic wind speed 60 m/s (≈134 mph), risk category II, exposure C; seismic Ss 0.30 g / S1 0.10 g, site class D; allowable bearing 150 kPa; groundwater 1.0 m below grade; marine exposure ACI C2, cover 50 mm. f'c 28 MPa, fy 420 MPa.
- ADDITIONAL PLACEHOLDERS added for the demo, not in the brief (PLACEHOLDER — demo only, not site data): soil unit weight 18 kN/m3, Ka 0.33, base friction 0.5, block wall 2.5 kPa, column k = 1.2, drift limit H/400, wind Cp/GCp coefficients, lap 40d, excavation working space 0.3 m; geometry and member sizes are demo trial sizes.
- Input assembly (tributary loads, unit conversions, governing-force selection) by projects/DEMO_villa/03_calcs/inputs/build_inputs.py; all design checks by engine/*.py.
- Rebar rates (kg/m3) are example values from the data/unit_rates_SAMPLE.csv notes (SMP-31.10: 80, SMP-31.22: 150, SMP-31.21: ~100, SMP-60.01: 120); SOG = 6 mm mesh @150. BBS not fed back.
- Ground-cast elements (grade beams, SOG, pool floor) entered as kind 'footing' so only side/edge formwork is counted (engine has no ground-slab kind).
- Block openings not deducted and internal walls excluded (no architectural drawings).
- Gross prismatic dimensions; no deduction for openings <0.1 m3 in concrete.
- Formwork = contact area of simple shapes (sides/soffit as per element kind).
- Rebar from user kg/m3 rate; replace with bar bending schedule when available.

## Required inputs
- E1 pad excavations: bulking factor (soil-specific)
- E2 pool excavation: bulking factor (soil-specific)

## Calculation
- F1 pad footings: concrete 20.535 m3, formwork 44.40 m2
- F1 pad footings: rebar = 20.535 x 80 = 1642.8 kg
- GB tie/grade beams 250x500 (kind 'footing' = side formwork only): concrete 9.500 m3, formwork 76.25 m2
- GB tie/grade beams 250x500 (kind 'footing' = side formwork only): rebar = 9.500 x 150 = 1425.0 kg
- SOG slab-on-grade 150 (kind 'footing' = edge formwork only): concrete 18.000 m3, formwork 6.60 m2
- SOG slab-on-grade 150 (kind 'footing' = edge formwork only): rebar = 18.000 x 19.74 = 355.3 kg
- C1 column stubs footing->grade: concrete 0.540 m3, formwork 7.20 m2
- C1 column stubs footing->grade: rebar = 0.540 x 150 = 81.0 kg
- C1 columns GF+FF: concrete 6.912 m3, formwork 92.16 m2
- C1 columns GF+FF: rebar = 6.912 x 150 = 1036.8 kg
- B1 beam stems below slab, L1 + roof: concrete 13.300 m3, formwork 144.40 m2
- B1 beam stems below slab, L1 + roof: rebar = 13.300 x 150 = 1995.0 kg
- S1 suspended slabs L1 + roof 150: concrete 36.000 m3, formwork 240.00 m2
- S1 suspended slabs L1 + roof 150: rebar = 36.000 x 100 = 3600.0 kg
- PW1 pool long walls: concrete 6.375 m3, formwork 51.00 m2
- PW1 pool long walls: rebar = 6.375 x 120 = 765.0 kg
- PW2 pool short walls: concrete 3.000 m3, formwork 24.00 m2
- PW2 pool short walls: rebar = 3.000 x 120 = 360.0 kg
- PF pool floor (kind 'footing' = edge formwork only): concrete 9.562 m3, formwork 6.50 m2
- PF pool floor (kind 'footing' = edge formwork only): rebar = 9.562 x 120 = 1147.5 kg
- BW 200 block infill, perimeter, 2 storeys (openings NOT deducted): blockwork = (44.0x2.7 - openings) x2 = 237.60 m2
- E1 pad excavations: excavation = 2.45x2.45x1.0x12 = 72.03 m3
- E2 pool excavation: excavation = 9.5x5.5x1.8x1 = 94.05 m3

## Checks
| Check | Demand | Capacity | Unit | Util. | Verdict | Clause |
|---|---|---|---|---|---|---|

**Overall verdict: CHECK**

_DRAFT — must be reviewed and sealed by a licensed professional engineer before construction._