"""Toolkit engine: loads.

Load combinations (EC EN 1990 / US ASCE 7 LRFD), load takedown by tributary
area, wind pressures (EC EN 1991-1-4 / US ASCE 7), roof/canopy uplift and a
simplified seismic equivalent lateral force base shear.

DRAFT — must be reviewed and sealed by a licensed professional engineer before
construction. All site data (wind speed, terrain/exposure, seismic parameters)
are REQUIRED inputs and never assumed.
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

RHO_AIR_KG_PER_M3 = 1.25

# EN 1991-1-4 terrain categories: (z0_m, zmin_m)
EC_TERRAIN = {"0": (0.003, 1.0), "I": (0.01, 1.0), "II": (0.05, 2.0),
              "III": (0.3, 5.0), "IV": (1.0, 10.0)}
# ASCE 7 exposure constants (SI): (alpha, zg_m)
US_EXPOSURE = {"B": (7.0, 365.76), "C": (9.5, 274.32), "D": (11.5, 213.36)}
# Kz terrain constants (alpha, zg_m) tabulated in this engine, keyed by ASCE 7 edition. Only the
# edition the constants were taken for is listed; other editions need a user Kz (no guessing).
US_KZ_TABLES = {"7-16": US_EXPOSURE}
US_WIND_BASIS = "strength-level (ASCE 7)"


def _missing(params: dict, names: list[str]) -> list[str]:
    return [n for n in names if params.get(n) is None]


def load_table(family: str) -> list[dict]:
    """Typical/placeholder load table rows for the family (plus ANY rows)."""
    check_family(family)
    return [r for r in read_csv("load_tables.csv") if r["family"] in (family, "ANY")]


# ---------------------------------------------------------------- combinations
def combinations(family: str, G: float, Q: float = 0.0, W: float = 0.0,
                 Lr: float = 0.0, E: float = 0.0, psi0_Q: float = 0.7,
                 psi2_Q: float = 0.3, psi0_W: float = 0.6) -> dict:
    """Return {"ULS": {name: value}, "SLS": {name: value}} for one load effect.

    G dead, Q imposed/live, W wind (signed, + same sense as G), Lr roof live,
    E seismic. Units are whatever the caller uses (kN, kPa, kNm) - consistent.
    EC psi factors default to Category A (dwellings) and wind values.
    """
    check_family(family)
    if family == "EC":
        uls = {
            "6.10 1.35G+1.5Q": 1.35 * G + 1.5 * Q,
            "6.10 1.35G+1.5Q+1.5psi0W": 1.35 * G + 1.5 * Q + 1.5 * psi0_W * W,
            "6.10 1.35G+1.5W+1.5psi0Q": 1.35 * G + 1.5 * W + 1.5 * psi0_Q * Q,
            "uplift 1.0G+1.5W": 1.0 * G + 1.5 * W,
            "seismic G+psi2Q+E": G + psi2_Q * Q + E,
            "seismic G+psi2Q-E": G + psi2_Q * Q - E,
        }
        sls = {
            "characteristic G+Q+psi0W": G + Q + psi0_W * W,
            "characteristic G+W+psi0Q": G + W + psi0_Q * Q,
            "quasi-permanent G+psi2Q": G + psi2_Q * Q,
        }
    else:
        uls = {
            "1.4D": 1.4 * G,
            "1.2D+1.6L+0.5Lr": 1.2 * G + 1.6 * Q + 0.5 * Lr,
            "1.2D+1.6Lr+L": 1.2 * G + 1.6 * Lr + Q,
            "1.2D+1.6Lr+0.5W": 1.2 * G + 1.6 * Lr + 0.5 * W,
            "1.2D+1.0W+L+0.5Lr": 1.2 * G + W + Q + 0.5 * Lr,
            "0.9D+1.0W": 0.9 * G + W,
            "1.2D+1.0E+L": 1.2 * G + E + Q,
            "0.9D+1.0E": 0.9 * G + E,
        }
        sls = {"D+L": G + Q, "D+0.6W": G + 0.6 * W, "D+0.75L+0.45W": G + 0.75 * Q + 0.45 * W}
    return {"ULS": uls, "SLS": sls}


def governing(values: dict) -> tuple[str, float, str, float]:
    """(name_max, max, name_min, min) of a combination dict."""
    hi = max(values, key=values.get)
    lo = min(values, key=values.get)
    return hi, values[hi], lo, values[lo]


def combinations_calc(p: dict) -> CalcResult:
    fam = check_family(p.get("family", "EC"))
    r = CalcResult("Load combinations", fam, dict(p))
    r.required_inputs = _missing(p, ["G"])
    if r.required_inputs:
        return r
    kw = {k: p[k] for k in ("Q", "W", "Lr", "E", "psi0_Q", "psi2_Q", "psi0_W") if k in p}
    combos = combinations(fam, p["G"], **kw)
    r.outputs = combos
    r.assumptions.append("EC psi defaults: Category A psi0=0.7, psi2=0.3; wind psi0=0.6 unless given."
                         if fam == "EC" else "ASCE 7 LRFD basic combinations; W and E at strength level.")
    for state, vals in combos.items():
        for n, v in vals.items():
            r.steps.append(f"{state} {n} = {v:.3f}")
    return r


# ---------------------------------------------------------------- takedown
def takedown(floors: list[dict], columns: list[dict], family: str) -> dict:
    """Accumulate column loads from roof down.

    floors: [{"name", "gk_kPa", "qk_kPa"}] ordered TOP to BOTTOM.
    columns: [{"id", "trib_area_m2", "self_weight_kN_per_floor"(opt)}].
    Returns {col_id: [{"floor", "G_kN", "Q_kN", "ULS_kN"}...], ...} cumulative
    below each floor, plus "footing" entry = last level.
    """
    check_family(family)
    out = {}
    for col in columns:
        A_m2 = col["trib_area_m2"]
        sw_kN = col.get("self_weight_kN_per_floor", 0.0)
        G_kN = Q_kN = 0.0
        rows = []
        for fl in floors:
            G_kN += fl["gk_kPa"] * A_m2 + sw_kN
            Q_kN += fl["qk_kPa"] * A_m2
            uls = combinations(family, G_kN, Q_kN)["ULS"]
            rows.append({"floor": fl["name"], "G_kN": round(G_kN, 2), "Q_kN": round(Q_kN, 2),
                         "ULS_kN": round(max(uls.values()), 2),
                         "SLS_kN": round(G_kN + Q_kN, 2)})
        out[col["id"]] = rows
    return out


def takedown_calc(p: dict) -> CalcResult:
    fam = check_family(p.get("family", "EC"))
    r = CalcResult("Load takedown by tributary area", fam, dict(p))
    r.required_inputs = _missing(p, ["floors", "columns"])
    if r.required_inputs:
        return r
    res = takedown(p["floors"], p["columns"], fam)
    r.outputs = {"columns": res,
                 "footing_loads": {c: rows[-1] for c, rows in res.items()}}
    r.assumptions += ["No live load reduction applied (conservative).",
                      "Tributary areas supplied by user; continuity effects ignored.",
                      "ULS = max of basic gravity combinations (G, Q only)."]
    for c, rows in res.items():
        last = rows[-1]
        r.steps.append(f"{c}: footing G={last['G_kN']} kN, Q={last['Q_kN']} kN, "
                       f"ULS={last['ULS_kN']} kN, SLS={last['SLS_kN']} kN")
    return r


# ---------------------------------------------------------------- wind EC
def ec_peak_velocity_pressure(vb0_m_per_s: float, z_m: float, terrain: str,
                              cdir: float = 1.0, cseason: float = 1.0,
                              co: float = 1.0, kI: float = 1.0) -> dict:
    """EN 1991-1-4 peak velocity pressure qp(z) in kPa (flat terrain default co=1)."""
    z0_m, zmin_m = EC_TERRAIN[terrain]
    vb_m_per_s = cdir * cseason * vb0_m_per_s
    kr = 0.19 * (z0_m / 0.05) ** 0.07
    z_eff_m = max(z_m, zmin_m)
    cr = kr * math.log(z_eff_m / z0_m)
    vm_m_per_s = cr * co * vb_m_per_s
    Iv = kI / (co * math.log(z_eff_m / z0_m))
    qp_Pa = (1 + 7 * Iv) * 0.5 * RHO_AIR_KG_PER_M3 * vm_m_per_s ** 2
    return {"vb_m_per_s": vb_m_per_s, "kr": kr, "cr": cr, "vm_m_per_s": vm_m_per_s,
            "Iv": Iv, "qp_kPa": qp_Pa / 1000.0}


# ---------------------------------------------------------------- wind US
def us_Kz(z_m: float, exposure: str, edition: str = "7-16") -> float:
    """ASCE 7 velocity pressure exposure coefficient Kz (z >= 4.6 m floor), constants of the
    given edition from US_KZ_TABLES."""
    if edition not in US_KZ_TABLES:
        raise ValueError(f"no Kz table for ASCE {edition} in engine (have {sorted(US_KZ_TABLES)}); "
                         "supply Kz directly")
    alpha, zg_m = US_KZ_TABLES[edition][exposure]
    z_eff_m = max(z_m, 4.6)
    return 2.01 * (z_eff_m / zg_m) ** (2.0 / alpha)


def us_velocity_pressure(V_m_per_s: float, z_m: float, exposure: str, Kzt: float = 1.0,
                         Kd: float = 0.85, Ke: float = 1.0, edition: str = "7-16",
                         Kz: float | None = None) -> dict:
    """qz = 0.613 Kz Kzt Kd Ke V^2 (Pa), returned in kPa. Kz from the edition's table unless given."""
    Kz = us_Kz(z_m, exposure, edition) if Kz is None else float(Kz)
    qz_Pa = 0.613 * Kz * Kzt * Kd * Ke * V_m_per_s ** 2
    return {"Kz": Kz, "qz_kPa": qz_Pa / 1000.0}


def wind_calc(p: dict) -> CalcResult:
    """Design wind pressures for a list of surfaces.

    EC inputs: vb0_m_per_s, z_m, terrain, cpe list via surfaces [{"name","cpe"}], cpi.
    US inputs: asce7_edition (REQUIRED, e.g. "7-16"; Kz constants are edition-specific),
    V_m_per_s, z_m, exposure, Kzt, Kd, Ke, optional Kz override, surfaces [{"name","GCp"}], GCpi.
    US pressures are strength-level (ASCE 7 ultimate wind speed), not characteristic values.
    """
    fam = check_family(p.get("family", "EC"))
    r = CalcResult("Wind pressures (hurricane)", fam, dict(p))
    if fam == "EC":
        r.required_inputs = _missing(p, ["vb0_m_per_s", "z_m", "terrain", "surfaces"])
        if r.required_inputs:
            return r
        q = ec_peak_velocity_pressure(p["vb0_m_per_s"], p["z_m"], p["terrain"],
                                      p.get("cdir", 1.0), p.get("cseason", 1.0),
                                      p.get("co", 1.0), p.get("kI", 1.0))
        qref_kPa, key, internal = q["qp_kPa"], "cpe", p.get("cpi", 0.0)
        r.assumptions += ["rho_air = 1.25 kg/m3; co, cdir, cseason, kI default 1.0 unless given.",
                          "cpe values supplied by user from EN 1991-1-4 tables."]
        r.steps += [f"vb = {q['vb_m_per_s']:.2f} m/s, kr = {q['kr']:.4f}, cr = {q['cr']:.3f}",
                    f"vm = {q['vm_m_per_s']:.2f} m/s, Iv = {q['Iv']:.3f}",
                    f"qp = (1+7Iv) 0.5 rho vm^2 = {qref_kPa:.3f} kPa"]
    else:
        r.title = f"Wind pressures (hurricane) - {US_WIND_BASIS}"
        r.required_inputs = _missing(p, ["asce7_edition", "V_m_per_s", "z_m", "exposure", "surfaces"])
        if r.required_inputs and "asce7_edition" in r.required_inputs:
            r.required_inputs[r.required_inputs.index("asce7_edition")] = (
                "asce7_edition (governing ASCE 7 edition, e.g. '7-16'; Kz table is edition-specific "
                f"- engine tabulates {sorted(US_KZ_TABLES)}, or give Kz)")
        ed = str(p.get("asce7_edition") or "")
        if ed and ed not in US_KZ_TABLES and p.get("Kz") is None:
            r.required_inputs.append(f"Kz (no Kz table for ASCE {ed} in engine; supply Kz from that edition)")
        if r.required_inputs:
            return r
        q = us_velocity_pressure(p["V_m_per_s"], p["z_m"], p["exposure"], p.get("Kzt", 1.0),
                                 p.get("Kd", 0.85), p.get("Ke", 1.0), ed, p.get("Kz"))
        qref_kPa, key, internal = q["qz_kPa"], "GCp", p.get("GCpi", 0.0)
        kz_src = "user Kz" if p.get("Kz") is not None else f"ASCE {ed} Kz table (alpha, zg in engine)"
        r.assumptions += ["Kzt=1.0, Kd=0.85, Ke=1.0 unless given.",
                          "GCp values supplied by user from ASCE 7 figures; G=1 implied.",
                          f"Kz source: {kz_src}.",
                          f"Pressures are {US_WIND_BASIS} values (ultimate design wind speed V), "
                          "NOT characteristic - use with 1.0W strength combinations / 0.6W ASD."]
        r.outputs["asce7_edition"] = ed
        r.outputs["kz_source"] = kz_src
        r.outputs["pressure_basis"] = US_WIND_BASIS
        r.steps += [f"Kz = {q['Kz']:.3f} ({kz_src})",
                    f"qz = 0.613 Kz Kzt Kd Ke V^2 = {qref_kPa:.3f} kPa"]
    pressures = {}
    for s in p["surfaces"]:
        c = s[key]
        # internal pressure taken with sign that worsens the surface
        p_kPa = qref_kPa * (c - (-abs(internal) if c >= 0 else abs(internal)))
        pressures[s["name"]] = round(p_kPa, 3)
        r.steps.append(f"{s['name']}: p = q({key}={c} - internal) = {p_kPa:.3f} kPa (+ = toward surface)")
    r.outputs.update({"q_kPa": round(qref_kPa, 4), "pressures_kPa": pressures,
                      **{k: round(v, 4) for k, v in q.items()}})
    return r


# ---------------------------------------------------------------- uplift
def uplift_calc(p: dict) -> CalcResult:
    """Net uplift on a roof/canopy: wind suction vs dead load (favourable factor).

    Inputs: family, q_kPa (from wind calc), c_net (negative = uplift; cpe or GCp net),
    area_m2, gk_kPa, anchor_capacity_kN (optional, design resistance of hold-downs).
    """
    fam = check_family(p.get("family", "EC"))
    r = CalcResult("Roof / canopy wind uplift", fam, dict(p))
    r.required_inputs = _missing(p, ["q_kPa", "c_net", "area_m2", "gk_kPa"])
    if r.required_inputs:
        return r
    gamma_G, gamma_W = (1.0, 1.5) if fam == "EC" else (0.9, 1.0)
    uplift_kN = abs(min(p["c_net"], 0.0)) * p["q_kPa"] * p["area_m2"]
    dead_kN = p["gk_kPa"] * p["area_m2"]
    net_kN = gamma_W * uplift_kN - gamma_G * dead_kN
    r.steps += [f"Uplift = |c_net| q A = {uplift_kN:.2f} kN",
                f"Dead = gk A = {dead_kN:.2f} kN",
                f"Net design uplift = {gamma_W}W - {gamma_G}G = {net_kN:.2f} kN"]
    r.assumptions.append(f"Favourable dead factor {gamma_G}, wind factor {gamma_W} ({fam}).")
    if fam == "US":
        r.assumptions.append(f"q_kPa is {US_WIND_BASIS} (from the US wind calc); 0.9D + 1.0W.")
    r.outputs = {"uplift_kN": round(uplift_kN, 3), "dead_kN": round(dead_kN, 3),
                 "net_uplift_kN": round(max(net_kN, 0.0), 3)}
    if fam == "US":
        r.outputs["wind_basis"] = US_WIND_BASIS
    r.checks.append(Check("Dead load resists uplift", gamma_W * uplift_kN, gamma_G * dead_kN, "kN"))
    if p.get("anchor_capacity_kN") is not None and net_kN > 0:
        r.checks = [Check("Hold-down capacity vs net uplift", net_kN, p["anchor_capacity_kN"], "kN")]
    return r


# ---------------------------------------------------------------- seismic
def seismic_calc(p: dict) -> CalcResult:
    """Simplified equivalent lateral force base shear.

    EC: Fb = Sd(T1) m lambda, Sd from type-1 design spectrum (ag, S, TB, TC, TD, q,
        beta=0.2), T1 = Ct H^0.75 (Ct default 0.075 RC frame), m = seismic mass kN/g input
        as W_kN (seismic weight G+psi2Q). lambda = 0.85 if T1<=2TC and >2 storeys.
    US: SDS/SD1 given, or SDS = 2/3 Fa Ss, SD1 = 2/3 Fv S1 (Fa, Fv REQUIRED inputs - the site
        coefficient tables differ between ASCE 7 editions and are not hard-coded);
        V = Cs W, Cs = SDS/(R/Ie) <= SD1/(T R/Ie) (T<=TL), >= max(0.044 SDS Ie, 0.01);
        Ta = Ct hn^x (Ct default 0.0466, x 0.9 RC moment frame, SI).
    """
    fam = check_family(p.get("family", "EC"))
    r = CalcResult("Seismic equivalent lateral force (simplified)", fam, dict(p))
    if fam == "EC":
        r.required_inputs = _missing(p, ["ag_g", "S", "TB_s", "TC_s", "TD_s", "q", "H_m", "W_kN"])
        if r.required_inputs:
            return r
        ag, S, TB, TC, TD, q = (p[k] for k in ("ag_g", "S", "TB_s", "TC_s", "TD_s", "q"))
        T1_s = p.get("T1_s") or p.get("Ct", 0.075) * p["H_m"] ** 0.75
        if T1_s <= TB:
            Sd = ag * S * (2 / 3 + T1_s / TB * (2.5 / q - 2 / 3))
        elif T1_s <= TC:
            Sd = ag * S * 2.5 / q
        elif T1_s <= TD:
            Sd = max(ag * S * 2.5 / q * TC / T1_s, 0.2 * ag)
        else:
            Sd = max(ag * S * 2.5 / q * TC * TD / T1_s ** 2, 0.2 * ag)
        lam = 0.85 if (T1_s <= 2 * TC and p.get("storeys", 3) > 2) else 1.0
        V_kN = Sd * p["W_kN"] * lam
        r.steps += [f"T1 = {T1_s:.3f} s", f"Sd(T1) = {Sd:.4f} g", f"lambda = {lam}",
                    f"Fb = Sd W lambda = {V_kN:.1f} kN"]
        r.assumptions += ["Type 1 spectrum, beta = 0.2; W = G + psi2 Q seismic weight supplied by user.",
                          "Importance factor included in ag by user."]
        r.outputs = {"T1_s": round(T1_s, 4), "Sd_g": round(Sd, 5), "lambda": lam, "V_kN": round(V_kN, 2)}
    else:
        req = []
        SDS, SD1 = p.get("SDS"), p.get("SD1")
        site = {}
        for key, S_key, F_key, label in (("SDS", "Ss", "Fa", "short-period"),
                                          ("SD1", "S1", "Fv", "1-s")):
            if p.get(key) is not None:
                continue
            if p.get(S_key) is None:
                req.append(f"{key} or {S_key} (mapped {label} spectral acceleration, g)")
            if p.get(F_key) is None:
                req.append(f"{F_key} ({label} site coefficient for the site class and {S_key}, from the "
                           "governing ASCE 7 edition's table - edition-specific, not hard-coded)")
            if p.get(S_key) is not None and p.get(F_key) is not None:
                S_map, F = float(p[S_key]), float(p[F_key])
                site[key] = 2.0 / 3.0 * F * S_map
                r.steps.append(f"S_M = {F_key} {S_key} = {F} x {S_map} = {F * S_map:.4f} g; "
                               f"{key} = 2/3 S_M = {site[key]:.4f} g")
        SDS = SDS if SDS is not None else site.get("SDS")
        SD1 = SD1 if SD1 is not None else site.get("SD1")
        r.required_inputs = req + _missing(p, ["R", "Ie", "hn_m", "W_kN", "TL_s"])
        if site:
            r.assumptions.append("SDS = 2/3 Fa Ss and SD1 = 2/3 Fv S1 (design = 2/3 of MCE_R site-adjusted "
                                 "values; clause to be verified). Fa/Fv are user inputs.")
            r.outputs.update({k: round(v, 5) for k, v in site.items()})
        if r.required_inputs:
            return r
        R, Ie = p["R"], p["Ie"]
        T_s = p.get("T_s") or p.get("Ct", 0.0466) * p["hn_m"] ** p.get("x", 0.9)
        Cs = SDS / (R / Ie)
        if T_s <= p["TL_s"]:
            Cs = min(Cs, SD1 / (T_s * R / Ie))
        else:
            Cs = min(Cs, SD1 * p["TL_s"] / (T_s ** 2 * R / Ie))
        Cs = max(Cs, 0.044 * SDS * Ie, 0.01)
        V_kN = Cs * p["W_kN"]
        r.steps += [f"Ta = {T_s:.3f} s", f"Cs = {Cs:.4f}", f"V = Cs W = {V_kN:.1f} kN"]
        r.assumptions += ["Ct/x default RC moment frame (SI) unless given; Cu upper limit not applied.",
                          "S1>=0.6g minimum Cs provision not checked."]
        r.outputs.update({"SDS": round(SDS, 5), "SD1": round(SD1, 5), "T_s": round(T_s, 4),
                          "Cs": round(Cs, 5), "V_kN": round(V_kN, 2)})
    return r


# ---------------------------------------------------------------- CLI
COMMANDS = {"combinations": combinations_calc, "takedown": takedown_calc,
            "wind": wind_calc, "uplift": uplift_calc, "seismic": seismic_calc}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Toolkit loads")
    ap.add_argument("command", choices=sorted(COMMANDS))
    ap.add_argument("--input", required=True)
    ap.add_argument("--out", required=True)
    add_name_arg(ap)
    a = ap.parse_args(argv)
    params, extra = load_input_with_assumptions(a.input)
    res = COMMANDS[a.command](params).add_assumptions(extra)
    md = res.save(Path(a.out), a.name or f"loads_{a.command}")
    print(f"{res.verdict}: {md}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
