"""Toolkit engine: MEP (electrical, plumbing, HVAC, fire sprinkler).

DRAFT — must be reviewed and sealed by a licensed professional engineer before construction.
All tabulated data (data/mep_tables.csv and the hazard tables below) are TYPICAL values;
verify with the local code and authority having jurisdiction.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.common import CalcResult, Check, check_family, read_csv, add_name_arg, load_input_with_assumptions  # noqa: E402

TYPICAL = "Tabulated data are typical values — verify with local code."
W_PER_TON_REFRIG = 3516.85
RHO_CU_OHM_MM2_PER_M = 0.0225   # copper at ~70 C operating temperature


# ---------------------------------------------------------------- table helpers
def table(name: str) -> dict[float, float]:
    """Return {key: value} for one table of data/mep_tables.csv (numeric keys)."""
    out = {}
    for row in read_csv("mep_tables.csv"):
        if row["table"] == name:
            try:
                out[float(row["key"])] = float(row["value"])
            except ValueError:
                out[row["key"]] = float(row["value"])
    return out


def table_str(name: str) -> dict[str, float]:
    return {row["key"]: float(row["value"]) for row in read_csv("mep_tables.csv")
            if row["table"] == name}


def interp(x: float, pts: dict[float, float]) -> float:
    """Linear interpolation on a sorted numeric table; extrapolates linearly at the top."""
    xs = sorted(pts)
    if x <= xs[0]:
        return pts[xs[0]]
    for a, b in zip(xs, xs[1:]):
        if x <= b:
            return pts[a] + (pts[b] - pts[a]) * (x - a) / (b - a)
    a, b = xs[-2], xs[-1]
    return pts[b] + (pts[b] - pts[a]) * (x - b) / (b - a)


def _missing(res: CalcResult, data: dict, keys: list[str]) -> bool:
    for k in keys:
        if data.get(k) is None:
            res.required_inputs.append(k)
    return bool(res.required_inputs)


# ================================================================ ELECTRICAL
def circuit_current_A(P_kW: float, V_V: float, pf: float, phases: int) -> float:
    """Line current: 3-phase I = P/(sqrt3 V pf) with V line-line; 1-phase I = P/(V pf)."""
    if phases == 3:
        return P_kW * 1000 / (math.sqrt(3) * V_V * pf)
    return P_kW * 1000 / (V_V * pf)


def voltage_drop_pct(I_A: float, L_m: float, A_mm2: float, V_V: float, pf: float,
                     phases: int) -> float:
    """Resistive voltage drop (reactance neglected): 3ph sqrt3*I*R*pf, 1ph 2*I*R*pf."""
    R_ohm = RHO_CU_OHM_MM2_PER_M * L_m / A_mm2
    k = math.sqrt(3) if phases == 3 else 2.0
    return 100 * k * I_A * R_ohm * pf / V_V


def select_breaker_A(I_A: float) -> float:
    for rating in sorted(table("breaker").values()):
        if rating >= I_A:
            return rating
    raise ValueError(f"design current {I_A:.0f} A exceeds breaker table")


def select_cable_mm2(In_A: float, I_A: float, L_m: float, V_V: float, pf: float,
                     phases: int, vd_limit_pct: float) -> tuple[float, float, float]:
    """Smallest Cu cable with ampacity >= breaker In and voltage drop <= limit."""
    amp = table("ampacity_cu_pvc")
    for A in sorted(amp):
        vd = voltage_drop_pct(I_A, L_m, A, V_V, pf, phases)
        if amp[A] >= In_A and vd <= vd_limit_pct:
            return A, amp[A], vd
    A = max(amp)
    return A, amp[A], voltage_drop_pct(I_A, L_m, A, V_V, pf, phases)


def electrical_load_schedule(data: dict) -> CalcResult:
    """Load schedule: connected load, demand load, current, cable, breaker per circuit.

    data: family, V_3ph_V, V_1ph_V, vd_limit_pct, circuits=[{name, P_kW, qty, pf,
    phases(1|3), L_m, category, continuous(bool), demand_factor(optional)}].
    """
    family = check_family(data.get("family", "EC"))
    res = CalcResult("Electrical load schedule", family, data)
    res.assumptions += [TYPICAL, "Copper PVC cable, reactance neglected in voltage drop.",
                        "Ampacity not derated for grouping/ambient unless derating factor given."]
    if _missing(res, data, ["V_3ph_V", "V_1ph_V", "circuits"]):
        return res
    vd_limit = data.get("vd_limit_pct", 3.0)
    derate = data.get("derating_factor", 1.0)
    res.assumptions.append(f"Voltage drop limit {vd_limit}% (design criterion), derating {derate}.")
    if family == "US":
        res.assumptions.append("US: continuous loads sized at 125% for OCPD (NEC practice).")
    dfs = table_str("demand_factor")
    rows, conn_kW, dem_kW = [], 0.0, 0.0
    for c in data["circuits"]:
        phases = int(c.get("phases", 1))
        V = data["V_3ph_V"] if phases == 3 else data["V_1ph_V"]
        P = c["P_kW"] * c.get("qty", 1)
        df = c.get("demand_factor", dfs.get(c.get("category", "other"), 1.0))
        I = circuit_current_A(P, V, c.get("pf", 0.9), phases)
        I_ocpd = I * 1.25 if (family == "US" and c.get("continuous", True)) else I
        In = select_breaker_A(I_ocpd)
        A, Iz, vd = select_cable_mm2(In / derate, I, c.get("L_m", 20), V, c.get("pf", 0.9),
                                     phases, vd_limit)
        conn_kW += P
        dem_kW += P * df
        rows.append({"name": c["name"], "connected_kW": round(P, 2), "demand_factor": df,
                     "demand_kW": round(P * df, 2), "I_A": round(I, 1), "breaker_A": In,
                     "cable_mm2": A, "Iz_A": round(Iz * derate, 1), "vd_pct": round(vd, 2)})
        res.steps.append(f"{c['name']}: I = {I:.1f} A, In = {In:.0f} A, cable {A} mm2, VD {vd:.2f}%")
        res.checks.append(Check(f"{c['name']} In <= Iz", In, Iz * derate, "A"))
        res.checks.append(Check(f"{c['name']} voltage drop", vd, vd_limit, "%"))
    I_main = circuit_current_A(dem_kW, data["V_3ph_V"], data.get("pf_main", 0.9), 3)
    res.steps.append(f"Connected {conn_kW:.1f} kW, demand {dem_kW:.1f} kW, main I = {I_main:.1f} A")
    res.outputs = {"circuits": rows, "connected_kW": round(conn_kW, 2),
                   "demand_kW": round(dem_kW, 2), "main_I_A": round(I_main, 1)}
    return res


# ================================================================ PLUMBING
def probable_flow_Ls(wsfu: float) -> float:
    return interp(wsfu, table("hunter_tank"))


def size_supply_pipe(Q_Ls: float, v_max_m_s: float) -> tuple[float, float, float]:
    """Smallest DN whose velocity <= v_max. Returns (DN, ID_mm, v_m_s)."""
    for dn, id_mm in sorted(table("pipe_dn").items()):
        v = Q_Ls / 1000 / (math.pi * (id_mm / 1000) ** 2 / 4)
        if v <= v_max_m_s:
            return dn, id_mm, v
    raise ValueError("flow exceeds pipe table")


def size_drain(dfu: float, slope_pct: float | None, horizontal_branch: bool) -> float:
    """Smallest DN whose DFU capacity >= dfu (branch table or 1%/2% building drain)."""
    if horizontal_branch:
        tab = table("drain_branch")
    else:
        tab = table("drain_slope2" if slope_pct >= 2 else "drain_slope1")
    for dn in sorted(tab):
        if tab[dn] >= dfu:
            return dn
    raise ValueError("DFU exceeds drain table")


def vent_size(drain_DN: float) -> float:
    """Rule of thumb: vent >= half drain DN, min DN32 (typical; verify)."""
    candidates = [32, 40, 50, 65, 80, 100, 125, 150]
    return next(d for d in candidates if d >= max(32, drain_DN / 2))


def plumbing_sizing(data: dict) -> CalcResult:
    """data: family, fixtures={type: count}, v_max_m_s, drain_slope_pct."""
    family = check_family(data.get("family", "EC"))
    res = CalcResult("Plumbing supply, drainage and vent sizing", family, data)
    res.assumptions += [TYPICAL, "Probable flow from Hunter-type curve for tank WCs.",
                        "Vent sized by half-drain-diameter rule of thumb."]
    if _missing(res, data, ["fixtures", "drain_slope_pct"]):
        return res
    v_max = data.get("v_max_m_s", 1.5)
    wsfu_t, dfu_t = table_str("wsfu"), table_str("dfu")
    wsfu = sum(wsfu_t[k] * n for k, n in data["fixtures"].items())
    dfu = sum(dfu_t[k] * n for k, n in data["fixtures"].items())
    Q = probable_flow_Ls(wsfu)
    dn, id_mm, v = size_supply_pipe(Q, v_max)
    drain_dn = size_drain(dfu, data["drain_slope_pct"], horizontal_branch=False)
    if any(k.startswith("wc") for k in data["fixtures"]):
        drain_dn = max(drain_dn, 100)
        res.assumptions.append("Drain with WC not less than DN100 (typical).")
    vdn = vent_size(drain_dn)
    res.steps += [f"WSFU = {wsfu:.1f} -> Q = {Q:.2f} L/s",
                  f"Supply DN{dn:.0f} (ID {id_mm} mm), v = {v:.2f} m/s",
                  f"DFU = {dfu:.0f} at {data['drain_slope_pct']}% -> drain DN{drain_dn:.0f}",
                  f"Vent DN{vdn:.0f}"]
    res.checks.append(Check("Supply velocity", v, v_max, "m/s"))
    tab = table("drain_slope2" if data["drain_slope_pct"] >= 2 else "drain_slope1")
    res.checks.append(Check("Drain DFU capacity", dfu, tab[drain_dn], "DFU"))
    res.outputs = {"wsfu": wsfu, "dfu": dfu, "Q_Ls": round(Q, 3), "supply_DN": dn,
                   "v_m_s": round(v, 2), "drain_DN": drain_dn, "vent_DN": vdn}
    return res


# ================================================================ HVAC
def hvac_cooling_load(data: dict) -> CalcResult:
    """Simplified CLTD / area method (tropical).

    data: family, area_m2, walls=[{A_m2,U_W_m2K,CLTD_K}], roof={A_m2,U,CLTD_K},
    glass=[{A_m2,U_W_m2K,SC,SHGF_W_m2,CLF}], t_out_C, t_in_C, w_out_kg_kg, w_in_kg_kg,
    people, sens_W_per_person, lat_W_per_person, lighting_W_m2, equipment_W_m2, vent_Ls.
    """
    family = check_family(data.get("family", "EC"))
    res = CalcResult("HVAC cooling load (CLTD/area method)", family, data)
    res.assumptions += [TYPICAL, "Air density 1.2 kg/m3; sensible 1.23 W/(L/s K), "
                        "latent 3010 W/(L/s per kg/kg).", "Lighting/equipment CLF = 1.0."]
    if _missing(res, data, ["area_m2", "t_out_C", "t_in_C", "w_out_kg_kg", "w_in_kg_kg"]):
        return res
    dT = data["t_out_C"] - data["t_in_C"]
    env = sum(w["A_m2"] * w["U_W_m2K"] * w["CLTD_K"] for w in data.get("walls", []))
    if data.get("roof"):
        r = data["roof"]
        env += r["A_m2"] * r["U_W_m2K"] * r["CLTD_K"]
    glass_cond = sum(g["A_m2"] * g["U_W_m2K"] * dT for g in data.get("glass", []))
    solar = sum(g["A_m2"] * g["SC"] * g["SHGF_W_m2"] * g.get("CLF", 1.0)
                for g in data.get("glass", []))
    n = data.get("people", 0)
    ppl_s = n * data.get("sens_W_per_person", 75)
    ppl_l = n * data.get("lat_W_per_person", 55)
    light = data["area_m2"] * data.get("lighting_W_m2", 10)
    equip = data["area_m2"] * data.get("equipment_W_m2", 10)
    q_Ls = data.get("vent_Ls", 0)
    vent_s = 1.23 * q_Ls * dT
    vent_l = 3010 * q_Ls * (data["w_out_kg_kg"] - data["w_in_kg_kg"])
    sens = env + glass_cond + solar + ppl_s + light + equip + vent_s
    lat = ppl_l + vent_l
    sf = data.get("safety_factor", 1.1)
    total_W = (sens + lat) * sf
    for label, val in [("Envelope (walls+roof)", env), ("Glass conduction", glass_cond),
                       ("Solar", solar), ("People sensible", ppl_s), ("People latent", ppl_l),
                       ("Lighting", light), ("Equipment", equip), ("Ventilation sensible", vent_s),
                       ("Ventilation latent", vent_l)]:
        res.steps.append(f"{label}: {val:.0f} W")
    res.steps.append(f"Total = ({sens:.0f} + {lat:.0f}) x {sf} = {total_W:.0f} W")
    res.outputs = {"sensible_W": round(sens), "latent_W": round(lat), "SHR": round(sens / (sens + lat), 3),
                   "total_kW": round(total_W / 1000, 2), "tons": round(total_W / W_PER_TON_REFRIG, 2),
                   "W_per_m2": round(total_W / data["area_m2"], 1)}
    if data.get("installed_kW"):
        res.checks.append(Check("Installed cooling capacity", total_W / 1000, data["installed_kW"], "kW"))
    return res


def duct_friction_Pa_m(Q_m3s: float, D_m: float, eps_m: float = 0.00009) -> float:
    """Darcy-Weisbach with Swamee-Jain friction factor, air 1.2 kg/m3, nu 1.5e-5."""
    v = Q_m3s / (math.pi * D_m ** 2 / 4)
    Re = v * D_m / 1.5e-5
    f = 0.25 / math.log10(eps_m / (3.7 * D_m) + 5.74 / Re ** 0.9) ** 2
    return f / D_m * 1.2 * v ** 2 / 2


def duct_diameter_m(Q_m3s: float, R_Pa_m: float) -> float:
    """Round duct diameter giving friction rate R (bisection)."""
    lo, hi = 0.02, 5.0
    for _ in range(100):
        mid = (lo + hi) / 2
        if duct_friction_Pa_m(Q_m3s, mid) > R_Pa_m:
            lo = mid
        else:
            hi = mid
    return hi


def duct_sizing(data: dict) -> CalcResult:
    """Equal friction: data: ducts=[{name, Q_m3s}], friction_Pa_m, v_max_m_s, aspect(optional)."""
    family = check_family(data.get("family", "EC"))
    res = CalcResult("Duct sizing (equal friction)", family, data)
    res.assumptions += ["Galvanised steel roughness 0.09 mm; air 1.2 kg/m3, 20 C.",
                        "Rectangular equivalent by Huebscher formula."]
    if _missing(res, data, ["ducts"]):
        return res
    R = data.get("friction_Pa_m", 1.0)
    v_max = data.get("v_max_m_s", 6.0)
    rows = []
    for d in data["ducts"]:
        D = duct_diameter_m(d["Q_m3s"], R)
        v = d["Q_m3s"] / (math.pi * D ** 2 / 4)
        ar = d.get("aspect", 2.0)
        b = D / (1.30 * ar ** 0.625 / (1 + ar) ** 0.25)  # De = 1.30 (ab)^0.625/(a+b)^0.25
        rows.append({"name": d["name"], "D_mm": round(D * 1000), "v_m_s": round(v, 2),
                     "rect_mm": [round(ar * b * 1000), round(b * 1000)]})
        res.steps.append(f"{d['name']}: Q {d['Q_m3s']} m3/s -> D {D*1000:.0f} mm, v {v:.2f} m/s")
        res.checks.append(Check(f"{d['name']} velocity", v, v_max, "m/s"))
    res.outputs = {"ducts": rows}
    return res


# ================================================================ FIRE SPRINKLER
# Typical design values — verify with NFPA 13 / EN 12845 current editions.
# density mm/min, design area m2, max coverage m2/head, max spacing m, hose L/min
HAZARD = {
    "US": {"LH": (4.1, 139, 20.9, 4.6, 379), "OH1": (6.1, 139, 12.1, 4.6, 950),
           "OH2": (8.1, 139, 12.1, 4.6, 950), "EH1": (12.2, 232, 9.3, 3.7, 1900),
           "EH2": (16.3, 232, 9.3, 3.7, 1900)},
    "EC": {"LH": (2.25, 84, 21.0, 4.6, 0), "OH1": (5.0, 72, 12.0, 4.0, 0),
           "OH2": (5.0, 144, 12.0, 4.0, 0), "OH3": (5.0, 216, 12.0, 4.0, 0),
           "OH4": (5.0, 360, 12.0, 4.0, 0), "HHP1": (7.5, 260, 9.0, 3.7, 0)},
}


def hazen_williams_bar_per_m(Q_Lmin: float, d_mm: float, C: float) -> float:
    """p = 6.05e5 Q^1.85 / (C^1.85 d^4.87), Q in L/min, d in mm, p in bar/m."""
    return 6.05e5 * Q_Lmin ** 1.85 / (C ** 1.85 * d_mm ** 4.87)


def heads_in_room(L_m: float, W_m: float, S_max_m: float, cov_max_m2: float) -> int:
    grid = math.ceil(L_m / S_max_m) * math.ceil(W_m / S_max_m)
    return max(grid, math.ceil(L_m * W_m / cov_max_m2))


def fire_sprinkler_layout(data: dict) -> CalcResult:
    """data: family (US=NFPA 13 style, EC=EN 12845 style), hazard, rooms=[{name,L_m,W_m}],
    K_factor (L/min/bar^0.5), pipe={L_m,d_mm,C,dz_m}, supply_pressure_bar, supply_flow_Lmin."""
    family = check_family(data.get("family", "US"))
    res = CalcResult("Fire sprinkler layout and hydraulic demand", family, data)
    res.assumptions += ["Hazard table values typical — verify with NFPA 13 / EN 12845.",
                        "Simple single-path Hazen-Williams loss; full hydraulic calc required.",
                        "Rectangular rooms; uniform grid spacing."]
    if _missing(res, data, ["hazard", "rooms", "supply_pressure_bar"]):
        return res
    if data["hazard"] not in HAZARD[family]:
        raise ValueError(f"hazard must be one of {list(HAZARD[family])}")
    dens, A_des, cov, S, hose = HAZARD[family][data["hazard"]]
    rows, total_heads = [], 0
    for r in data["rooms"]:
        n = heads_in_room(r["L_m"], r["W_m"], S, cov)
        total_heads += n
        rows.append({"name": r["name"], "heads": n, "cov_m2_per_head": round(r["L_m"] * r["W_m"] / n, 2)})
        res.steps.append(f"{r['name']}: {r['L_m']}x{r['W_m']} m -> {n} heads")
    n_op = math.ceil(A_des / cov)
    q_head = dens * cov                       # mm/min x m2 = L/min
    K = data.get("K_factor", 80)
    p_head = (q_head / K) ** 2
    Q_spr = q_head * n_op
    pipe = data.get("pipe", {"L_m": 50, "d_mm": 80, "C": 120, "dz_m": 0})
    hf = hazen_williams_bar_per_m(Q_spr, pipe["d_mm"], pipe.get("C", 120)) * pipe["L_m"]
    p_static = 0.0981 * pipe.get("dz_m", 0)
    p_req = p_head + hf + p_static
    Q_total = Q_spr + hose
    res.steps += [f"Density {dens} mm/min over {A_des} m2 -> {n_op} operating heads",
                  f"q/head = {q_head:.1f} L/min, p_head = {p_head:.2f} bar (K{K})",
                  f"Sprinkler Q = {Q_spr:.0f} L/min + hose {hose} = {Q_total:.0f} L/min",
                  f"Friction {hf:.2f} bar + static {p_static:.2f} bar -> required {p_req:.2f} bar"]
    res.checks.append(Check("Supply pressure", p_req, data["supply_pressure_bar"], "bar"))
    if data.get("supply_flow_Lmin"):
        res.checks.append(Check("Supply flow", Q_total, data["supply_flow_Lmin"], "L/min"))
    res.outputs = {"rooms": rows, "total_heads": total_heads, "operating_heads": n_op,
                   "density_mm_min": dens, "design_area_m2": A_des, "max_spacing_m": S,
                   "max_coverage_m2": cov, "Q_sprinkler_Lmin": round(Q_spr),
                   "Q_total_Lmin": round(Q_total), "p_required_bar": round(p_req, 2)}
    return res


# ================================================================ CLI
COMMANDS = {"electrical": electrical_load_schedule, "plumbing": plumbing_sizing,
            "hvac": hvac_cooling_load, "duct": duct_sizing, "sprinkler": fire_sprinkler_layout}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Toolkit MEP calcs")
    ap.add_argument("command", choices=COMMANDS)
    ap.add_argument("--input", required=True)
    ap.add_argument("--out", required=True)
    add_name_arg(ap)
    a = ap.parse_args(argv)
    data, extra = load_input_with_assumptions(a.input)
    res = COMMANDS[a.command](data).add_assumptions(extra)
    md = res.save(Path(a.out), a.name or f"mep_{a.command}")
    print(f"{res.verdict}: {md}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
