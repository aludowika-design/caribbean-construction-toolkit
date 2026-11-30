"""Toolkit engine: timber beams/joists (EC5 / NDS simplified) and outdoor structures
(pergola, shade structure, deck) with wind uplift and connection uplift force.

DRAFT — must be reviewed and sealed by a licensed professional engineer before construction.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.common import UNVERIFIED, CalcResult, Check, check_family, add_name_arg, load_input_with_assumptions

# EN 338 strength classes (characteristic, MPa) - verify against EN 338 edition in use.
EN338 = {"C16": {"fm_k": 16.0, "fv_k": 3.2, "E0_mean": 8000.0},
         "C24": {"fm_k": 24.0, "fv_k": 4.0, "E0_mean": 11000.0}}
# EC5 kmod, solid timber, service class 1 and 2 - verify against EN 1995-1-1 table.
KMOD_SC12 = {"permanent": 0.6, "long": 0.7, "medium": 0.8, "short": 0.9, "instantaneous": 1.1}
GAMMA_M_SOLID = 1.3
K_CR = 0.67


def beam_actions(w_kN_per_m: float, L_m: float) -> tuple[float, float]:
    """Simply supported UDL: (M_kNm, V_kN)."""
    return w_kN_per_m * L_m ** 2 / 8, w_kN_per_m * L_m / 2


def udl_deflection_mm(w_kN_per_m: float, L_m: float, E_MPa: float, I_mm4: float) -> float:
    """5 w L^4 / (384 E I), returned in mm (w in N/mm == kN/m)."""
    L_mm = L_m * 1000
    return 5 * w_kN_per_m * L_mm ** 4 / (384 * E_MPa * I_mm4)


def _missing(params: dict, keys) -> list[str]:
    return [k for k in keys if params.get(k) is None]


def check_beam(params: dict, family: str) -> CalcResult:
    """Simply supported rectangular timber beam/joist.
    params: b_mm, h_mm, L_m, w_uls_kN_per_m (EC design / US ASD total), w_sls_kN_per_m,
    EC: grade (C16/C24) or fm_k_MPa,fv_k_MPa,E_MPa; load_duration; deflection_limit (L/300).
    US: Fb_MPa, Fv_MPa, E_MPa (reference NDS values), CD (1.0), CF (1.0), CM (1.0)."""
    check_family(family)
    r = CalcResult(f"Timber beam check ({family})", family, dict(params))
    base = ["b_mm", "h_mm", "L_m", "w_uls_kN_per_m", "w_sls_kN_per_m"]
    if family == "EC":
        grade = EN338.get(params.get("grade"), {})
        fm_k = params.get("fm_k_MPa", grade.get("fm_k"))
        fv_k = params.get("fv_k_MPa", grade.get("fv_k"))
        E = params.get("E_MPa", grade.get("E0_mean"))
        props = {"fm_k_MPa (or grade)": fm_k, "fv_k_MPa (or grade)": fv_k, "E_MPa (or grade)": E}
    else:
        fm_k, fv_k, E = params.get("Fb_MPa"), params.get("Fv_MPa"), params.get("E_MPa")
        props = {"Fb_MPa": fm_k, "Fv_MPa": fv_k, "E_MPa": E}
    r.required_inputs = _missing(params, base) + [k for k, v in props.items() if v is None]
    r.assumptions += ["Simply supported, uniformly loaded, rectangular solid section",
                      "Compression edge laterally restrained (no lateral-torsional instability check)",
                      "Instantaneous deflection with mean E; creep (kdef) not included",
                      "Material values must be verified against the grading standard in use"]
    if r.required_inputs:
        return r
    b, h, L = float(params["b_mm"]), float(params["h_mm"]), float(params["L_m"])
    W_mm3, I_mm4, A_mm2 = b * h ** 2 / 6, b * h ** 3 / 12, b * h
    M, V = beam_actions(float(params["w_uls_kN_per_m"]), L)
    sigma = M * 1e6 / W_mm3
    if family == "EC":
        duration = params.get("load_duration", "medium")
        kmod = float(params.get("kmod", KMOD_SC12[duration]))
        fm_d = kmod * fm_k / GAMMA_M_SOLID
        fv_d = kmod * fv_k / GAMMA_M_SOLID
        tau = 1.5 * V * 1e3 / (K_CR * A_mm2)
        r.assumptions.append(f"Service class 1/2, load duration {duration}, kmod={kmod}, gM={GAMMA_M_SOLID}, kcr={K_CR}, kh=1")
        r.steps += [f"fm,d = kmod fm,k / gM = {fm_d:.2f} MPa", f"fv,d = {fv_d:.2f} MPa",
                    f"tau_d = 1.5V/(kcr b h) = {tau:.2f} MPa"]
    else:
        adj = float(params.get("CD", 1.0)) * float(params.get("CM", 1.0))
        fm_d = fm_k * adj * float(params.get("CF", 1.0))
        fv_d = fv_k * adj
        tau = 1.5 * V * 1e3 / A_mm2
        r.assumptions.append("NDS ASD; only CD, CM, CF applied (others = 1.0); loads are ASD service-level")
        r.steps += [f"Fb' = Fb CD CM CF = {fm_d:.2f} MPa", f"Fv' = {fv_d:.2f} MPa", f"fv = 1.5V/A = {tau:.2f} MPa"]
    limit = float(params.get("deflection_limit", 300))
    u = udl_deflection_mm(float(params["w_sls_kN_per_m"]), L, float(E), I_mm4)
    r.steps += [f"M = wL^2/8 = {M:.2f} kNm; V = {V:.2f} kN; sigma_m = M/W = {sigma:.2f} MPa",
                f"u = 5wL^4/(384EI) = {u:.1f} mm (limit L/{limit:.0f} = {L*1000/limit:.1f} mm)"]
    r.checks += [Check("Bending", sigma, fm_d, "MPa", UNVERIFIED),
                 Check("Shear", tau, fv_d, "MPa", UNVERIFIED),
                 Check("Deflection", u, L * 1000 / limit, "mm", UNVERIFIED)]
    r.outputs.update(M_kNm=M, V_kN=V, deflection_mm=u)
    return r


def uplift(params: dict, family: str) -> CalcResult:
    """Outdoor roof (pergola/shade/deck cover) net wind uplift per post connection.
    params: q_wind_kPa (site peak velocity pressure / velocity pressure, REQUIRED),
    cp_net (net uplift pressure coefficient, REQUIRED), roof_area_m2, n_posts,
    dead_kPa (permanent roof load). Combination: EC 0.9G - 1.5W ; US (ASCE 7 LRFD) 0.9D - 1.0W."""
    check_family(family)
    r = CalcResult(f"Outdoor structure wind uplift ({family})", family, dict(params))
    r.required_inputs = _missing(params, ["q_wind_kPa", "cp_net", "roof_area_m2", "n_posts", "dead_kPa"])
    r.assumptions += ["Wind pressure and net pressure coefficient are site/code-derived inputs (never assumed)",
                      "Uplift shared equally between posts (regular grid, rigid roof)",
                      "Combination factors: EC 0.9G + 1.5W (favourable G), US LRFD 0.9D + 1.0W - verify",
                      "Connection capacity must be taken from fastener/hardware manufacturer data"]
    if r.required_inputs:
        return r
    gD, gW = (0.9, 1.5) if family == "EC" else (0.9, 1.0)
    A = float(params["roof_area_m2"])
    W_kN = float(params["q_wind_kPa"]) * abs(float(params["cp_net"])) * A
    D_kN = float(params["dead_kPa"]) * A
    net_kN = gW * W_kN - gD * D_kN
    per_post = max(net_kN, 0.0) / int(params["n_posts"])
    r.steps += [f"W_up = q cp_net A = {W_kN:.2f} kN; G = {D_kN:.2f} kN",
                f"Net uplift = {gW} W - {gD} G = {net_kN:.2f} kN",
                f"Uplift per post connection = {per_post:.2f} kN"]
    r.outputs.update(wind_uplift_kN=W_kN, dead_kN=D_kN, net_uplift_kN=net_kN, uplift_per_post_kN=per_post)
    cap = params.get("connection_capacity_kN")
    if cap is None:
        r.required_inputs.append("connection_capacity_kN (manufacturer design value)")
    else:
        r.checks.append(Check("Connection uplift", per_post, float(cap), "kN", UNVERIFIED))
    return r


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Timber beams and outdoor structures")
    ap.add_argument("command", choices=["beam", "uplift", "pergola"])
    ap.add_argument("--input", required=True)
    ap.add_argument("--out", required=True)
    add_name_arg(ap)
    a = ap.parse_args(argv)
    data, extra = load_input_with_assumptions(a.input)
    fam = data.get("family", "EC")
    out = Path(a.out)

    def stem(default: str, part: str) -> str:
        if not a.name:
            return default
        return f"{a.name}_{part}" if a.command == "pergola" else a.name
    if a.command in ("beam", "pergola"):
        print(check_beam(data.get("beam", data), fam).add_assumptions(extra)
              .save(out, stem("timber_beam", "beam")))
    if a.command in ("uplift", "pergola"):
        print(uplift(data.get("uplift", data), fam).add_assumptions(extra)
              .save(out, stem("outdoor_uplift", "uplift")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
