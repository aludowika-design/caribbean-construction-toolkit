# Seismic equivalent lateral force (simplified)
_DRAFT — must be reviewed and sealed by a licensed professional engineer before construction._

Code family: US

## Inputs
- family: US
- SDS: None
- SD1: None
- R: 3.0
- Ie: 1.0
- hn_m: 6.4
- W_kN: 2659.32
- TL_s: 8.0
- Ss: 0.3
- S1: 0.1
- Fa: 1.2
- Fv: 1.8

## Assumptions
- SDS = 2/3 Fa Ss and SD1 = 2/3 Fv S1 (design = 2/3 of MCE_R site-adjusted values; clause to be verified). Fa/Fv are user inputs.
- Ct/x default RC moment frame (SI) unless given; Cu upper limit not applied.
- S1>=0.6g minimum Cs provision not checked.
- Ss = 0.30 g, S1 = 0.10 g, site class D = PLACEHOLDER — demo only, not site data (from inputs/seismic.json note).
- Fa = 1.2, Fv = 1.8 = PLACEHOLDER — demo only, not site data (demo values given for the re-run; not read from an ASCE 7 table).
- W_kN = 2659.32 = sum of column takedown G at Level 1 x column count (loads_takedown.json); approximate seismic weight, no live-load share or ground-floor items - ADDITIONAL PLACEHOLDER.
- TL_s = 8.0 s = ADDITIONAL PLACEHOLDER (PLACEHOLDER — demo only, not site data); Cs is independent of TL while T < TL.
- R = 3, Ie = 1.0 from inputs/seismic.json (R: clause to be verified).

## Calculation
- S_M = Fa Ss = 1.2 x 0.3 = 0.3600 g; SDS = 2/3 S_M = 0.2400 g
- S_M = Fv S1 = 1.8 x 0.1 = 0.1800 g; SD1 = 2/3 S_M = 0.1200 g
- Ta = 0.248 s
- Cs = 0.0800
- V = Cs W = 212.7 kN

## Checks
| Check | Demand | Capacity | Unit | Util. | Verdict | Clause |
|---|---|---|---|---|---|---|

No design checks in this result (informational output).

**Overall verdict: INFO**

_DRAFT — must be reviewed and sealed by a licensed professional engineer before construction._