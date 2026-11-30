# Cost estimate
_DRAFT — must be reviewed and sealed by a licensed professional engineer before construction._

Code family: N/A

## Inputs
- n_items: 5
- contingency_pct: 10
- overhead_pct: 15
- profit_pct: 10
- boq_xlsx: projects/DEMO_villa/06_boq/boq_takeoff.xlsx

## Assumptions
- SITE DATA (PLACEHOLDER — demo only, not site data): island Example Island (demo); basic wind speed 60 m/s (≈134 mph), risk category II, exposure C; seismic Ss 0.30 g / S1 0.10 g, site class D; allowable bearing 150 kPa; groundwater 1.0 m below grade; marine exposure ACI C2, cover 50 mm. f'c 28 MPa, fy 420 MPa.
- ADDITIONAL PLACEHOLDERS added for the demo, not in the brief (PLACEHOLDER — demo only, not site data): soil unit weight 18 kN/m3, Ka 0.33, base friction 0.5, block wall 2.5 kPa, column k = 1.2, drift limit H/400, wind Cp/GCp coefficients, lap 40d, excavation working space 0.3 m; geometry and member sizes are demo trial sizes.
- Input assembly (tributary loads, unit conversions, governing-force selection) by projects/DEMO_villa/03_calcs/inputs/build_inputs.py; all design checks by engine/*.py.
- Mark-ups contingency 10 %, overhead 15 %, profit 10 % are EXAMPLE base values, not confirmed for this project. VAT/sales tax excluded.
- BOQ codes mapped to closest SAMPLE rates: concrete SMP-R31.00 (C28/35 delivered, pumped, placed), rebar SMP-31.02, formwork SMP-31.03, blockwork SMP-32.03 (8 in hollow), excavation SMP-30.01 (rate is an example value).
- Rates from data/unit_rates_SAMPLE.csv only; PLACEHOLDER items excluded from totals.
- Mark-ups compound: contingency on direct cost, overhead on (direct+contingency), profit on (direct+contingency+overhead).
- USD->XCG at 1.79 from data/exchange_rates.csv.
- SAMPLE rates — example values, not real prices

## Required inputs
- UNMAPPED (no BOQ line from takeoff engine) - blinding C12/15 50 mm (closest code SMP-31.11, m2)
- UNMAPPED - backfill and compaction (SMP-30.03) and disposal of surplus soil (SMP-30.04)
- UNMAPPED - dewatering for footings/pool (GW 1.0 m placeholder): no rate in the unit rates file
- UNMAPPED - rock excavation surcharge if rock found (SMP-30.02); excavation bulking factor (soil report)
- UNMAPPED - pool waterproofing (SMP-60.02), pool mosaic (SMP-60.03), pool equipment (SMP-60.04 is for a 192 m3 pool, not scalable)
- UNMAPPED - roof waterproofing/falls (SMP-33.03), concrete pump/transport surcharges (SMP-10.14/10.15/10.16)
- UNMAPPED - plaster, finishes, windows/doors, MEP, kitchen, external works (architectural scope not defined)
- contingency/overhead/profit % confirmation by the user (example values used)

## Calculation
- Direct cost = 83,877.94 USD
- Contingency = 8,387.79 USD
- Overhead = 13,839.86 USD
- Profit = 10,610.56 USD
- Total = 116,716.15 USD

## Checks
| Check | Demand | Capacity | Unit | Util. | Verdict | Clause |
|---|---|---|---|---|---|---|

No design checks in this result (informational output).

**Overall verdict: INFO**

_DRAFT — must be reviewed and sealed by a licensed professional engineer before construction._