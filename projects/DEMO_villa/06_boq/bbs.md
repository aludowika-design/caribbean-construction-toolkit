# Bar bending schedule
_DRAFT — must be reviewed and sealed by a licensed professional engineer before construction._

Code family: N/A

## Inputs
- bars: [{'mark': 'B01', 'member': 'B1 5 m beams (Y)', 'd_mm': 20.0, 'shape_code': '00', 'A_mm': 5300.0, 'n_members': 16, 'n_bars': 3}, {'mark': 'B02', 'member': 'B1 5 m beams (Y) top', 'd_mm': 20.0, 'shape_code': '11', 'A_mm': 5300.0, 'B_mm': 300, 'n_members': 16, 'n_bars': 3}, {'mark': 'B03', 'member': 'B1 5 m beams links (shape 21 approx. of closed link)', 'd_mm': 10, 'shape_code': '21', 'A_mm': 400.0, 'B_mm': 150.0, 'C_mm': 400.0, 'n_members': 16, 'n_bars': 34}, {'mark': 'B04', 'member': 'B2 4 m beams (X), as B1 (not designed)', 'd_mm': 20.0, 'shape_code': '00', 'A_mm': 4300.0, 'n_members': 18, 'n_bars': 6}, {'mark': 'B05', 'member': 'B2 4 m beams links (shape 21 approx.)', 'd_mm': 10, 'shape_code': '21', 'A_mm': 400.0, 'B_mm': 150.0, 'C_mm': 400.0, 'n_members': 18, 'n_bars': 27}, {'mark': 'C01', 'member': 'C1 column verticals (incl. lap 40d PLACEHOLDER)', 'd_mm': 16, 'shape_code': '00', 'A_mm': 3840.0, 'n_members': 24, 'n_bars': 6}, {'mark': 'C02', 'member': 'C1 column ties H10 @150 (shape 21 approx.)', 'd_mm': 10, 'shape_code': '21', 'A_mm': 200.0, 'B_mm': 200.0, 'C_mm': 200.0, 'n_members': 24, 'n_bars': 22}, {'mark': 'F01', 'member': 'F1 pad bottom mesh H16 @ 200 each way', 'd_mm': 16, 'shape_code': '00', 'A_mm': 1700.0, 'n_members': 12, 'n_bars': 18}, {'mark': 'S01', 'member': 'S1 slab bottom X (4 m) H12 @200', 'd_mm': 12, 'shape_code': '00', 'A_mm': 4400.0, 'n_members': 12, 'n_bars': 26}, {'mark': 'S02', 'member': 'S1 slab bottom Y (5 m) H12 @200', 'd_mm': 12, 'shape_code': '00', 'A_mm': 5400.0, 'n_members': 12, 'n_bars': 21}, {'mark': 'P01', 'member': 'Pool wall verticals both faces, L-bar into floor', 'd_mm': 12, 'shape_code': '11', 'A_mm': 1750.0, 'B_mm': 400, 'n_members': 1, 'n_bars': 322}, {'mark': 'P02', 'member': 'Pool wall horizontals both faces (long)', 'd_mm': 12, 'shape_code': '00', 'A_mm': 8500.0, 'n_members': 2, 'n_bars': 22}, {'mark': 'P03', 'member': 'Pool wall horizontals both faces (short)', 'd_mm': 12, 'shape_code': '00', 'A_mm': 4500.0, 'n_members': 2, 'n_bars': 22}, {'mark': 'P04', 'member': 'Pool floor, 2 layers, long bars', 'd_mm': 12, 'shape_code': '00', 'A_mm': 8350.0, 'n_members': 1, 'n_bars': 62}, {'mark': 'P05', 'member': 'Pool floor, 2 layers, short bars', 'd_mm': 12, 'shape_code': '00', 'A_mm': 4350.0, 'n_members': 1, 'n_bars': 114}]

## Assumptions
- SITE DATA (PLACEHOLDER — demo only, not site data): island Example Island (demo); basic wind speed 60 m/s (≈134 mph), risk category II, exposure C; seismic Ss 0.30 g / S1 0.10 g, site class D; allowable bearing 150 kPa; groundwater 1.0 m below grade; marine exposure ACI C2, cover 50 mm. f'c 28 MPa, fy 420 MPa.
- ADDITIONAL PLACEHOLDERS added for the demo, not in the brief (PLACEHOLDER — demo only, not site data): soil unit weight 18 kN/m3, Ka 0.33, base friction 0.5, block wall 2.5 kPa, column k = 1.2, drift limit H/400, wind Cp/GCp coefficients, lap 40d, excavation working space 0.3 m; geometry and member sizes are demo trial sizes.
- Input assembly (tributary loads, unit conversions, governing-force selection) by projects/DEMO_villa/03_calcs/inputs/build_inputs.py; all design checks by engine/*.py.
- Links/ties approximated as shape 21 (engine supports 00/11/21 only, no closed link 51); support top bars of slabs omitted; X-direction 4 m beams assumed as B1 (not designed).
- Shape codes 00/11/21 only; formulas per BS 8666 simple shapes — verify.
- Bend radius default 2d (d<=16) / 3.5d (d>16) if r_mm not given.
- Mass = 0.00617 d^2 kg/m x total length; no wastage allowance.

## Calculation
- B01: L=5300 mm x 48 -> 627.86 kg
- B02: L=5545 mm x 48 -> 656.88 kg
- B03: L=910 mm x 544 -> 305.44 kg
- B04: L=4300 mm x 108 -> 1146.14 kg
- B05: L=910 mm x 486 -> 272.87 kg
- C01: L=3840 mm x 144 -> 873.41 kg
- C02: L=560 mm x 528 -> 182.43 kg
- F01: L=1700 mm x 216 -> 580.00 kg
- S01: L=4400 mm x 312 -> 1219.71 kg
- S02: L=5400 mm x 252 -> 1209.04 kg
- P01: L=2126 mm x 322 -> 608.23 kg
- P02: L=8500 mm x 44 -> 332.29 kg
- P03: L=4500 mm x 44 -> 175.92 kg
- P04: L=8350 mm x 62 -> 459.97 kg
- P05: L=4350 mm x 114 -> 440.60 kg

## Checks
| Check | Demand | Capacity | Unit | Util. | Verdict | Clause |
|---|---|---|---|---|---|---|

**Overall verdict: CHECK**

_DRAFT — must be reviewed and sealed by a licensed professional engineer before construction._