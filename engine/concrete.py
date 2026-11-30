"""Toolkit engine: reinforced concrete design (EC2 / ACI 318).

DRAFT — must be reviewed and sealed by a licensed professional engineer before construction.

Scope: beam flexure + shear (rectangular / T), column axial + uniaxial bending
(own strain-compatibility interaction) with slenderness flag, one-way and two-way
slabs (coefficient method) with span/depth deflection check, swimming-pool shell
(cantilever wall, floor uplift / flotation), cover by exposure class and crack
control (EC2 crack width, ACI bar spacing).

Units: mm, N, MPa internally for sections; kN, kNm, m for actions.
Clause references are left UNVERIFIED unless noted.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.common import (UNVERIFIED, CalcResult, Check, add_name_arg, check_family,  # noqa: E402
                           load_input_with_assumptions)

ES_MPA = 200000.0
GAMMA_W_KN_PER_M3 = 9.81

# EC2 Table 4.4N minimum durability cover cmin,dur [mm] for structural class S4.
EC_CMIN_DUR_S4_MM = {"X0": 10, "XC1": 15, "XC2": 25, "XC3": 25, "XC4": 30,
                     "XD1": 35, "XD2": 40, "XD3": 45, "XS1": 35, "XS2": 40, "XS3": 45}
# ACI 318 specified cover [mm] (cast-in-place, nonprestressed) by condition.
US_COVER_MM = {"cast_against_earth": 75, "weather_bar_ge_19": 50, "weather_bar_le_16": 40,
               "interior_beam_column": 40, "interior_slab_wall": 20}
# Marine exposures (informational: drives assumptions / crack limit defaults).
MARINE_CLASSES = {"XS1", "XS2", "XS3", "C2", "cast_against_earth"}
# ACI 318 durability exposure classes (categories F freeze-thaw, S sulfate, W water contact,
# C corrosion). They set concrete MIX requirements (max w/cm, min f'c, cement type, air,
# chloride limit) - not cover. Values are NOT tabulated here (clause to be verified).
ACI_EXPOSURE_CLASSES = {"F0", "F1", "F2", "F3", "S0", "S1", "S2", "S3", "W0", "W1", "W2",
                        "C0", "C1", "C2"}
ACI_DURABILITY_NOTE = ("durability requirements (max w/cm, min f'c, cementitious type, air, chloride "
                       "limits) for these classes to be verified against ACI 318 - " + UNVERIFIED)


# --------------------------------------------------------------------------- helpers
def _missing(params: dict, names: list[str]) -> list[str]:
    """Names of required inputs that are absent or None."""
    return [n for n in names if params.get(n) is None]


def bar_area_mm2(dia_mm: float) -> float:
    return math.pi * dia_mm ** 2 / 4.0


def nominal_cover(family: str, exposure: str | None, cover_override_mm: float | None = None,
                  dcdev_mm: float = 10.0) -> tuple[float | None, list[str]]:
    """Nominal cover [mm] from exposure class. Returns (cover_mm, notes).

    EC: c_nom = max(cmin,dur(S4), 10) + dc_dev. US: ACI condition key -> specified cover.
    An explicit cover_override_mm wins (must still be >= table value, else noted).
    """
    notes = []
    check_family(family)
    if exposure is None:
        return cover_override_mm, ["exposure class not given; cover not verified"]
    if family == "EC":
        cmin = EC_CMIN_DUR_S4_MM.get(exposure)
        if cmin is None:
            raise ValueError(f"unknown EC exposure class {exposure!r}")
        table_mm = max(cmin, 10) + dcdev_mm
        notes.append(f"EC cover: cmin,dur={cmin} mm (structural class S4) + dc_dev={dcdev_mm} mm "
                     f"-> c_nom={table_mm} mm; bond cmin,b (= bar dia) must also be met")
    else:
        table_mm = US_COVER_MM.get(exposure)
        if table_mm is None and str(exposure).upper() in ACI_EXPOSURE_CLASSES:
            raise ValueError(
                f"{exposure!r} is an ACI 318 DURABILITY exposure class (F/S/W/C categories): it governs "
                "the concrete mix (max w/cm, min f'c), not the cover. Give it as "
                f"'durability_exposure': [{str(exposure).upper()!r}, ...] and give 'exposure' as the "
                f"COVER condition, one of {list(US_COVER_MM)} (optionally with cover_mm override).")
        if table_mm is None:
            raise ValueError(f"unknown US cover condition {exposure!r}; use one of {list(US_COVER_MM)} "
                             "(ACI durability classes C0-C2/F0-F3/S0-S3/W0-W2 go in "
                             "'durability_exposure')")
        notes.append(f"ACI specified cover for '{exposure}' = {table_mm} mm")
    if cover_override_mm is not None:
        if cover_override_mm < table_mm:
            notes.append(f"WARNING: given cover {cover_override_mm} mm < table {table_mm} mm")
        return cover_override_mm, notes
    return float(table_mm), notes


def record_durability(res: CalcResult, family: str, p: dict) -> None:
    """US: record ACI durability exposure classes (separate from the cover condition).

    p['durability_exposure']: list (or one string) of ACI classes, e.g. ['F0', 'S1', 'W1', 'C2'].
    The mix limits are not tabulated; optional user values fc_min_durability_MPa and
    w_cm_max (+ w_cm) are checked if given. EC: the X-class in 'exposure' covers durability.
    """
    raw = p.get("durability_exposure")
    if raw is None:
        if family == "US":
            res.assumptions.append("ACI durability exposure classes (durability_exposure) not given; "
                                   "concrete mix durability not verified")
        return
    if family == "EC":
        raise ValueError("durability_exposure is for the US family (ACI classes); for EC give the "
                         "XC/XD/XS class in 'exposure'")
    classes = [str(c).upper() for c in ([raw] if isinstance(raw, str) else raw)]
    bad = [c for c in classes if c not in ACI_EXPOSURE_CLASSES]
    if bad:
        raise ValueError(f"unknown ACI durability exposure class(es) {bad}; use {sorted(ACI_EXPOSURE_CLASSES)}")
    res.outputs["durability_exposure"] = classes
    res.assumptions.append(f"ACI durability exposure {', '.join(classes)} recorded (separate from cover "
                           f"condition '{p.get('exposure')}'): {ACI_DURABILITY_NOTE}")
    if p.get("fc_min_durability_MPa") is not None and p.get("fc_MPa") is not None:
        res.checks.append(Check("Durability f'c,min / f'c", float(p["fc_min_durability_MPa"]),
                                float(p["fc_MPa"]), "MPa"))
    if p.get("w_cm_max") is not None:
        if p.get("w_cm") is None:
            res.required_inputs.append("w_cm (specified water/cementitious ratio, for durability check)")
        else:
            res.checks.append(Check("Durability w/cm / w/cm,max", float(p["w_cm"]),
                                    float(p["w_cm_max"]), "-"))
    if p.get("fc_min_durability_MPa") is None:
        res.assumptions.append("min f'c / max w/cm for the durability classes not supplied "
                               "(fc_min_durability_MPa, w_cm_max) - not checked")


# --------------------------------------------------------------------------- crack control
def ec_crack_width_mm(As_mm2: float, b_mm: float, h_mm: float, d_mm: float, x_mm: float,
                      sigma_s_MPa: float, cover_mm: float, bar_dia_mm: float, fct_eff_MPa: float,
                      kt: float = 0.4) -> float:
    """EC2 7.3.4 crack width wk = sr,max (esm - ecm), k1=0.8, k2=0.5, k3=3.4, k4=0.425."""
    hc_eff_mm = min(2.5 * (h_mm - d_mm), (h_mm - x_mm) / 3.0, h_mm / 2.0)
    rho_eff = As_mm2 / (b_mm * hc_eff_mm)
    alpha_e = ES_MPA / ec_Ecm_MPa_from_fct(fct_eff_MPa)
    diff = (sigma_s_MPa - kt * fct_eff_MPa / rho_eff * (1 + alpha_e * rho_eff)) / ES_MPA
    diff = max(diff, 0.6 * sigma_s_MPa / ES_MPA)
    sr_max_mm = 3.4 * cover_mm + 0.8 * 0.5 * 0.425 * bar_dia_mm / rho_eff
    return sr_max_mm * diff


def ec_fctm_MPa(fck_MPa: float) -> float:
    """EC2 Table 3.1 mean tensile strength (fck <= 50)."""
    return 0.30 * fck_MPa ** (2.0 / 3.0)


def ec_Ecm_MPa(fck_MPa: float) -> float:
    """EC2 Table 3.1 secant modulus, quartzite aggregate."""
    return 22000.0 * ((fck_MPa + 8.0) / 10.0) ** 0.3


def ec_Ecm_MPa_from_fct(fct_MPa: float) -> float:
    fck_MPa = (fct_MPa / 0.30) ** 1.5
    return ec_Ecm_MPa(fck_MPa)


def elastic_cracked_x_mm(As_mm2: float, b_mm: float, d_mm: float, alpha_e: float) -> float:
    """Neutral axis of cracked transformed section (singly reinforced)."""
    rho = As_mm2 / (b_mm * d_mm)
    return d_mm * (-alpha_e * rho + math.sqrt((alpha_e * rho) ** 2 + 2 * alpha_e * rho))


def sls_steel_stress_MPa(M_kNm: float, As_mm2: float, b_mm: float, d_mm: float,
                         alpha_e: float) -> tuple[float, float]:
    """Steel stress under service moment, cracked elastic section. Returns (sigma_s, x)."""
    x_mm = elastic_cracked_x_mm(As_mm2, b_mm, d_mm, alpha_e)
    z_mm = d_mm - x_mm / 3.0
    return M_kNm * 1e6 / (As_mm2 * z_mm), x_mm


def aci_max_bar_spacing_mm(fs_MPa: float, cc_mm: float) -> float:
    """ACI 318 flexural crack control max spacing: min(380(280/fs) - 2.5cc, 300(280/fs))."""
    return min(380.0 * (280.0 / fs_MPa) - 2.5 * cc_mm, 300.0 * (280.0 / fs_MPa))


def crack_control(res: CalcResult, family: str, Ms_kNm: float | None, As_mm2: float,
                  b_mm: float, h_mm: float, d_mm: float, fc_MPa: float, fy_MPa: float,
                  cover_mm: float, bar_dia_mm: float, spacing_mm: float | None,
                  wk_limit_mm: float) -> None:
    """Add SLS crack check: EC crack width or ACI bar spacing."""
    if family == "EC":
        if Ms_kNm is None:
            res.required_inputs.append("M_sls_kNm (quasi-permanent service moment for crack width)")
            return
        alpha_e = ES_MPA / ec_Ecm_MPa(fc_MPa)
        sigma_s, x_mm = sls_steel_stress_MPa(Ms_kNm, As_mm2, b_mm, d_mm, alpha_e)
        wk = ec_crack_width_mm(As_mm2, b_mm, h_mm, d_mm, x_mm, sigma_s, cover_mm, bar_dia_mm,
                               ec_fctm_MPa(fc_MPa))
        res.steps.append(f"SLS: sigma_s={sigma_s:.0f} MPa, x={x_mm:.0f} mm, wk={wk:.3f} mm")
        res.checks.append(Check("Crack width wk", round(wk, 4), wk_limit_mm, "mm"))
        res.outputs["wk_mm"] = round(wk, 3)
    else:
        if spacing_mm is None:
            res.required_inputs.append("bar_spacing_mm (for ACI crack-control spacing check)")
            return
        fs_MPa = 2.0 / 3.0 * fy_MPa
        cc_mm = cover_mm
        smax = aci_max_bar_spacing_mm(fs_MPa, cc_mm)
        res.steps.append(f"ACI crack control: fs=2/3 fy={fs_MPa:.0f} MPa, cc={cc_mm:.0f} mm, "
                         f"s_max={smax:.0f} mm")
        res.checks.append(Check("Bar spacing (crack control)", spacing_mm, smax, "mm"))
        res.outputs["s_max_mm"] = round(smax, 0)


# --------------------------------------------------------------------------- flexure
def aci_beta1(fc_MPa: float) -> float:
    """ACI 318 stress-block factor beta1."""
    if fc_MPa <= 28.0:
        return 0.85
    return max(0.65, 0.85 - 0.05 * (fc_MPa - 28.0) / 7.0)


def aci_phi_flexure(eps_t: float, fy_MPa: float) -> float:
    """ACI 318 strength reduction factor (tied/other) by net tensile strain."""
    eps_y = fy_MPa / ES_MPA
    if eps_t >= eps_y + 0.003:
        return 0.90
    if eps_t <= eps_y:
        return 0.65
    return 0.65 + 0.25 * (eps_t - eps_y) / 0.003


def ec_flexure_As_req_mm2(M_kNm: float, b_mm: float, d_mm: float, fck_MPa: float,
                          fyk_MPa: float) -> dict:
    """EC2 rectangular block (Mosley & Bungey design form): K, z, As,req; singly reinforced."""
    K = M_kNm * 1e6 / (b_mm * d_mm ** 2 * fck_MPa)
    K_lim = 0.167
    z_mm = d_mm * min(0.5 + math.sqrt(max(0.25 - K / 1.134, 0.0)), 0.95)
    As = M_kNm * 1e6 / (0.87 * fyk_MPa * z_mm)
    return {"K": K, "K_lim": K_lim, "z_mm": z_mm, "As_req_mm2": As}


def ec_flexure_MRd_kNm(As_mm2: float, b_mm: float, d_mm: float, fck_MPa: float,
                       fyk_MPa: float, bw_mm: float | None = None, hf_mm: float | None = None) -> dict:
    """EC2 moment resistance (0.8x block, 0.567fck, 0.87fyk); T-beam if flange given."""
    T_s = 0.87 * fyk_MPa * As_mm2
    x_mm = T_s / (0.4536 * fck_MPa * b_mm)
    if hf_mm is not None and bw_mm is not None and 0.8 * x_mm > hf_mm:
        Cf = 0.567 * fck_MPa * (b_mm - bw_mm) * hf_mm
        x_mm = (T_s - Cf) / (0.4536 * fck_MPa * bw_mm)
        Cw = 0.4536 * fck_MPa * bw_mm * x_mm
        M = Cf * (d_mm - hf_mm / 2) + Cw * (d_mm - 0.4 * x_mm)
    else:
        M = T_s * (d_mm - 0.4 * x_mm)
    return {"x_mm": x_mm, "MRd_kNm": M / 1e6, "x_over_d": x_mm / d_mm}


def aci_flexure_phiMn_kNm(As_mm2: float, b_mm: float, d_mm: float, fc_MPa: float, fy_MPa: float,
                          bw_mm: float | None = None, hf_mm: float | None = None) -> dict:
    """ACI 318 phiMn (Whitney block 0.85fc', a = beta1 c); T-beam if flange given."""
    T = As_mm2 * fy_MPa
    a_mm = T / (0.85 * fc_MPa * b_mm)
    if hf_mm is not None and bw_mm is not None and a_mm > hf_mm:
        Cf = 0.85 * fc_MPa * (b_mm - bw_mm) * hf_mm
        a_mm = (T - Cf) / (0.85 * fc_MPa * bw_mm)
        Mn = Cf * (d_mm - hf_mm / 2) + (T - Cf) * (d_mm - a_mm / 2)
    else:
        Mn = T * (d_mm - a_mm / 2)
    c_mm = a_mm / aci_beta1(fc_MPa)
    eps_t = 0.003 * (d_mm - c_mm) / c_mm
    phi = aci_phi_flexure(eps_t, fy_MPa)
    return {"a_mm": a_mm, "c_mm": c_mm, "eps_t": eps_t, "phi": phi,
            "Mn_kNm": Mn / 1e6, "phiMn_kNm": phi * Mn / 1e6}


# --------------------------------------------------------------------------- shear
def ec_shear(V_kN: float, bw_mm: float, d_mm: float, fck_MPa: float, As_mm2: float,
             fywk_MPa: float, Asw_mm2: float | None, s_mm: float | None,
             cot_theta: float = 2.5) -> dict:
    """EC2 6.2.2 / 6.2.3: VRd,c, VRd,s (vertical links, z=0.9d), VRd,max."""
    k = min(1.0 + math.sqrt(200.0 / d_mm), 2.0)
    rho_l = min(As_mm2 / (bw_mm * d_mm), 0.02)
    v_min = 0.035 * k ** 1.5 * math.sqrt(fck_MPa)
    v_rdc = max(0.12 * k * (100.0 * rho_l * fck_MPa) ** (1.0 / 3.0), v_min)
    VRdc_kN = v_rdc * bw_mm * d_mm / 1e3
    z_mm = 0.9 * d_mm
    nu1 = 0.6 * (1.0 - fck_MPa / 250.0)
    fcd = fck_MPa / 1.5
    tan_theta = 1.0 / cot_theta
    VRdmax_kN = bw_mm * z_mm * nu1 * fcd / (cot_theta + tan_theta) / 1e3
    out = {"k": k, "VRdc_kN": VRdc_kN, "VRdmax_kN": VRdmax_kN}
    if Asw_mm2 and s_mm:
        out["VRds_kN"] = Asw_mm2 / s_mm * z_mm * (fywk_MPa / 1.15) * cot_theta / 1e3
    out["Asw_s_req_mm2_per_mm"] = max(V_kN * 1e3, 0.0) / (z_mm * fywk_MPa / 1.15 * cot_theta)
    return out


def aci_shear(V_kN: float, bw_mm: float, d_mm: float, fc_MPa: float, fyt_MPa: float,
              Av_mm2: float | None, s_mm: float | None, lam: float = 1.0) -> dict:
    """ACI 318 simplified: Vc = 0.17 lambda sqrt(fc') bw d; Vs = Av fyt d / s; phi = 0.75."""
    Vc_kN = 0.17 * lam * math.sqrt(fc_MPa) * bw_mm * d_mm / 1e3
    Vs_kN = Av_mm2 * fyt_MPa * d_mm / s_mm / 1e3 if Av_mm2 and s_mm else 0.0
    Vs_max_kN = 0.66 * math.sqrt(fc_MPa) * bw_mm * d_mm / 1e3
    phi = 0.75
    return {"Vc_kN": Vc_kN, "Vs_kN": min(Vs_kN, Vs_max_kN), "Vs_max_kN": Vs_max_kN, "phi": phi,
            "phiVn_kN": phi * (Vc_kN + min(Vs_kN, Vs_max_kN))}


# --------------------------------------------------------------------------- beam
BEAM_REQUIRED = ["family", "b_mm", "h_mm", "fc_MPa", "fy_MPa", "M_Ed_kNm", "V_Ed_kN",
                 "bar_dia_mm", "n_bars", "exposure"]


def design_beam(p: dict) -> CalcResult:
    """Beam flexure + shear + cover + crack control. Moments/shears are factored (ULS)."""
    family = check_family(p.get("family", "EC"))
    res = CalcResult("RC beam design", family, dict(p))
    res.required_inputs += _missing(p, BEAM_REQUIRED)
    if res.required_inputs:
        return res
    b_mm, h_mm = float(p["b_mm"]), float(p["h_mm"])
    bw_mm = float(p.get("bw_mm") or b_mm)
    hf_mm = p.get("hf_mm")
    fc, fy = float(p["fc_MPa"]), float(p["fy_MPa"])
    fyw = float(p.get("fyw_MPa") or fy)
    link_mm = float(p.get("link_dia_mm", 10))
    cover_mm, notes = nominal_cover(family, p["exposure"], p.get("cover_mm"))
    res.assumptions += notes
    record_durability(res, family, p)
    res.assumptions.append("Actions M_Ed_kNm / V_Ed_kN are factored ULS values supplied by user")
    d_mm = h_mm - cover_mm - link_mm - p["bar_dia_mm"] / 2.0
    As_mm2 = p["n_bars"] * bar_area_mm2(p["bar_dia_mm"])
    res.steps.append(f"d = h - c - phi_link - phi/2 = {d_mm:.0f} mm; As,prov = {As_mm2:.0f} mm2")
    tee = hf_mm is not None and bw_mm < b_mm
    if family == "EC":
        req = ec_flexure_As_req_mm2(p["M_Ed_kNm"], b_mm, d_mm, fc, fy)
        res.steps.append(f"K = {req['K']:.3f} (K' = 0.167), z = {req['z_mm']:.0f} mm, "
                         f"As,req = {req['As_req_mm2']:.0f} mm2")
        if req["K"] > req["K_lim"]:
            res.assumptions.append("K > K': compression steel required - not designed here")
        cap = ec_flexure_MRd_kNm(As_mm2, b_mm, d_mm, fc, fy, bw_mm if tee else None, hf_mm)
        res.steps.append(f"x = {cap['x_mm']:.0f} mm, x/d = {cap['x_over_d']:.2f}, "
                         f"M_Rd = {cap['MRd_kNm']:.1f} kNm")
        res.checks.append(Check("Flexure M_Ed / M_Rd", p["M_Ed_kNm"], cap["MRd_kNm"], "kNm"))
        res.checks.append(Check("Ductility x/d", cap["x_over_d"], 0.45, "-"))
        As_min = max(0.26 * ec_fctm_MPa(fc) / fy * bw_mm * d_mm, 0.0013 * bw_mm * d_mm)
        res.checks.append(Check("As,min / As,prov", As_min, As_mm2, "mm2"))
        sh = ec_shear(p["V_Ed_kN"], bw_mm, d_mm, fc, As_mm2, fyw, p.get("Asw_mm2"), p.get("s_mm"))
        res.steps.append(f"V_Rd,c = {sh['VRdc_kN']:.1f} kN, V_Rd,max = {sh['VRdmax_kN']:.1f} kN "
                         f"(cot theta = 2.5), Asw/s,req = {sh['Asw_s_req_mm2_per_mm']:.3f} mm2/mm")
        res.checks.append(Check("Shear V_Ed / V_Rd,max", p["V_Ed_kN"], sh["VRdmax_kN"], "kN"))
        if p["V_Ed_kN"] > sh["VRdc_kN"]:
            if "VRds_kN" in sh:
                res.checks.append(Check("Shear V_Ed / V_Rd,s", p["V_Ed_kN"], sh["VRds_kN"], "kN"))
            else:
                res.required_inputs.append("Asw_mm2 and s_mm (links needed: V_Ed > V_Rd,c)")
        res.outputs.update(As_req_mm2=round(req["As_req_mm2"]), MRd_kNm=round(cap["MRd_kNm"], 1),
                           **{k: round(v, 3) for k, v in sh.items()})
    else:
        cap = aci_flexure_phiMn_kNm(As_mm2, b_mm, d_mm, fc, fy, bw_mm if tee else None, hf_mm)
        res.steps.append(f"a = {cap['a_mm']:.0f} mm, c = {cap['c_mm']:.0f} mm, eps_t = "
                         f"{cap['eps_t']:.4f}, phi = {cap['phi']:.2f}, phiMn = {cap['phiMn_kNm']:.1f} kNm")
        res.checks.append(Check("Flexure Mu / phiMn", p["M_Ed_kNm"], cap["phiMn_kNm"], "kNm"))
        res.checks.append(Check("Tension-controlled 0.005 / eps_t", 0.005, cap["eps_t"], "-"))
        As_min = max(0.25 * math.sqrt(fc) / fy, 1.4 / fy) * bw_mm * d_mm
        res.checks.append(Check("As,min / As,prov", As_min, As_mm2, "mm2"))
        sh = aci_shear(p["V_Ed_kN"], bw_mm, d_mm, fc, fyw, p.get("Asw_mm2"), p.get("s_mm"),
                       float(p.get("lambda", 1.0)))
        res.steps.append(f"Vc = {sh['Vc_kN']:.1f} kN, Vs = {sh['Vs_kN']:.1f} kN, "
                         f"phiVn = {sh['phiVn_kN']:.1f} kN")
        res.checks.append(Check("Shear Vu / phiVn", p["V_Ed_kN"], sh["phiVn_kN"], "kN"))
        if p["V_Ed_kN"] > 0.5 * sh["phi"] * sh["Vc_kN"] and not p.get("Asw_mm2"):
            res.required_inputs.append("Asw_mm2 and s_mm (minimum shear reinforcement required)")
        res.outputs.update(phiMn_kNm=round(cap["phiMn_kNm"], 1), **{k: round(v, 3) for k, v in sh.items()})
    crack_control(res, family, p.get("M_sls_kNm"), As_mm2, bw_mm, h_mm, d_mm, fc, fy,
                  cover_mm + link_mm, p["bar_dia_mm"], p.get("bar_spacing_mm"),
                  float(p.get("wk_limit_mm", 0.3)))
    res.outputs.update(d_mm=round(d_mm), cover_mm=cover_mm, As_prov_mm2=round(As_mm2))
    return res


# --------------------------------------------------------------------------- column
def _column_point(family: str, c_mm: float, b_mm: float, h_mm: float, layers: list[tuple[float, float]],
                  fc: float, fy: float) -> tuple[float, float, float]:
    """Strain compatibility for neutral axis depth c from compression face.

    layers: list of (depth_mm, As_mm2). Returns (N_kN, M_kNm about centroid, eps_t extreme).
    EC: 0.8x block at 0.567fck, steel fyk/1.15, ecu=0.0035. US: 0.85fc' beta1 c, fy, ecu=0.003.
    """
    if family == "EC":
        ecu, lam, eta_fc, fs_lim = 0.0035, 0.8, 0.567 * fc, fy / 1.15
    else:
        ecu, lam, eta_fc, fs_lim = 0.003, aci_beta1(fc), 0.85 * fc, fy
    a_mm = min(lam * c_mm, h_mm)
    Cc = eta_fc * b_mm * a_mm
    N = Cc
    M = Cc * (h_mm / 2 - a_mm / 2)
    eps_t = 0.0
    for depth, As in layers:
        eps = ecu * (c_mm - depth) / c_mm
        fs = max(-fs_lim, min(fs_lim, eps * ES_MPA))
        if depth <= a_mm:
            fs -= eta_fc   # displaced concrete
        N += fs * As
        M += fs * As * (h_mm / 2 - depth)
        eps_t = min(eps_t, eps)
    return N / 1e3, M / 1e6, -eps_t


def column_interaction(family: str, b_mm: float, h_mm: float, layers: list[tuple[float, float]],
                       fc: float, fy: float, n_pts: int = 200) -> list[dict]:
    """Design interaction curve points (N_kN, M_kNm). US values include phi and 0.80 cap (tied)."""
    pts = []
    As_tot = sum(a for _, a in layers)
    if family == "EC":
        N0 = (0.567 * fc * (b_mm * h_mm - As_tot) + min(fy / 1.15, 0.002 * ES_MPA) * As_tot) / 1e3
    else:
        N0 = 0.80 * 0.65 * (0.85 * fc * (b_mm * h_mm - As_tot) + fy * As_tot) / 1e3
    d_max = max(dp for dp, _ in layers)
    for i in range(1, n_pts + 1):
        c_mm = 0.02 * h_mm + (3.0 * h_mm) * i / n_pts
        N, M, eps_t = _column_point(family, c_mm, b_mm, h_mm, layers, fc, fy)
        if family == "US":
            eps_t_d = 0.003 * (d_max - c_mm) / c_mm
            phi = aci_phi_flexure(eps_t_d, fy)
            N, M = phi * N, phi * M
        pts.append({"c_mm": c_mm, "N_kN": min(N, N0), "M_kNm": M})
    return pts


def column_M_capacity_kNm(pts: list[dict], N_kN: float) -> float | None:
    """Interpolate moment capacity at axial load N on the curve (compression +)."""
    pts = sorted(pts, key=lambda q: q["N_kN"])
    best = None
    for p1, p2 in zip(pts, pts[1:]):
        if p1["N_kN"] <= N_kN <= p2["N_kN"] and p2["N_kN"] > p1["N_kN"]:
            t = (N_kN - p1["N_kN"]) / (p2["N_kN"] - p1["N_kN"])
            m = p1["M_kNm"] + t * (p2["M_kNm"] - p1["M_kNm"])
            best = m if best is None else max(best, m)
    return best


COLUMN_REQUIRED = ["family", "b_mm", "h_mm", "fc_MPa", "fy_MPa", "N_Ed_kN", "M_Ed_kNm",
                   "bar_dia_mm", "n_bars_per_face", "exposure"]


def aci_moment_magnifier_nonsway(Pu_kN: float, M2_kNm: float, b_mm: float, h_mm: float,
                                 l0_mm: float, Ec_MPa: float, beta_dns: float,
                                 Cm: float = 1.0) -> dict:
    """ACI 318 moment magnification, non-sway column (clause to be verified).

    EI_eff = 0.4 Ec Ig / (1 + beta_dns); Pc = pi^2 EI_eff / (k lu)^2;
    delta_ns = Cm / (1 - Pu / (0.75 Pc)) >= 1.0; M2,min = Pu (15 + 0.03 h) [mm];
    Mc = delta_ns max(M2, M2,min). l0_mm = k lu. delta_ns = inf if Pu >= 0.75 Pc (unstable).
    """
    Ig = b_mm * h_mm ** 3 / 12.0
    EI = 0.4 * Ec_MPa * Ig / (1.0 + beta_dns)              # N mm2
    Pc_kN = math.pi ** 2 * EI / l0_mm ** 2 / 1e3
    M2min = Pu_kN * (15.0 + 0.03 * h_mm) / 1e3
    M2 = max(abs(M2_kNm), M2min)
    if Pu_kN >= 0.75 * Pc_kN:
        delta = float("inf")
    else:
        delta = max(Cm / (1.0 - Pu_kN / (0.75 * Pc_kN)), 1.0)
    return {"Ig_mm4": Ig, "EI_eff_Nmm2": EI, "Pc_kN": Pc_kN, "delta_ns": delta,
            "M2_min_kNm": M2min, "M2_kNm": M2, "Mc_kNm": delta * M2}


def ec_nominal_curvature(N_kN: float, M0_kNm: float, b_mm: float, h_mm: float, d_mm: float,
                         As_tot_mm2: float, fck_MPa: float, fyk_MPa: float, l0_mm: float,
                         lam: float, phi_ef: float, c: float = 10.0) -> dict:
    """EC2 nominal curvature method, simplified (clause to be verified).

    1/r0 = eps_yd / (0.45 d); Kr = (nu - n)/(nu - n_bal) <= 1, nu = 1 + omega, n_bal = 0.4;
    K_phi = 1 + beta phi_ef >= 1, beta = 0.35 + fck/200 - lambda/150; 1/r = Kr K_phi / r0;
    e2 = (1/r) l0^2 / c (c = 10 ~ pi^2, constant section); M2 = N e2;
    M_Ed = max(M0, N e0) + M2 with e0 = max(h/30, 20 mm). fcd = 0.85 fck / 1.5 (alpha_cc 0.85,
    consistent with the 0.567 fck stress block used in this module).
    """
    fyd = fyk_MPa / 1.15
    eps_yd = fyd / ES_MPA
    inv_r0 = eps_yd / (0.45 * d_mm)
    fcd = 0.85 * fck_MPa / 1.5
    Ac = b_mm * h_mm
    n = N_kN * 1e3 / (Ac * fcd)
    omega = As_tot_mm2 * fyd / (Ac * fcd)
    nu = 1.0 + omega
    Kr = max(min((nu - n) / (nu - 0.4), 1.0), 0.0)
    beta = 0.35 + fck_MPa / 200.0 - lam / 150.0
    Kphi = max(1.0 + beta * phi_ef, 1.0)
    inv_r = Kr * Kphi * inv_r0
    e2_mm = inv_r * l0_mm ** 2 / c
    M2 = N_kN * e2_mm / 1e3
    e0_mm = max(h_mm / 30.0, 20.0)
    M0 = max(abs(M0_kNm), N_kN * e0_mm / 1e3)
    return {"n": n, "omega": omega, "Kr": Kr, "beta": beta, "Kphi": Kphi, "inv_r0_per_mm": inv_r0,
            "inv_r_per_mm": inv_r, "e2_mm": e2_mm, "M2_kNm": M2, "e0_mm": e0_mm, "M0_kNm": M0,
            "M_Ed2_kNm": M0 + M2}


def design_column(p: dict) -> CalcResult:
    """Rectangular column, bars on two faces, uniaxial bending, slenderness and second order.

    Effective length: l0_m (= k lu), or k and lu_m. Slender columns: ACI moment magnifier for
    non-sway (braced) columns, inputs Cm (default 1.0), beta_dns (required), Ec_MPa (default
    4700 sqrt(fc')); EC2 nominal curvature (simplified), input phi_ef (required), c (default 10).
    US sway columns need a second-order analysis: give M_second_order_kNm (e.g. P-Delta run).
    """
    family = check_family(p.get("family", "EC"))
    res = CalcResult("RC column design", family, dict(p))
    res.required_inputs += _missing(p, COLUMN_REQUIRED)
    if p.get("l0_m") is None and p.get("k") is not None and p.get("lu_m") is not None:
        p = {**p, "l0_m": float(p["k"]) * float(p["lu_m"])}
        res.steps.append(f"l0 = k lu = {p['k']} x {p['lu_m']} = {p['l0_m']:.3f} m")
    if p.get("l0_m") is None:
        res.required_inputs.append("l0_m")
        res.assumptions.append("l0_m (effective length k lu) may also be given as k and lu_m")
    if res.required_inputs:
        return res
    b, h = float(p["b_mm"]), float(p["h_mm"])
    fc, fy = float(p["fc_MPa"]), float(p["fy_MPa"])
    link = float(p.get("link_dia_mm", 10))
    cover, notes = nominal_cover(family, p["exposure"], p.get("cover_mm"))
    res.assumptions += notes
    record_durability(res, family, p)
    res.assumptions += ["Bars equally on the two faces perpendicular to bending; side bars ignored",
                        "Second-order effects: computed only for slender columns (ACI non-sway moment "
                        "magnifier / EC2 nominal curvature, simplified); US sway columns need a "
                        "second-order analysis",
                        "N_Ed_kN / M_Ed_kNm are factored ULS; M_Ed includes min. eccentricity by user"]
    d1 = cover + link + p["bar_dia_mm"] / 2
    As_face = p["n_bars_per_face"] * bar_area_mm2(p["bar_dia_mm"])
    layers = [(d1, As_face), (h - d1, As_face)]
    pts = column_interaction(family, b, h, layers, fc, fy)
    N_max = max(q["N_kN"] for q in pts)
    res.steps.append(f"d' = {d1:.0f} mm, As per face = {As_face:.0f} mm2, N_max = {N_max:.0f} kN")
    res.checks.append(Check("Axial N_Ed / N_max", p["N_Ed_kN"], N_max, "kN"))
    M_cap = column_M_capacity_kNm(pts, p["N_Ed_kN"])
    if M_cap is not None:
        res.steps.append(f"Moment capacity at N_Ed = {M_cap:.1f} kNm (strain compatibility)")
        res.checks.append(Check("Moment M_Ed / M_Rd(N_Ed)", p["M_Ed_kNm"], M_cap, "kNm"))
    rho = 2 * As_face / (b * h)
    rho_max = 0.04 if family == "EC" else 0.08
    rho_min = 0.01 if family == "US" else max(0.10 * p["N_Ed_kN"] * 1e3 / (fy / 1.15) / (b * h), 0.002)
    res.checks.append(Check("Reinforcement ratio rho / rho_max", rho, rho_max, "-"))
    res.checks.append(Check("rho_min / rho", rho_min, rho, "-"))
    # slenderness
    i_mm = h / math.sqrt(12)
    lam = p["l0_m"] * 1e3 / i_mm
    if family == "EC":
        n = p["N_Ed_kN"] * 1e3 / (b * h * fc * 0.85 / 1.5)
        lam_lim = 20 * 0.7 * 1.1 * 0.7 / math.sqrt(max(n, 1e-6))
        res.assumptions.append("EC lambda_lim with default A=0.7, B=1.1, C=0.7")
        res.steps.append(f"lambda = l0/i = {lam:.1f}; n = {n:.2f}; lambda_lim = {lam_lim:.1f}")
    else:
        r_mm = 0.3 * h
        lam = p["l0_m"] * 1e3 / r_mm
        if p.get("braced", True):
            ratio = float(p.get("M1_over_M2", 1.0))
            lam_lim = min(34 - 12 * ratio, 40)
        else:
            lam_lim = 22.0
        res.assumptions.append("ACI r = 0.3h; braced limit 34-12(M1/M2) <= 40 (M1/M2 default +1.0, "
                               "conservative); sway limit 22; l0_m = k*lu supplied by user")
        res.steps.append(f"k lu / r = {lam:.1f}; limit = {lam_lim:.1f}")
    slender = lam > lam_lim
    res.outputs.update(slender=slender, slenderness=round(lam, 1), slenderness_limit=round(lam_lim, 1),
                       N_max_kN=round(N_max, 0), M_Rd_kNm=None if M_cap is None else round(M_cap, 1),
                       interaction=[{"N_kN": round(q["N_kN"], 1), "M_kNm": round(q["M_kNm"], 1)}
                                    for q in pts[::10]])
    if slender:
        _second_order(res, family, p, b, h, h - d1, 2 * As_face, fc, fy, lam, M_cap)
    return res


def _second_order(res: CalcResult, family: str, p: dict, b: float, h: float, d: float,
                  As_tot: float, fc: float, fy: float, lam: float, M_cap: float | None) -> None:
    """Magnified / second-order moment for a slender column and re-check of the interaction."""
    N, l0_mm = float(p["N_Ed_kN"]), float(p["l0_m"]) * 1e3
    if family == "US" and not p.get("braced", True):
        if p.get("M_second_order_kNm") is None:
            res.assumptions.append("SLENDER SWAY column: sway magnification (delta_s) not computed here")
            res.required_inputs.append("M_second_order_kNm (slender sway column: moment from a second-order "
                                       "/ P-Delta frame analysis, or delta_s M2s; " + UNVERIFIED + ")")
            return
        Mc = float(p["M_second_order_kNm"])
        res.steps.append(f"Sway column: user second-order moment Mc = {Mc:.1f} kNm")
        if M_cap is not None:
            res.checks.append(Check("Second-order moment Mc / M_Rd(N_Ed)", Mc, M_cap, "kNm"))
        res.outputs["Mc_kNm"] = round(Mc, 2)
        return
    if family == "US":
        if lam > 100:
            res.required_inputs.append("second-order analysis (k lu/r > 100: moment magnifier not "
                                       "applicable; " + UNVERIFIED + ")")
            return
        if p.get("beta_dns") is None:
            res.required_inputs.append("beta_dns (max factored sustained axial / max factored axial load, "
                                       "same combination) for EI_eff of the slender column")
            return
        Cm = float(p.get("Cm", 1.0))
        Ec = float(p.get("Ec_MPa") or 4700.0 * math.sqrt(fc))
        if p.get("Cm") is None:
            res.assumptions.append("Cm = 1.0 default (conservative; use 0.6 - 0.4 M1/M2 only without "
                                   "transverse load between supports, " + UNVERIFIED + ")")
        if p.get("Ec_MPa") is None:
            res.assumptions.append("Ec = 4700 sqrt(fc') MPa (normal-weight concrete, " + UNVERIFIED + ")")
        mm = aci_moment_magnifier_nonsway(N, float(p["M_Ed_kNm"]), b, h, l0_mm, Ec,
                                          float(p["beta_dns"]), Cm)
        res.steps.append(f"Non-sway magnifier ({UNVERIFIED}): EI_eff = 0.4 Ec Ig/(1+beta_dns) = "
                         f"{mm['EI_eff_Nmm2']:.3e} N mm2; Pc = pi^2 EI/(k lu)^2 = {mm['Pc_kN']:.0f} kN; "
                         f"delta_ns = Cm/(1 - Pu/0.75Pc) >= 1 = {mm['delta_ns']:.3f}; "
                         f"M2 = max(M_Ed, Pu(15+0.03h)={mm['M2_min_kNm']:.1f}) = {mm['M2_kNm']:.1f} kNm; "
                         f"Mc = {mm['Mc_kNm']:.1f} kNm")
        res.checks.append(Check("Stability Pu / 0.75 Pc", N, 0.75 * mm["Pc_kN"], "kN"))
        if math.isfinite(mm["Mc_kNm"]) and M_cap is not None:
            res.checks.append(Check("Magnified moment Mc / M_Rd(N_Ed)", mm["Mc_kNm"], M_cap, "kNm"))
        res.outputs.update(Pc_kN=round(mm["Pc_kN"], 1), delta_ns=round(mm["delta_ns"], 3)
                           if math.isfinite(mm["delta_ns"]) else None,
                           Mc_kNm=round(mm["Mc_kNm"], 2) if math.isfinite(mm["Mc_kNm"]) else None)
        return
    if p.get("phi_ef") is None:
        res.required_inputs.append("phi_ef (effective creep ratio) for EC2 nominal curvature of the "
                                   "slender column")
        return
    c = float(p.get("c_curvature", 10.0))
    nc = ec_nominal_curvature(N, float(p["M_Ed_kNm"]), b, h, d, As_tot, fc, fy, l0_mm, lam,
                              float(p["phi_ef"]), c)
    res.assumptions.append("EC2 nominal curvature, simplified: M0Ed = user M_Ed (no equivalent "
                           "first-order moment M0e), c = 10 unless c_curvature given (" + UNVERIFIED + ")")
    res.steps.append(f"Nominal curvature ({UNVERIFIED}): n = {nc['n']:.3f}, omega = {nc['omega']:.3f}, "
                     f"Kr = {nc['Kr']:.3f}, K_phi = {nc['Kphi']:.3f}, 1/r = {nc['inv_r_per_mm']:.3e} 1/mm, "
                     f"e2 = (1/r) l0^2/c = {nc['e2_mm']:.1f} mm, M2 = {nc['M2_kNm']:.1f} kNm; "
                     f"M_Ed = max(M0, N e0={nc['e0_mm']:.0f} mm) + M2 = {nc['M_Ed2_kNm']:.1f} kNm")
    if M_cap is not None:
        res.checks.append(Check("Second-order M_Ed / M_Rd(N_Ed)", nc["M_Ed2_kNm"], M_cap, "kNm"))
    res.outputs.update(e2_mm=round(nc["e2_mm"], 1), M2_kNm=round(nc["M2_kNm"], 2),
                       M_Ed_second_order_kNm=round(nc["M_Ed2_kNm"], 2))


# --------------------------------------------------------------------------- slabs
ACI_ONE_WAY_COEFF = {"simple": (1 / 8, 0.0), "end_span": (1 / 14, 1 / 10),
                     "interior_span": (1 / 16, 1 / 11), "cantilever": (0.0, 1 / 2)}
EC_K_SPAN = {"simple": 1.0, "end_span": 1.3, "interior_span": 1.5, "cantilever": 0.4}
US_H_MIN_DIV = {"simple": 20, "end_span": 24, "interior_span": 28, "cantilever": 10}


def ec_span_depth_limit(rho: float, fck_MPa: float, K: float, rho_c: float = 0.0) -> float:
    """EC2 eq. 7.16a/b basic span/effective depth ratio."""
    rho0 = math.sqrt(fck_MPa) * 1e-3
    s = math.sqrt(fck_MPa)
    if rho <= rho0:
        return K * (11 + 1.5 * s * rho0 / rho + 3.2 * s * (rho0 / rho - 1) ** 1.5)
    return K * (11 + 1.5 * s * rho0 / (rho - rho_c) + s / 12 * math.sqrt(rho_c / rho0))


def two_way_simple_coeffs(lx_m: float, ly_m: float) -> tuple[float, float]:
    """Simply supported two-way coefficients (Grashof-Rankine, corners not held down)."""
    r = ly_m / lx_m
    return r ** 4 / (8 * (1 + r ** 4)), r ** 2 / (8 * (1 + r ** 4))


SLAB_REQUIRED = ["family", "h_mm", "fc_MPa", "fy_MPa", "w_uls_kN_per_m2", "lx_m",
                 "bar_dia_mm", "bar_spacing_mm", "exposure"]


def design_slab(p: dict) -> CalcResult:
    """One-way (ly omitted or ly/lx > 2) or two-way simply supported slab, 1 m strip."""
    family = check_family(p.get("family", "EC"))
    res = CalcResult("RC slab design", family, dict(p))
    res.required_inputs += _missing(p, SLAB_REQUIRED)
    if res.required_inputs:
        return res
    h, fc, fy = float(p["h_mm"]), float(p["fc_MPa"]), float(p["fy_MPa"])
    lx, ly = float(p["lx_m"]), p.get("ly_m")
    w = float(p["w_uls_kN_per_m2"])
    support = p.get("support", "simple")
    cover, notes = nominal_cover(family, p["exposure"], p.get("cover_mm"))
    res.assumptions += notes
    record_durability(res, family, p)
    b = 1000.0
    d = h - cover - p["bar_dia_mm"] / 2
    As = bar_area_mm2(p["bar_dia_mm"]) * 1000.0 / p["bar_spacing_mm"]
    two_way = ly is not None and float(ly) / lx <= 2.0
    if two_way:
        ax, ay = two_way_simple_coeffs(lx, float(ly))
        M = ax * w * lx ** 2
        res.assumptions.append("Two-way: simply supported Grashof-Rankine coefficients; restrained/"
                               "continuous edges not modelled (conservative for midspan)")
        res.steps.append(f"ly/lx = {float(ly)/lx:.2f}; alpha_sx = {ax:.4f}, alpha_sy = {ay:.4f}; "
                         f"M_x = {M:.1f} kNm/m, M_y = {ay*w*lx**2:.1f} kNm/m")
        res.outputs["M_y_kNm_per_m"] = round(ay * w * lx ** 2, 2)
        support = "simple"
    else:
        cp, cn = ACI_ONE_WAY_COEFF[support]
        M = max(cp, cn) * w * lx ** 2
        res.assumptions.append(f"One-way moment coefficient for '{support}' (ACI-type coefficients "
                               "used for both families; verify spans equal within 20%, L/D <= 3)")
        res.steps.append(f"M = {max(cp, cn):.4f} w l^2 = {M:.1f} kNm/m")
    res.assumptions.append("w_uls_kN_per_m2 is factored total load supplied by user")
    if family == "EC":
        cap = ec_flexure_MRd_kNm(As, b, d, fc, fy)
        res.checks.append(Check("Flexure M_Ed / M_Rd", M, cap["MRd_kNm"], "kNm/m"))
        rho = As / (b * d)
        ratio_lim = ec_span_depth_limit(rho, fc, EC_K_SPAN[support])
        actual = lx * 1e3 / d
        res.steps.append(f"d = {d:.0f} mm, As = {As:.0f} mm2/m, M_Rd = {cap['MRd_kNm']:.1f} kNm/m; "
                         f"l/d = {actual:.1f} vs limit {ratio_lim:.1f}")
        res.checks.append(Check("Deflection l/d", actual, ratio_lim, "-"))
        res.assumptions.append("EC span/depth limit without 310/sigma_s or flange modification")
    else:
        cap = aci_flexure_phiMn_kNm(As, b, d, fc, fy)
        res.checks.append(Check("Flexure Mu / phiMn", M, cap["phiMn_kNm"], "kNm/m"))
        div = 30 if two_way else US_H_MIN_DIV[support]
        h_min = lx * 1e3 / div * (0.4 + fy / 700.0)
        res.steps.append(f"d = {d:.0f} mm, As = {As:.0f} mm2/m, phiMn = {cap['phiMn_kNm']:.1f} kNm/m; "
                         f"h_min = l/{div} x (0.4+fy/700) = {h_min:.0f} mm")
        res.checks.append(Check("Deflection h_min / h", h_min, h, "mm"))
        res.assumptions.append("ACI minimum thickness; two-way uses ln/30 (no drop panels, exterior)")
        smax_det = min(3 * h, 450.0)
        res.checks.append(Check("Bar spacing / detailing max", p["bar_spacing_mm"], smax_det, "mm"))
    crack_control(res, family, p.get("M_sls_kNm"), As, b, h, d, fc, fy, cover, p["bar_dia_mm"],
                  p["bar_spacing_mm"], float(p.get("wk_limit_mm", 0.3)))
    res.outputs.update(M_Ed_kNm_per_m=round(M, 2), d_mm=round(d), As_prov_mm2_per_m=round(As),
                       two_way=two_way)
    return res


# --------------------------------------------------------------------------- pool shell
POOL_REQUIRED = ["family", "H_wall_m", "t_wall_mm", "t_floor_mm", "pool_length_m", "pool_width_m",
                 "fc_MPa", "fy_MPa", "bar_dia_mm", "bar_spacing_mm", "exposure",
                 "soil_unit_weight_kN_per_m3", "soil_Ka", "groundwater_depth_below_ground_m"]


def pool_wall_actions(H_m: float, gamma_s: float, Ka: float, gw_depth_m: float) -> dict:
    """Unfactored base moment/shear per m for a cantilever wall.

    full: water inside, no soil (worst before backfill / soil ignored).
    empty: soil (Ka) outside plus groundwater above base, pool empty.
    """
    M_full = GAMMA_W_KN_PER_M3 * H_m ** 3 / 6
    V_full = GAMMA_W_KN_PER_M3 * H_m ** 2 / 2
    hw = max(0.0, H_m - gw_depth_m)            # water height above wall base outside
    hd = H_m - hw                              # dry soil height
    gamma_sub = gamma_s - GAMMA_W_KN_PER_M3
    # pressure diagram: dry triangle, then constant + submerged triangle + water triangle
    p_top_wet = Ka * gamma_s * hd
    V = Ka * gamma_s * hd ** 2 / 2 + p_top_wet * hw + (Ka * gamma_sub + GAMMA_W_KN_PER_M3) * hw ** 2 / 2
    M = (Ka * gamma_s * hd ** 2 / 2 * (hw + hd / 3) + p_top_wet * hw * hw / 2
         + (Ka * gamma_sub + GAMMA_W_KN_PER_M3) * hw ** 2 / 2 * hw / 3)
    return {"M_full_kNm": M_full, "V_full_kN": V_full, "M_empty_kNm": M, "V_empty_kN": V,
            "hw_outside_m": hw}


def pool_flotation_case(L_in_m: float, B_in_m: float, H_m: float, tw_mm: float, tf_mm: float,
                        toe_m: float, gw_depth_m: float, gamma_c: float, gamma_s: float,
                        soil_on_toe: bool) -> dict:
    """Uplift vs self weight of an EMPTY pool for one groundwater level.

    Uplift acts on the OUTER footprint: L_out = L_in + 2 tw + 2 toe (same for B); head = depth
    of the underside of the floor below the groundwater level. Stabilising: floor slab over the
    outer footprint + walls (outer minus inner plan x H) + soil over the toe projection
    (submerged weight below the water table) if soil_on_toe. No soil friction / skin resistance.
    """
    tw, tf = tw_mm / 1e3, tf_mm / 1e3
    L_out, B_out = L_in_m + 2 * tw + 2 * toe_m, B_in_m + 2 * tw + 2 * toe_m
    head = max(0.0, H_m + tf - gw_depth_m)
    U = GAMMA_W_KN_PER_M3 * head * L_out * B_out
    W_floor = gamma_c * tf * L_out * B_out
    W_walls = gamma_c * H_m * ((L_in_m + 2 * tw) * (B_in_m + 2 * tw) - L_in_m * B_in_m)
    W_soil = 0.0
    if soil_on_toe and toe_m > 0:
        A_toe = L_out * B_out - (L_in_m + 2 * tw) * (B_in_m + 2 * tw)
        dry = min(max(gw_depth_m, 0.0), H_m)
        W_soil = A_toe * (gamma_s * dry + (gamma_s - GAMMA_W_KN_PER_M3) * (H_m - dry))
    return {"L_out_m": L_out, "B_out_m": B_out, "head_m": head, "U_kN": U, "W_floor_kN": W_floor,
            "W_walls_kN": W_walls, "W_soil_kN": W_soil, "G_kN": W_floor + W_walls + W_soil}


def design_pool(p: dict) -> CalcResult:
    """Pool shell: cantilever wall (full / empty-with-soil) and floor uplift + flotation.

    pool_length_m / pool_width_m are the INNER (water) plan dimensions. Flotation uses the
    outer footprint (inner + 2 wall thickness + 2 floor_toe_m). Groundwater cases: design GWL
    (groundwater_depth_below_ground_m), flood / high tide (flood_gw_depth_below_ground_m,
    default 0.0 = at grade) and a construction stage (empty, before backfill: no soil on the toe,
    no friction; construction_gw_depth_below_ground_m, default = design GWL). All are reported;
    wall and floor design use the governing (highest) water level.
    """
    family = check_family(p.get("family", "EC"))
    res = CalcResult("Pool shell design", family, dict(p))
    res.required_inputs += _missing(p, POOL_REQUIRED)
    if res.required_inputs:
        return res
    H, tw, tf = float(p["H_wall_m"]), float(p["t_wall_mm"]), float(p["t_floor_mm"])
    fc, fy = float(p["fc_MPa"]), float(p["fy_MPa"])
    gamma_c = float(p.get("concrete_unit_weight_kN_per_m3", 25.0))
    gF = float(p.get("load_factor_uls", 1.35 if family == "EC" else 1.6))
    cover, notes = nominal_cover(family, p["exposure"], p.get("cover_mm"))
    res.assumptions += notes
    record_durability(res, family, p)
    res.assumptions += [
        f"Wall designed as vertical cantilever fixed at floor, 1 m strip; ULS factor {gF} on "
        "water and soil (user may override load_factor_uls)",
        "Full case: water inside, backfill ignored. Empty case: active soil Ka + groundwater outside",
        "Surcharge, compaction pressure and seismic not included",
        "Flotation: outer footprint uplift; no soil friction/skin resistance; self weight (+ soil on "
        "toe in service cases only)",
        "Floor uplift bending: one-way simply supported over pool width (conservative)"]
    gw_design = float(p["groundwater_depth_below_ground_m"])
    gw_flood = float(p.get("flood_gw_depth_below_ground_m", 0.0))
    gw_constr = float(p.get("construction_gw_depth_below_ground_m", gw_design))
    gw_gov = min(gw_design, gw_flood)
    act = pool_wall_actions(H, float(p["soil_unit_weight_kN_per_m3"]), float(p["soil_Ka"]), gw_gov)
    res.steps.append(f"Groundwater cases (depth below grade): design {gw_design} m, flood/high tide "
                     f"{gw_flood} m, construction {gw_constr} m; walls/floor use governing {gw_gov} m")
    res.steps.append(f"Full: M = gw H^3/6 = {act['M_full_kNm']:.1f} kNm/m, V = {act['V_full_kN']:.1f} kN/m")
    res.steps.append(f"Empty: hw outside = {act['hw_outside_m']:.2f} m; M = {act['M_empty_kNm']:.1f} "
                     f"kNm/m, V = {act['V_empty_kN']:.1f} kN/m")
    M_sls = max(act["M_full_kNm"], act["M_empty_kNm"])
    V_sls = max(act["V_full_kN"], act["V_empty_kN"])
    wall = design_beam({"family": family, "b_mm": 1000, "h_mm": tw, "fc_MPa": fc, "fy_MPa": fy,
                        "M_Ed_kNm": gF * M_sls, "V_Ed_kN": gF * V_sls, "bar_dia_mm": p["bar_dia_mm"],
                        "n_bars": 1000.0 / p["bar_spacing_mm"], "exposure": p["exposure"],
                        "cover_mm": cover, "link_dia_mm": 0, "M_sls_kNm": M_sls,
                        "bar_spacing_mm": p["bar_spacing_mm"], "Asw_mm2": None,
                        "wk_limit_mm": float(p.get("wk_limit_mm", 0.2))})
    res.assumptions.append("Wall crack limit wk default 0.2 mm (water-retaining; verify tightness class)")
    for c in wall.checks:
        res.checks.append(Check("Wall: " + c.name, c.demand, c.capacity, c.unit, c.clause))
    res.steps += ["Wall: " + s for s in wall.steps]
    res.required_inputs += [r for r in wall.required_inputs if not r.startswith("Asw")]
    if family == "US" and gF * V_sls > 0.5 * 0.75 * wall.outputs.get("Vc_kN", 0):
        res.assumptions.append("US: Vu > 0.5 phi Vc in wall; walls/slabs may be exempt from min. "
                               "shear reinforcement - verify")
    # flotation (empty pool), outer footprint, three groundwater cases
    L, B = float(p["pool_length_m"]), float(p["pool_width_m"])
    toe = float(p.get("floor_toe_m", 0.0))
    gs = float(p["soil_unit_weight_kN_per_m3"])
    cases = [("design GWL", gw_design, True), ("flood / high tide", gw_flood, True),
             ("construction stage (before backfill)", gw_constr, False)]
    if family == "EC":
        res.assumptions.append("EC flotation: 1.0 x uplift <= 0.9 x permanent stabilising (UPL-type "
                               "factors; verify against national annex)")
    else:
        fs = float(p.get("flotation_FS", 1.25))
        res.assumptions.append(f"US flotation: FS = {fs} on uplift (user-adjustable; not code-mandated here)")
    flot = {}
    for name, gw, soil in cases:
        fc_ = pool_flotation_case(L, B, H, tw, tf, toe, gw, gamma_c, gs, soil)
        dst, stb = (fc_["U_kN"], 0.9 * fc_["G_kN"]) if family == "EC" else (fs * fc_["U_kN"], fc_["G_kN"])
        res.steps.append(f"Flotation [{name}]: GWL {gw} m below grade, outer footprint "
                         f"{fc_['L_out_m']:.2f} x {fc_['B_out_m']:.2f} m, head = {fc_['head_m']:.2f} m, "
                         f"U = {fc_['U_kN']:.0f} kN; G = floor {fc_['W_floor_kN']:.0f} + walls "
                         f"{fc_['W_walls_kN']:.0f} + soil on toe {fc_['W_soil_kN']:.0f} = {fc_['G_kN']:.0f} kN")
        res.checks.append(Check(f"Flotation (pool empty) - {name}", dst, stb if stb > 0 else 1e-9, "kN"))
        flot[name] = {k: round(v, 2) for k, v in fc_.items()}
    head_m = max(f["head_m"] for f in flot.values())
    U_kN = max(f["U_kN"] for f in flot.values())
    G_kN = flot["design GWL"]["G_kN"]
    q_net = GAMMA_W_KN_PER_M3 * head_m - gamma_c * tf / 1e3
    span = min(L, B)
    if q_net > 0:
        M_floor = gF * q_net * span ** 2 / 8
        floor = design_slab({"family": family, "h_mm": tf, "fc_MPa": fc, "fy_MPa": fy,
                             "w_uls_kN_per_m2": gF * q_net, "lx_m": span, "bar_dia_mm": p["bar_dia_mm"],
                             "bar_spacing_mm": p["bar_spacing_mm"], "exposure": p["exposure"],
                             "cover_mm": cover, "support": "simple", "M_sls_kNm": q_net * span ** 2 / 8,
                             "wk_limit_mm": float(p.get("wk_limit_mm", 0.2))})
        res.steps.append(f"Floor net uplift = {q_net:.1f} kPa; M_Ed = {M_floor:.1f} kNm/m")
        for c in floor.checks:
            if not c.name.startswith("Deflection"):
                res.checks.append(Check("Floor: " + c.name, c.demand, c.capacity, c.unit, c.clause))
    else:
        res.steps.append(f"Floor net uplift = {q_net:.1f} kPa (<= 0): floor self weight governs")
    res.outputs.update(wall_actions={k: round(v, 2) for k, v in act.items()}, uplift_kN=round(U_kN),
                       stabilising_kN=round(G_kN), floor_net_uplift_kPa=round(q_net, 2), cover_mm=cover,
                       flotation_cases=flot)
    return res


# --------------------------------------------------------------------------- CLI
COMMANDS = {"beam": (design_beam, "rc_beam"), "column": (design_column, "rc_column"),
            "slab": (design_slab, "rc_slab"), "pool": (design_pool, "pool_shell")}


def run(command: str, params: dict, out_dir: Path, name: str | None = None,
        extra_assumptions: list[str] | None = None) -> CalcResult:
    """Run a design command and save <name | params['id'] | default stem>.json/.md."""
    fn, stem = COMMANDS[command]
    res = fn(params).add_assumptions(extra_assumptions)
    res.save(out_dir, name or params.get("id", stem))
    return res


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Toolkit RC design (EC2 / ACI 318). DRAFT.")
    ap.add_argument("command", choices=sorted(COMMANDS))
    ap.add_argument("--input", required=True, help="input JSON")
    ap.add_argument("--out", required=True, help="output directory")
    add_name_arg(ap)
    a = ap.parse_args(argv)
    params, extra = load_input_with_assumptions(a.input)
    res = run(a.command, params, Path(a.out), a.name, extra)
    print(f"{res.title}: {res.verdict}")
    if res.required_inputs:
        print("Required inputs: " + "; ".join(res.required_inputs))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
