"""DEMO_villa BOQ + BBS input builder. DRAFT — must be reviewed and sealed by a licensed professional
engineer before construction.

Builds takeoff.json (engine/quantities.py takeoff) and bbs_input.json (engine/quantities.py bbs) from
the demo geometry and the engine design outputs. Only counting/geometry is done here; quantities,
masses and cut lengths are computed by the engine.
"""
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJ = HERE.parent
sys.path.insert(0, str(PROJ / "03_calcs" / "inputs"))
import build_inputs as bi  # noqa: E402

C = PROJ / "03_calcs"
pad = json.loads((C / "footing_pad.json").read_text())["outputs"]
beam = json.loads((C / "rc_beam_B1.json").read_text())["inputs"]
col = json.loads((C / "rc_column_C1_maxN.json").read_text())["inputs"]
slab = json.loads((C / "rc_slab_S1.json").read_text())["inputs"]
pool = json.loads((C / "pool_shell.json").read_text())["inputs"]

B = pad["B_m"]
Lx, Ly = bi.GRID_X_m[-1], bi.GRID_Y_m[-1]
n_cols = len(bi.GRID_X_m) * len(bi.GRID_Y_m)
beam_len = len(bi.GRID_Y_m) * Lx + len(bi.GRID_X_m) * Ly          # all grid lines, per level
stem_m = (bi.BEAM_H_mm - bi.SLAB_mm) / 1e3
t = bi.SLAB_mm / 1e3
P = bi.POOL
tw, tf = P["t_wall"] / 1e3, P["t_floor"] / 1e3
# SOG mesh 6 mm @ 150 both ways -> kg/m3 (unit mass 0.00617 d^2 kg/m, as engine STEEL_MASS_FACTOR)
mesh_kg_m2 = 2 * (1000 / 150) * 0.00617 * 6 ** 2
WS = 0.3   # working space each side of footing excavations, PLACEHOLDER

# rebar rates kg/m3: example values quoted in data/unit_rates_SAMPLE.csv notes
R_FOOT, R_FRAME, R_SLAB, R_POOL = 80, 150, 100, 120

elements = [
    {"id": "F1 pad footings", "kind": "footing", "L_m": B, "B_m": B, "H_m": bi.FOOT_H_mm / 1e3,
     "count": n_cols, "rebar_kg_per_m3": R_FOOT},
    {"id": "GB tie/grade beams 250x500 (kind 'footing' = side formwork only)", "kind": "footing",
     "L_m": beam_len, "B_m": 0.25, "H_m": 0.5, "count": 1, "rebar_kg_per_m3": R_FRAME},
    {"id": "SOG slab-on-grade 150 (kind 'footing' = edge formwork only)", "kind": "footing",
     "L_m": Lx, "B_m": Ly, "H_m": 0.15, "count": 1, "rebar_kg_per_m3": round(mesh_kg_m2 / 0.15, 2)},
    {"id": "C1 column stubs footing->grade", "kind": "column", "L_m": bi.COL_mm / 1e3,
     "B_m": bi.COL_mm / 1e3, "H_m": bi.SOIL_OVER_m, "count": n_cols, "rebar_kg_per_m3": R_FRAME},
    {"id": "C1 columns GF+FF", "kind": "column", "L_m": bi.COL_mm / 1e3, "B_m": bi.COL_mm / 1e3,
     "H_m": bi.STOREY_m[0], "count": 2 * n_cols, "rebar_kg_per_m3": R_FRAME},
    {"id": "B1 beam stems below slab, L1 + roof", "kind": "beam", "L_m": beam_len,
     "B_m": bi.BEAM_B_mm / 1e3, "H_m": stem_m, "count": 2, "rebar_kg_per_m3": R_FRAME},
    {"id": "S1 suspended slabs L1 + roof 150", "kind": "slab", "L_m": Lx, "B_m": Ly, "H_m": t,
     "count": 2, "rebar_kg_per_m3": R_SLAB},
    {"id": "PW1 pool long walls", "kind": "wall", "L_m": P["L"] + 2 * tw, "B_m": tw, "H_m": P["H"],
     "count": 2, "rebar_kg_per_m3": R_POOL},
    {"id": "PW2 pool short walls", "kind": "wall", "L_m": P["B"], "B_m": tw, "H_m": P["H"],
     "count": 2, "rebar_kg_per_m3": R_POOL},
    {"id": "PF pool floor (kind 'footing' = edge formwork only)", "kind": "footing",
     "L_m": P["L"] + 2 * tw, "B_m": P["B"] + 2 * tw, "H_m": tf, "count": 1, "rebar_kg_per_m3": R_POOL},
    {"id": "BW 200 block infill, perimeter, 2 storeys (openings NOT deducted)", "kind": "blockwork",
     "L_m": 2 * (Lx + Ly), "H_m": bi.STOREY_m[0] - bi.BEAM_H_mm / 1e3, "openings_m2": 0.0, "count": 2},
    {"id": "E1 pad excavations", "kind": "excavation", "L_m": B + 2 * WS, "B_m": B + 2 * WS,
     "D_m": bi.SOIL_OVER_m + bi.FOOT_H_mm / 1e3, "bulking": None, "count": n_cols},
    {"id": "E2 pool excavation", "kind": "excavation", "L_m": P["L"] + 2 * tw + 2 * 0.5,
     "B_m": P["B"] + 2 * tw + 2 * 0.5, "D_m": P["H"] + tf + 0.05, "bulking": None, "count": 1},
]
codes = {"concrete_m3": "SMP-R31.00", "rebar_kg": "SMP-31.02", "formwork_m2": "SMP-31.03",
         "blockwork_m2": "SMP-32.03", "excavation_m3": "SMP-30.01"}
(HERE / "takeoff_input.json").write_text(json.dumps({"elements": elements, "codes": codes}, indent=2))

# ---------------------------------------------------------------- BBS (typical members)
def n_at(length_m, s_mm):
    return int(math.floor(length_m * 1000 / s_mm)) + 1

db, nb = beam["bar_dia_mm"], beam["n_bars"]
span_Y, span_X = bi.GRID_Y_m[1], bi.GRID_X_m[1]
n_beams_Y = len(bi.GRID_X_m) * (len(bi.GRID_Y_m) - 1) * 2
n_beams_X = len(bi.GRID_Y_m) * (len(bi.GRID_X_m) - 1) * 2
link_in_w = bi.BEAM_B_mm - 2 * bi.COVER_mm
link_in_h = bi.BEAM_H_mm - 2 * bi.COVER_mm
lap = 40 * col["bar_dia_mm"]   # PLACEHOLDER lap 40d, verify ACI development/lap length
s_foot = 200
bars = [
    {"mark": "B01", "member": "B1 5 m beams (Y)", "d_mm": db, "shape_code": "00",
     "A_mm": span_Y * 1000 + bi.COL_mm, "n_members": n_beams_Y, "n_bars": nb},
    {"mark": "B02", "member": "B1 5 m beams (Y) top", "d_mm": db, "shape_code": "11",
     "A_mm": span_Y * 1000 + bi.COL_mm, "B_mm": 300, "n_members": n_beams_Y, "n_bars": nb},
    {"mark": "B03", "member": "B1 5 m beams links (shape 21 approx. of closed link)", "d_mm": 10,
     "shape_code": "21", "A_mm": link_in_h, "B_mm": link_in_w, "C_mm": link_in_h,
     "n_members": n_beams_Y, "n_bars": n_at(span_Y, beam["s_mm"])},
    {"mark": "B04", "member": "B2 4 m beams (X), as B1 (not designed)", "d_mm": db, "shape_code": "00",
     "A_mm": span_X * 1000 + bi.COL_mm, "n_members": n_beams_X, "n_bars": 2 * nb},
    {"mark": "B05", "member": "B2 4 m beams links (shape 21 approx.)", "d_mm": 10, "shape_code": "21",
     "A_mm": link_in_h, "B_mm": link_in_w, "C_mm": link_in_h, "n_members": n_beams_X,
     "n_bars": n_at(span_X, beam["s_mm"])},
    {"mark": "C01", "member": "C1 column verticals (incl. lap 40d PLACEHOLDER)", "d_mm": col["bar_dia_mm"],
     "shape_code": "00", "A_mm": bi.STOREY_m[0] * 1000 + lap, "n_members": 2 * n_cols,
     "n_bars": 2 * col["n_bars_per_face"]},
    {"mark": "C02", "member": "C1 column ties H10 @150 (shape 21 approx.)", "d_mm": 10, "shape_code": "21",
     "A_mm": bi.COL_mm - 2 * bi.COVER_mm, "B_mm": bi.COL_mm - 2 * bi.COVER_mm,
     "C_mm": bi.COL_mm - 2 * bi.COVER_mm, "n_members": 2 * n_cols, "n_bars": n_at(bi.STOREY_m[0], 150)},
    {"mark": "F01", "member": f"F1 pad bottom mesh H16 @ {s_foot} each way", "d_mm": 16, "shape_code": "00",
     "A_mm": B * 1000 - 2 * bi.COVER_EARTH_mm, "n_members": n_cols, "n_bars": 2 * n_at(B - 0.15, s_foot)},
    {"mark": "S01", "member": "S1 slab bottom X (4 m) H12 @200", "d_mm": slab["bar_dia_mm"], "shape_code": "00",
     "A_mm": span_X * 1000 + 400, "n_members": 12, "n_bars": n_at(span_Y, slab["bar_spacing_mm"])},
    {"mark": "S02", "member": "S1 slab bottom Y (5 m) H12 @200", "d_mm": slab["bar_dia_mm"], "shape_code": "00",
     "A_mm": span_Y * 1000 + 400, "n_members": 12, "n_bars": n_at(span_X, slab["bar_spacing_mm"])},
    {"mark": "P01", "member": "Pool wall verticals both faces, L-bar into floor", "d_mm": pool["bar_dia_mm"],
     "shape_code": "11", "A_mm": P["H"] * 1000 + 250, "B_mm": 400, "n_members": 1,
     "n_bars": 2 * n_at(2 * (P["L"] + P["B"]), pool["bar_spacing_mm"])},
    {"mark": "P02", "member": "Pool wall horizontals both faces (long)", "d_mm": pool["bar_dia_mm"],
     "shape_code": "00", "A_mm": (P["L"] + 2 * tw) * 1000, "n_members": 2,
     "n_bars": 2 * n_at(P["H"], pool["bar_spacing_mm"])},
    {"mark": "P03", "member": "Pool wall horizontals both faces (short)", "d_mm": pool["bar_dia_mm"],
     "shape_code": "00", "A_mm": (P["B"] + 2 * tw) * 1000, "n_members": 2,
     "n_bars": 2 * n_at(P["H"], pool["bar_spacing_mm"])},
    {"mark": "P04", "member": "Pool floor, 2 layers, long bars", "d_mm": pool["bar_dia_mm"], "shape_code": "00",
     "A_mm": (P["L"] + 2 * tw) * 1000 - 150, "n_members": 1, "n_bars": 2 * n_at(P["B"] + 2 * tw, pool["bar_spacing_mm"])},
    {"mark": "P05", "member": "Pool floor, 2 layers, short bars", "d_mm": pool["bar_dia_mm"], "shape_code": "00",
     "A_mm": (P["B"] + 2 * tw) * 1000 - 150, "n_members": 1, "n_bars": 2 * n_at(P["L"] + 2 * tw, pool["bar_spacing_mm"])},
]
As_prov_foot = math.pi * 16 ** 2 / 4 * 1000 / s_foot
assert As_prov_foot >= pad["As_req_mm2_per_m"], "footing bars below As,req"
(HERE / "bbs_input.json").write_text(json.dumps({"bars": bars}, indent=2))
print("wrote takeoff_input.json, bbs_input.json; mesh kg/m2 =", round(mesh_kg_m2, 3),
      "; footing As,prov =", round(As_prov_foot), ">= As,req", pad["As_req_mm2_per_m"])
