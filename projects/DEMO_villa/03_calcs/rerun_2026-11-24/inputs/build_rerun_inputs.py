"""DEMO_villa re-run 2026-11-24 (column step 3 + seismic) after engine fixes.
DRAFT — must be reviewed and sealed by a licensed professional engineer before construction.

Input assembly only: reads ../../inputs/*.json (read-only) and ../../loads_takedown.json and writes
re-run inputs here. All checks are done by engine/concrete.py and engine/loads.py.
"""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
CALCS = HERE.parents[1]
PH = "PLACEHOLDER — demo only, not site data"

for tag in ("maxM", "maxN"):
    p = json.loads((CALCS / "inputs" / f"column_{tag}.json").read_text())
    p["durability_exposure"] = ["C2"]
    p["assumptions"] = [
        f"Re-run 2026-11-24 of inputs/column_{tag}.json after engine fixes; inputs unchanged except below.",
        f"ACI durability exposure C2 (marine) = {PH}; cover condition stays 'weather_bar_le_16' "
        "with 50 mm cover override (PLACEHOLDER)."]
    (HERE / f"column_{tag}.json").write_text(json.dumps(p, indent=2))

s = json.loads((CALCS / "inputs" / "seismic.json").read_text())
td = json.loads((CALCS / "loads_takedown.json").read_text())["outputs"]["footing_loads"]
counts = json.loads((CALCS / "inputs" / "takedown.json").read_text())["_column_counts"]
W_kN = round(sum(td[k]["G_kN"] * n for k, n in counts.items()), 2)
s.update({"SDS": None, "SD1": None, "Ss": 0.30, "S1": 0.10, "Fa": 1.2, "Fv": 1.8,
          "W_kN": W_kN, "TL_s": 8.0})
s["assumptions"] = [
    f"Ss = 0.30 g, S1 = 0.10 g, site class D = {PH} (from inputs/seismic.json note).",
    f"Fa = 1.2, Fv = 1.8 = {PH} (demo values given for the re-run; not read from an ASCE 7 table).",
    f"W_kN = {W_kN} = sum of column takedown G at Level 1 x column count (loads_takedown.json); "
    "approximate seismic weight, no live-load share or ground-floor items - ADDITIONAL PLACEHOLDER.",
    f"TL_s = 8.0 s = ADDITIONAL PLACEHOLDER ({PH}); Cs is independent of TL while T < TL.",
    "R = 3, Ie = 1.0 from inputs/seismic.json (R: clause to be verified)."]
(HERE / "seismic.json").write_text(json.dumps(s, indent=2))
print("W_kN", W_kN)

pool = json.loads((CALCS / "inputs" / "pool.json").read_text())
pool.update({"groundwater_depth_below_ground_m": 1.0, "flood_gw_depth_below_ground_m": 0.0,
             "durability_exposure": ["C2"]})
pool["assumptions"] = [
    "Re-run 2026-11-24 of inputs/pool.json with flotation fix (outer footprint, groundwater cases).",
    f"Design GWL 1.0 m below grade = {PH}; flood / high-tide case GWL at grade (0.0 m) = {PH}.",
    "Construction stage: empty, before backfill, GWL = design GWL (engine default), no soil friction.",
    "No floor toe projection (floor_toe_m = 0) - outer footprint = inner plan + 2 x wall thickness.",
    f"ACI durability exposure C2 = {PH}."]
(HERE / "pool.json").write_text(json.dumps(pool, indent=2))
