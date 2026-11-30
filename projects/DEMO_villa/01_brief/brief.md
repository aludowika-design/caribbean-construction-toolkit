# Project brief — DEMO_villa (Demo A)

**DRAFT — must be reviewed and sealed by a licensed professional engineer before construction.**

> DEMO PROJECT. Every site value in this brief is a **PLACEHOLDER — demo only, not site data**.
> No geotechnical report, wind study or seismic hazard study exists for this demo.

## 1. Scope
- 2-storey reinforced-concrete villa, footprint approximately 10 m x 12 m.
- Structure: RC moment frame (columns + beams) with concrete-block infill walls; RC first-floor slab; RC roof slab.
- Ground floor: slab-on-grade; isolated pad footings under the columns.
- Swimming pool: 4 m x 8 m, 1.5 m deep, in-situ RC shell.

## 2. Codes
- Code family: **US** — ACI 318 (concrete), ASCE 7 (loads). Editions to be confirmed. Never mixed with Eurocodes.
- All clause references in outputs are "clause to be verified".

## 3. Site data (all PLACEHOLDER — demo only, not site data)
| Item | Value | Status |
|---|---|---|
| Island | Example Island (demo) | PLACEHOLDER — demo only, not site data |
| Basic wind speed | 60 m/s (≈ 134 mph) | PLACEHOLDER — demo only, not site data |
| Risk category | II | PLACEHOLDER — demo only, not site data |
| Wind exposure | C | PLACEHOLDER — demo only, not site data |
| Seismic | Ss = 0.30 g, S1 = 0.10 g, site class D | PLACEHOLDER — demo only, not site data |
| Allowable bearing | 150 kPa | PLACEHOLDER — demo only, not site data |
| Groundwater | 1.0 m below grade | PLACEHOLDER — demo only, not site data |
| Durability exposure | marine, ACI C2, cover 50 mm | PLACEHOLDER — demo only, not site data |

## 4. Materials
- Concrete f'c = 28 MPa; reinforcement fy = 420 MPa.

## 5. Deliverables (Demo A)
1. Load takedown incl. hurricane wind (03_calcs)
2. Frame analysis of a typical 2-storey frame line, PyNite (03_calcs)
3. Typical beam, column, slab, footing, pool wall + pool floor uplift (03_calcs)
4. Foundation plan DXF (04_drawings)
5. BOQ + bar bending schedule Excel (06_boq)
6. Cost estimate USD and XCG (07_cost)
7. CPM schedule + Gantt PNG (08_schedule)
8. Calculation report PDF (09_reports)
9. Executive summary (09_reports/executive_summary.md)

## Assumptions
- All site data above are PLACEHOLDER — demo only, not site data.
- Geometry (grids, storey heights, member sizes) is chosen by the demo designer as trial sizes; see 03_calcs/inputs.
- Additional placeholders needed by the engines are listed in 03_calcs/inputs/README.md.

## Required inputs (before any real use)
- Site-specific wind speed, risk category and exposure from the authority / ASCE 7 hazard data.
- Seismic SDS/SD1 (site coefficients) from a site-specific hazard and site-class study.
- Geotechnical report: allowable bearing, groundwater, soil unit weight, Ka, base friction, bulking.
- Architectural drawings (layout, openings, finishes).
