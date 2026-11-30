# Wind pressures (hurricane)
_DRAFT — must be reviewed and sealed by a licensed professional engineer before construction._

Code family: US

## Inputs
- family: US
- V_m_per_s: 60.0
- z_m: 6.4
- exposure: C
- Kzt: 1.0
- Kd: 0.85
- Ke: 1.0
- GCpi: 0.18
- surfaces: [{'name': 'MWFRS roof (Cp -0.9, G=1 implied)', 'GCp': -0.9}, {'name': 'C&C roof corner', 'GCp': -2.8}, {'name': 'C&C wall zone 5', 'GCp': -1.4}]
- _note: Site values PLACEHOLDER — demo only, not site data. GCp/Cp values are placeholders (skill example values) - verify against ASCE 7 figures.

## Assumptions
- SITE DATA (PLACEHOLDER — demo only, not site data): island Example Island (demo); basic wind speed 60 m/s (≈134 mph), risk category II, exposure C; seismic Ss 0.30 g / S1 0.10 g, site class D; allowable bearing 150 kPa; groundwater 1.0 m below grade; marine exposure ACI C2, cover 50 mm. f'c 28 MPa, fy 420 MPa.
- ADDITIONAL PLACEHOLDERS added for the demo, not in the brief (PLACEHOLDER — demo only, not site data): soil unit weight 18 kN/m3, Ka 0.33, base friction 0.5, block wall 2.5 kPa, column k = 1.2, drift limit H/400, wind Cp/GCp coefficients, lap 40d, excavation working space 0.3 m; geometry and member sizes are demo trial sizes.
- Input assembly (tributary loads, unit conversions, governing-force selection) by projects/DEMO_villa/03_calcs/inputs/build_inputs.py; all design checks by engine/*.py.
- Kzt=1.0, Kd=0.85, Ke=1.0 unless given.
- GCp values supplied by user from ASCE 7 figures; G=1 implied.

## Calculation
- Kz = 0.911
- qz = 0.613 Kz Kzt Kd Ke V^2 = 1.709 kPa
- MWFRS roof (Cp -0.9, G=1 implied): p = q(GCp=-0.9 - internal) = -1.846 kPa (+ = toward surface)
- C&C roof corner: p = q(GCp=-2.8 - internal) = -5.093 kPa (+ = toward surface)
- C&C wall zone 5: p = q(GCp=-1.4 - internal) = -2.700 kPa (+ = toward surface)

## Checks
| Check | Demand | Capacity | Unit | Util. | Verdict | Clause |
|---|---|---|---|---|---|---|

**Overall verdict: CHECK**

_DRAFT — must be reviewed and sealed by a licensed professional engineer before construction._