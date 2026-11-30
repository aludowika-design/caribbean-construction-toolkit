"""DEMO_villa input builder. DRAFT — must be reviewed and sealed by a licensed professional engineer
before construction.

Assembles engine input JSONs from the brief values (project.yaml), data/load_tables.csv and the
outputs of earlier engine runs. Only input assembly is done here (unit conversions, tributary
areas/widths, picking governing engine results); every design check is done by engine/*.py.

Usage: python build_inputs.py <stage>   stage = loads | frame | design | stability | qty | sched
"""
from __future__ import annotations

import csv
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJ = HERE.parents[1]
ROOT = PROJ.parents[1]
CALCS = PROJ / "03_calcs"
PH = "PLACEHOLDER — demo only, not site data"
APH = "ADDITIONAL PLACEHOLDER (not in brief, added for demo) — demo only, not site data"

# ------------------------------------------------------------------ brief (PLACEHOLDER site data)
FAMILY = "US"
V_m_per_s = 60.0           # PLACEHOLDER
EXPOSURE_WIND = "C"        # PLACEHOLDER
Q_ALLOW_kPa = 150.0        # PLACEHOLDER
GW_DEPTH_m = 1.0           # PLACEHOLDER
COVER_mm = 50.0            # PLACEHOLDER (marine, ACI C2)
COVER_EARTH_mm = 75.0      # ACI cast-against-earth (engine table US_COVER_MM)
FC_MPa, FY_MPa = 28.0, 420.0
# additional placeholders the engines need (not in the brief)
GAMMA_SOIL = 18.0          # APH, value from .claude/skills/pool-shell-design/example_input.json
KA_SOIL = 0.33             # APH, same source
MU_BASE = 0.5              # APH, base friction coefficient
WALL_kPa = 2.5             # APH, 200 mm hollow block wall incl. plaster, per m2 wall face
GAMMA_C = 25.0             # kN/m3, data/load_tables.csv ("RC slab per 100 mm thickness (25 kN/m3)")

# ------------------------------------------------------------------ trial geometry (demo designer)
GRID_X_m = [0.0, 4.0, 8.0, 12.0]      # grids 1-4 (12 m)
GRID_Y_m = [0.0, 5.0, 10.0]           # grids A-C (10 m)
STOREY_m = [3.2, 3.2]                 # ground->L1, L1->roof
SLAB_mm = 150.0
BEAM_B_mm, BEAM_H_mm = 250.0, 500.0   # overall depth incl. slab
COL_mm = 300.0
FOOT_H_mm = 500.0
SOIL_OVER_m = 0.5
POOL = dict(L=8.0, B=4.0, H=1.5, t_wall=250.0, t_floor=250.0)
CRACKED = {"beam": 0.35, "column": 0.70}   # ACI-type effective stiffness factors, clause to be verified


def wj(name: str, data: dict) -> Path:
    p = HERE / name
    p.write_text(json.dumps(data, indent=2))
    print("wrote", p)
    return p


def rj(rel: str) -> dict:
    return json.loads((CALCS / rel).read_text())


def load_table() -> dict:
    rows = {}
    with open(ROOT / "data" / "load_tables.csv", newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["family"] in (FAMILY, "ANY"):
                rows[r["description"]] = float(r["value_kPa"])
    return rows


def area_loads() -> dict:
    t = load_table()
    slab = t["RC slab per 100 mm thickness (25 kN/m3)"] * SLAB_mm / 100.0
    gk_L1 = slab + t["Screed 50 mm"] + t["Floor tiles incl. bedding"] + \
        t["Ceiling and services allowance"] + t["Lightweight partitions allowance"]
    gk_roof = slab + t["Screed 50 mm"] + t["Roof waterproofing and insulation"] + \
        t["Ceiling and services allowance"]
    return {"gk_L1": round(gk_L1, 3), "qk_L1": t["Residential floors (dwellings)"],
            "gk_roof": round(gk_roof, 3), "qk_roof": t["Ordinary flat roof"]}


# ------------------------------------------------------------------ stage: loads
def stage_loads():
    al = area_loads()
    z_roof = sum(STOREY_m)
    wj("wind_mwfrs.json", {
        "family": FAMILY, "V_m_per_s": V_m_per_s, "z_m": z_roof, "exposure": EXPOSURE_WIND,
        "Kzt": 1.0, "Kd": 0.85, "Ke": 1.0, "GCpi": 0.0,
        "surfaces": [{"name": "MWFRS windward wall (Cp 0.8, G=1 implied - conservative)", "GCp": 0.8},
                     {"name": "MWFRS leeward wall (Cp -0.5, G=1 implied)", "GCp": -0.5}],
        "_note": f"Site values {PH}. GCpi = 0 because internal pressure cancels in the net lateral "
                 "MWFRS load. Cp values are placeholders - verify against ASCE 7 figures."})
    wj("wind_roof_cc.json", {
        "family": FAMILY, "V_m_per_s": V_m_per_s, "z_m": z_roof, "exposure": EXPOSURE_WIND,
        "Kzt": 1.0, "Kd": 0.85, "Ke": 1.0, "GCpi": 0.18,
        "surfaces": [{"name": "MWFRS roof (Cp -0.9, G=1 implied)", "GCp": -0.9},
                     {"name": "C&C roof corner", "GCp": -2.8},
                     {"name": "C&C wall zone 5", "GCp": -1.4}],
        "_note": f"Site values {PH}. GCp/Cp values are placeholders (skill example values) - verify "
                 "against ASCE 7 figures."})
    # tributary data per column type
    sw_col = COL_mm / 1e3 * COL_mm / 1e3 * STOREY_m[0] * GAMMA_C
    stem = BEAM_B_mm / 1e3 * (BEAM_H_mm - SLAB_mm) / 1e3 * GAMMA_C      # kN/m beam stem
    wall_line = WALL_kPa * (STOREY_m[0] - BEAM_H_mm / 1e3)               # kN/m
    types = {  # id: (trib_area_m2, beam_length_m, perimeter_wall_m, count)
        "C_int (B2,B3)": (4.0 * 5.0, 4.0 + 5.0, 0.0, 2),
        "C_edge_long (A2,A3,C2,C3)": (4.0 * 2.5, 4.0 + 2.5, 4.0, 4),
        "C_edge_short (B1,B4)": (2.0 * 5.0, 5.0 + 2.0, 5.0, 2),
        "C_corner (A1,A4,C1,C4)": (2.0 * 2.5, 2.0 + 2.5, 2.0 + 2.5, 4),
    }
    cols = [{"id": k, "trib_area_m2": a, "self_weight_kN_per_floor": round(sw_col + stem * lb + wall_line * lw, 2)}
            for k, (a, lb, lw, n) in types.items()]
    wj("takedown.json", {
        "family": FAMILY,
        "floors": [{"name": "Roof", "gk_kPa": al["gk_roof"], "qk_kPa": al["qk_roof"]},
                   {"name": "Level 1", "gk_kPa": al["gk_L1"], "qk_kPa": al["qk_L1"]}],
        "columns": cols,
        "_column_counts": {k: v[3] for k, v in types.items()},
        "_note": "gk/qk from data/load_tables.csv (typical/placeholder). self_weight_kN_per_floor = "
                 f"column {sw_col:.2f} kN + beam stem {stem:.3f} kN/m x tributary beam length + "
                 f"perimeter wall {wall_line:.3f} kN/m x wall length (wall {WALL_kPa} kPa = {APH}). "
                 "Roof live load Lr entered as qk (factored 1.6 by engine - conservative). "
                 "Ground floor is slab-on-grade (not taken down to columns)."})
    # seismic weight: sum of G over all columns (from takedown run later) -> use area loads now
    A_plan = (GRID_X_m[-1]) * (GRID_Y_m[-1])
    W_kN = None
    wj("seismic.json", {
        "family": FAMILY, "SDS": None, "SD1": None, "R": 3.0, "Ie": 1.0, "hn_m": z_roof,
        "W_kN": W_kN, "TL_s": None,
        "_note": f"Ss = 0.30 g, S1 = 0.10 g, site class D ({PH}). The engine needs SDS/SD1 and has no "
                 "Ss/S1 -> SDS/SD1 conversion (site coefficients Fa/Fv); left REQUIRED. R = 3 "
                 "(ordinary RC moment frame, clause to be verified). W_kN, TL_s required."})
    print("area loads:", al, "plan area", A_plan)


# ------------------------------------------------------------------ stage: frame
def stage_frame():
    al = area_loads()
    wm = rj("wind_mwfrs/loads_wind.json")["outputs"]["pressures_kPa"]
    wr = rj("wind_roof_cc/loads_wind.json")["outputs"]["pressures_kPa"]
    p_net = abs(wm["MWFRS windward wall (Cp 0.8, G=1 implied - conservative)"]) + \
        abs(wm["MWFRS leeward wall (Cp -0.5, G=1 implied)"])
    p_roof = wr["MWFRS roof (Cp -0.9, G=1 implied)"]           # negative = suction
    trib = 4.0                                                # frame on grid 2, bays 4 m each side
    E = 4700.0 * math.sqrt(FC_MPa)                            # ACI Ec, clause to be verified
    G = E / (2 * (1 + 0.2))
    def sec(b, h, k):
        return {"A_mm2": b * h, "Iz_mm4": k * b * h ** 3 / 12.0, "Iy_mm4": k * h * b ** 3 / 12.0,
                "J_mm4": 0.141 * max(b, h) * min(b, h) ** 3 * k}
    ys = GRID_Y_m
    lv = [0.0, STOREY_m[0], sum(STOREY_m)]
    names = "ABC"
    nodes = {f"{names[i]}{j}": [x, lv[j], 0.0] for i, x in enumerate(ys) for j in range(3)}
    members = []
    for i in range(3):
        for j in range(2):
            members.append({"name": f"C{names[i]}{j + 1}", "i": f"{names[i]}{j}", "j": f"{names[i]}{j + 1}",
                            "material": "C28", "section": "COL300"})
    for j in (1, 2):
        for i in range(2):
            members.append({"name": f"B{names[i]}{names[i + 1]}{j}", "i": f"{names[i]}{j}",
                            "j": f"{names[i + 1]}{j}", "material": "C28", "section": "B250x500"})
    stem = BEAM_B_mm / 1e3 * (BEAM_H_mm - SLAB_mm) / 1e3 * GAMMA_C
    D1 = al["gk_L1"] * trib + stem
    L1 = al["qk_L1"] * trib
    D2 = al["gk_roof"] * trib + stem
    Lr = al["qk_roof"] * trib
    W_roof = -p_roof * trib                                   # upward (+Fy) line load
    mloads = []
    for i in range(2):
        b1, b2 = f"B{names[i]}{names[i + 1]}1", f"B{names[i]}{names[i + 1]}2"
        mloads += [{"member": b1, "dir": "FY", "w_kN_per_m": -round(D1, 3), "case": "D"},
                   {"member": b1, "dir": "FY", "w_kN_per_m": -round(L1, 3), "case": "L"},
                   {"member": b2, "dir": "FY", "w_kN_per_m": -round(D2, 3), "case": "D"},
                   {"member": b2, "dir": "FY", "w_kN_per_m": -round(Lr, 3), "case": "Lr"},
                   {"member": b2, "dir": "FY", "w_kN_per_m": round(W_roof, 3), "case": "W"}]
    F1 = p_net * trib * (STOREY_m[0] / 2 + STOREY_m[1] / 2)
    F2 = p_net * trib * (STOREY_m[1] / 2)
    nloads = [{"node": "A1", "dir": "FX", "P_kN": round(F1, 3), "case": "W"},
              {"node": "A2", "dir": "FX", "P_kN": round(F2, 3), "case": "W"}]
    combos = {  # ASCE 7 LRFD basic combinations as in engine/loads.py combinations()
        "1.4D": {"D": 1.4},
        "1.2D+1.6L+0.5Lr": {"D": 1.2, "L": 1.6, "Lr": 0.5},
        "1.2D+1.6Lr+L": {"D": 1.2, "Lr": 1.6, "L": 1.0},
        "1.2D+1.6Lr+0.5W": {"D": 1.2, "Lr": 1.6, "W": 0.5},
        "1.2D+1.0W+L+0.5Lr": {"D": 1.2, "W": 1.0, "L": 1.0, "Lr": 0.5},
        "0.9D+1.0W": {"D": 0.9, "W": 1.0},
        "SLS D+L": {"D": 1.0, "L": 1.0, "Lr": 1.0},
        "D only": {"D": 1.0},
        "W only": {"W": 1.0},
        "SLS drift 0.6W": {"W": 0.6},
    }
    wj("frame.json", {
        "family": FAMILY, "plane": "XY", "nodes": nodes,
        "materials": {"C28": {"E_MPa": round(E, 1), "G_MPa": round(G, 1), "nu": 0.2, "rho_kg_m3": 0.0}},
        "sections": {"COL300": sec(COL_mm, COL_mm, CRACKED["column"]),
                     "B250x500": sec(BEAM_B_mm, BEAM_H_mm, CRACKED["beam"])},
        "members": members,
        "supports": {"A0": "fixed", "B0": "fixed", "C0": "fixed"},
        "member_loads": mloads, "node_loads": nloads, "combos": combos,
        "drift_nodes": {"A1": STOREY_m[0], "A2": sum(STOREY_m)},
        "drift_limit_ratio": 0.0025,
        "_note": f"Typical interior frame on grid 2 (Y direction, 2 bays x 5 m, 2 storeys), tributary "
                 f"width {trib} m. Wind (site values {PH}): net lateral p = {p_net:.3f} kPa "
                 f"(windward+leeward, GCpi 0) x {trib} m x storey tributary height -> F1 = {F1:.2f} kN, "
                 f"F2 = {F2:.2f} kN; roof suction {p_roof:.3f} kPa x {trib} m upward on roof beams. "
                 f"E = 4700 sqrt(fc) = {E:.0f} MPa; cracked I factors {CRACKED} (clause to be verified). "
                 "Self-weight via load case D (rho 0 in material). Drift limit H/400 = project "
                 "criterion PLACEHOLDER; engine applies it to every combo (only 'SLS drift 0.6W' "
                 "is the intended drift combo)."})


# ------------------------------------------------------------------ stage: design
ULS = ["1.4D", "1.2D+1.6L+0.5Lr", "1.2D+1.6Lr+L", "1.2D+1.6Lr+0.5W", "1.2D+1.0W+L+0.5Lr", "0.9D+1.0W"]


def stage_design():
    fr = rj("frame_analysis.json")["outputs"]
    mem = [m for m in fr["members"] if m["combo"] in ULS]
    beams = [m for m in mem if m["member"].startswith("B")]
    cols = [m for m in mem if m["member"].startswith("C") and m["member"].endswith("1")]
    bM = max(beams, key=lambda m: m["Mz_absmax_kNm"])
    bV = max(beams, key=lambda m: m["Vy_absmax_kN"])
    link, db, nb = 10.0, 20.0, 3   # iteration 2: 4-H16 FAILED flexure (util 1.02)
    s_bars = (BEAM_B_mm - 2 * COVER_mm - 2 * link - db) / (nb - 1)
    wj("beam.json", {
        "id": "rc_beam_B1", "family": FAMILY, "b_mm": BEAM_B_mm, "h_mm": BEAM_H_mm,
        "fc_MPa": FC_MPa, "fy_MPa": FY_MPa, "M_Ed_kNm": round(bM["Mz_absmax_kNm"], 2),
        "V_Ed_kN": round(bV["Vy_absmax_kN"], 2), "bar_dia_mm": db, "n_bars": nb,
        "exposure": "weather_bar_ge_19", "cover_mm": COVER_mm, "link_dia_mm": link,
        "Asw_mm2": round(2 * math.pi * link ** 2 / 4, 1), "s_mm": 150, "bar_spacing_mm": round(s_bars, 0),
        "_source": f"Mu from {bM['member']} / {bM['combo']}; Vu from {bV['member']} / {bV['combo']} "
                   "(frame_analysis.json, member abs max incl. centreline values - conservative). "
                   f"Cover {COVER_mm} mm = {PH} (marine C2); engine has no 'C2' key for US, "
                   "so ACI condition 'weather_bar_ge_19' (50 mm) with cover override is used."})
    # column: governing compression and governing moment in ground storey
    # PyNite axial sign: inspect - compression appears as positive in max_axial
    cN = max(cols, key=lambda m: max(abs(m["N_max_kN"]), abs(m["N_min_kN"])))
    cM = max(cols, key=lambda m: m["Mz_absmax_kNm"])
    lu = STOREY_m[0] - BEAM_H_mm / 1e3
    k = 1.2   # PLACEHOLDER effective length factor, sway frame (verify by alignment chart)
    for tag, c in (("maxN", cN), ("maxM", cM)):
        N = max(abs(c["N_max_kN"]), abs(c["N_min_kN"]))
        M_min = N * (15.0 + 0.03 * COL_mm) / 1e3   # ACI minimum moment Pu(15+0.03h), clause to be verified
        M = max(c["Mz_absmax_kNm"], M_min)
        wj(f"column_{tag}.json", {
            "id": f"rc_column_C1_{tag}", "family": FAMILY, "b_mm": COL_mm, "h_mm": COL_mm,
            "fc_MPa": FC_MPa, "fy_MPa": FY_MPa, "N_Ed_kN": round(N, 2),
            "M_Ed_kNm": round(M, 2), "bar_dia_mm": 16, "n_bars_per_face": 3,
            "exposure": "weather_bar_le_16", "cover_mm": COVER_mm, "link_dia_mm": 10,
            "l0_m": round(k * lu, 3), "braced": False,
            "_source": f"{c['member']} / {c['combo']} from frame_analysis.json; l0 = k lu = {k} x {lu} m "
                       f"(k PLACEHOLDER, sway frame). M_Ed = max(frame Mz {c['Mz_absmax_kNm']} kNm, ACI min "
                       f"Pu(15+0.03h) = {M_min:.2f} kNm). Cover {COVER_mm} mm = {PH}."})
    al = area_loads()
    from_engine = load_combos(al["gk_L1"], al["qk_L1"])
    wj("slab.json", {
        "id": "rc_slab_S1", "family": FAMILY, "h_mm": SLAB_mm, "fc_MPa": FC_MPa, "fy_MPa": FY_MPa,
        "w_uls_kN_per_m2": round(from_engine, 3), "lx_m": 4.0, "ly_m": 5.0, "bar_dia_mm": 12,
        "bar_spacing_mm": 200, "exposure": "weather_bar_le_16", "cover_mm": COVER_mm,
        "_source": f"Level 1 panel 4 x 5 m; w_uls = max ULS of engine.loads.combinations(US, G={al['gk_L1']}, "
                   f"Q={al['qk_L1']}). Cover {COVER_mm} mm = {PH} (soffit exposed to salt air)."})
    td = rj("loads_takedown.json")["outputs"]["footing_loads"]["C_int (B2,B3)"]
    wj("footing_pad.json", {
        "family": FAMILY, "N_G_kN": td["G_kN"], "N_Q_kN": td["Q_kN"], "q_allow_kPa": Q_ALLOW_kPa,
        "cx_mm": COL_mm, "cy_mm": COL_mm, "h_mm": FOOT_H_mm, "cover_mm": COVER_EARTH_mm, "bar_mm": 16,
        "fck_MPa": FC_MPa, "fy_MPa": FY_MPa, "M_kNm": 0.0, "B_m": 1.85, "soil_over_m": SOIL_OVER_m,
        "gamma_soil_kN_per_m3": GAMMA_SOIL})
    wj("pool.json", {
        "id": "pool_shell", "family": FAMILY, "H_wall_m": POOL["H"], "t_wall_mm": POOL["t_wall"],
        "t_floor_mm": POOL["t_floor"], "pool_length_m": POOL["L"], "pool_width_m": POOL["B"],
        "fc_MPa": FC_MPa, "fy_MPa": FY_MPa, "bar_dia_mm": 12, "bar_spacing_mm": 150,
        "exposure": "weather_bar_le_16", "cover_mm": COVER_mm,
        "soil_unit_weight_kN_per_m3": GAMMA_SOIL, "soil_Ka": KA_SOIL,
        "groundwater_depth_below_ground_m": GW_DEPTH_m, "flotation_FS": 1.25,
        "_source": f"Groundwater {GW_DEPTH_m} m and cover {COVER_mm} mm = {PH}; soil unit weight "
                   f"{GAMMA_SOIL} and Ka {KA_SOIL} = {APH}."})


def load_combos(G, Q):
    sys.path.insert(0, str(ROOT))
    from engine.loads import combinations
    return max(combinations(FAMILY, G, Q)["ULS"].values())


# ------------------------------------------------------------------ stage: stability
def stage_stability():
    fr = rj("frame_analysis.json")["outputs"]["reactions"]
    pad = rj("footing_pad.json")["outputs"]
    B = pad["B_m"]
    rD = next(x for x in fr if x["combo"] == "D only" and x["node"] == "A0")
    rW = next(x for x in fr if x["combo"] == "W only" and x["node"] == "A0")
    G_foot = B * B * FOOT_H_mm / 1e3 * GAMMA_C
    G_soil = B * B * SOIL_OVER_m * GAMMA_SOIL
    wj("footing_stability.json", {
        "family": FAMILY, "B_m": B, "L_m": B,
        "G_kN": round(rD["FY_kN"] + G_foot + G_soil, 2),
        "uplift_W_kN": round(max(-rW["FY_kN"], 0.0), 2), "H_W_kN": round(abs(rW["FX_kN"]), 2),
        "M_W_kNm": round(abs(rW["MZ_kNm"]), 2), "mu_base": MU_BASE, "lever_H_m": FOOT_H_mm / 1e3,
        "q_allow_kPa": Q_ALLOW_kPa})
    print(f"_note: edge column A0 (grid 2). G = D reaction {rD['FY_kN']} + footing {G_foot:.2f} + soil "
          f"{G_soil:.2f}; W-only reaction FY {rW['FY_kN']}, FX {rW['FX_kN']}, MZ {rW['MZ_kNm']}. "
          f"mu_base {MU_BASE} = {APH}")


if __name__ == "__main__":
    _S = {"loads": stage_loads, "frame": stage_frame, "design": stage_design,
     "stability": stage_stability}
    if sys.argv[1] in _S:
        _S[sys.argv[1]]()


# ------------------------------------------------------------------ stage: uplift (appended)
def stage_uplift():
    w = rj("wind_roof_cc/loads_wind.json")
    al = area_loads()
    gcp = -0.9
    wj("uplift.json", {"family": FAMILY, "q_kPa": w["outputs"]["q_kPa"],
                       "c_net": round(gcp - w["inputs"]["GCpi"], 3),
                       "area_m2": GRID_X_m[-1] * GRID_Y_m[-1], "gk_kPa": al["gk_roof"],
                       "_note": f"Whole roof slab, MWFRS Cp -0.9 minus GCpi +0.18 (placeholders); "
                                f"q from wind_roof_cc ({PH})."})


if __name__ == "__main__" and sys.argv[1] == "uplift":
    stage_uplift()

# Assumptions: DEMO only - all inputs are placeholders, not site data.
# DRAFT — must be reviewed and sealed by a licensed professional engineer before construction.
