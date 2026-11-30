# Executive summary: DEMO_villa (Demo A)

**DRAFT — must be reviewed and sealed by a licensed professional engineer before construction.**
This is a demo. Every site value is a **PLACEHOLDER — demo only, not site data**. Nothing here is approved or code-compliant.

## What was designed
A 2-storey RC villa of about 12 m × 10 m with a 4 m × 8 m × 1.5 m pool, to US codes (ACI 318 / ASCE 7).
- **Grid:** 3 bays of 4 m by 2 bays of 5 m, with 12 columns.
- **Storeys:** 3.2 m each.
- **Members:** 300×300 mm columns, 250×500 mm beams, 150 mm slabs, 150 mm slab-on-grade.
- **Footings:** 1.85 × 1.85 × 0.5 m pad footings (F1) under every column.
- **Pool:** 250 mm walls and floor.

Every number below comes from the engine outputs in 03_calcs, 06_boq, 07_cost and 08_schedule.

## Verdicts
| Element | Output | Verdict | Governing |
|---|---|---|---|
| Hurricane wind (V 60 m/s, Exp. C) | loads_wind (×2) | CHECK (no checks in engine) | qz = 1.709 kPa; C&C roof corner −5.09 kPa |
| Roof uplift vs dead load | loads_uplift | PASS | 0.35 |
| Load takedown | loads_takedown | CHECK (no checks) | interior column at footing level: G 313.8 kN, Q 57.6 kN |
| Seismic ELF | loads_seismic | CHECK, not computed | SDS/SD1 required |
| Frame grid 2 (PyNite) | frame_analysis | PASS | drift 0.56 of H/400 |
| Beam B1 3-H20, H10@150 | rc_beam_B1 | PASS | flexure 0.88 (first try 4-H16 FAILED at 1.02) |
| Column C1 6-H16 | rc_column_C1_* | **CHECK** | slender (k·lu/r 36 > 22), needs a second-order analysis |
| Slab S1 H12@200 | rc_slab_S1 | PASS | h_min 0.89 |
| Pad footing F1 | footing_pad | PASS | bearing 0.87 |
| Footing wind stability | footing_stability | PASS | 0.53 |
| Pool wall + floor uplift / flotation | pool_shell | PASS | wall As,min 0.86; flotation 0.69 |

## Cost (structural shell and blockwork only)
- **Direct cost:** USD 83,878 / XCG 150,142.
- **Total with mark-ups:** **USD 116,716 / XCG 208,922**. Mark-ups are 10 % contingency, 15 % overhead and 10 % profit. These are example values, not confirmed for this one. VAT/sales tax is excluded.
- Rates are SAMPLE example rates from data/unit_rates_SAMPLE.csv (not real prices). The USD→XCG rate of 1.79 comes from data/exchange_rates.csv.
- Not priced: blinding, backfill and disposal, dewatering, pool waterproofing, tiling and equipment, roof waterproofing, finishes, MEP, and windows and doors.

## Duration
**146 working days** (CPM). The critical path runs from mobilisation through the frame, blockwork, MEP, plaster and finishes to handover. All durations are placeholders.

## Required inputs
- **Site data:**
  - Real wind speed, risk category and exposure.
  - Seismic SDS, SD1 and TL (the engine cannot convert Ss/S1).
- **Soil report:**
  - Bearing capacity and groundwater level.
  - Unit weight, Ka, base friction and bulking factor.
- **Column second-order analysis:** P-Delta, or larger or braced columns.
- **Architectural drawings:** openings, internal walls and finishes.
- **Rates:** dewatering and the other unmapped scope.
- **Mark-up confirmation.**
- **Independent check:** the checker review has not been run yet.

## Assumptions
- All site data are PLACEHOLDER — demo only, not site data.
- Extra placeholders that are not in the brief: soil unit weight 18 kN/m³, Ka 0.33, base friction μ 0.5, block wall load 2.5 kPa, column k = 1.2, drift limit H/400, and the wind Cp/GCp coefficients.

*DRAFT — must be reviewed and sealed by a licensed professional engineer before construction.*
