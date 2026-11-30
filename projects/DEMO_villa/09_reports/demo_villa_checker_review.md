DRAFT — must be reviewed and sealed by a licensed professional engineer before construction.

# Checker review — DEMO_villa (2026-11-24)
Independent checker re-ran all 12 engine calcs (identical outputs) and hand-checked each item in Python.

## Assumptions
- All site data are PLACEHOLDERS (demo). Code editions not confirmed; clauses "to be verified".

## Verdict: CHECK — not fit for use
Arithmetic, units, cost (USD 116,716 / XCG 208,922), schedule (146 d) and foundation DXF reproduce.
Design incomplete:
1. Seismic not designed (likely governs: V ≈ 1.3–2.2 × wind); SDC likely C → frame system/R to verify.
2. Pool flotation used inner area (U 235 kN); outer footprint gives 281 kN; FS 1.68 at placeholder GWL,
   0.72 (FAIL) with groundwater at grade; construction stage not checked.
3. Column slenderness unresolved (sway, k placeholder); 2-face bars with biaxial wind → 8 bars / biaxial check.
4. Only Y-direction frame analysed; X-direction, perimeter and corner columns not designed.
5. Pool crack control per ACI 318, not water-retaining approach (ACI 350, to be verified); no surcharge.
6. BOQ rebar +36 % vs BBS (~USD 9k); slab top bars missing in BBS; grade beams/slab-on-grade not designed.
7. Roof C&C corner uplift utilisation 0.97 — no margin.
8. Code editions unconfirmed (ASCE 7-16 vs 7-22 qz differ 3.4 %).
9. Calc report calls wind actions "characteristic" — strength-level per ASCE 7.
