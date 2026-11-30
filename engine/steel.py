"""Toolkit engine: steel member checks (EC3 and AISC 360 LRFD).

DRAFT — must be reviewed and sealed by a licensed professional engineer before construction.
Checks: bending (laterally restrained), shear, compression with flexural buckling,
combined axial + bending. Lateral-torsional buckling and local buckling are NOT checked.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.common import UNVERIFIED, CalcResult, Check, check_family, read_csv, add_name_arg, load_input_with_assumptions

E_STEEL_MPA = 210000.0      # EC3 modulus
E_STEEL_US_MPA = 200000.0   # AISC modulus (29000 ksi)
GAMMA_M0 = 1.0
GAMMA_M1 = 1.0
PHI_B = 0.9
PHI_V = 0.9   # conservative; AISC permits 1.0 for many rolled I-shapes
PHI_C = 0.9
IMPERFECTION_ALPHA = {"a0": 0.13, "a": 0.21, "b": 0.34, "c": 0.49, "d": 0.76}
REQUIRED = ("section", "fy_MPa", "L_m")


def get_section(name: str) -> dict:
    """Return section properties (floats) from data/steel_sections.csv."""
    for row in read_csv("steel_sections.csv"):
        if row["name"] == name:
            return {k: (v if k in ("name", "family", "note") else float(v)) for k, v in row.items()}
    raise KeyError(f"section {name!r} not in data/steel_sections.csv")


def ec3_chi(lambda_bar: float, alpha: float) -> float:
    """EC3 flexural buckling reduction factor chi."""
    phi = 0.5 * (1 + alpha * (lambda_bar - 0.2) + lambda_bar ** 2)
    return min(1.0, 1.0 / (phi + math.sqrt(phi ** 2 - lambda_bar ** 2)))


def aisc_fcr(fy_MPa: float, slenderness: float, E_MPa: float = E_STEEL_US_MPA) -> float:
    """AISC 360 E3 critical stress for flexural buckling."""
    if slenderness <= 0:
        return fy_MPa
    fe_MPa = math.pi ** 2 * E_MPa / slenderness ** 2
    if slenderness <= 4.71 * math.sqrt(E_MPa / fy_MPa):
        return 0.658 ** (fy_MPa / fe_MPa) * fy_MPa
    return 0.877 * fe_MPa


def _ec3(r: CalcResult, s: dict, fy: float, L_m: float, K: float, N_kN: float, M_kNm: float,
         V_kN: float, curve: str) -> None:
    Mc_kNm = s["Wpl_y_mm3"] * fy / GAMMA_M0 / 1e6
    Av_mm2 = (s["h_mm"] - 2 * s["tf_mm"]) * s["tw_mm"]
    Vc_kN = Av_mm2 * fy / math.sqrt(3) / GAMMA_M0 / 1e3
    eps = math.sqrt(235 / fy)
    lam1 = 93.9 * eps
    Lcr_mm = K * L_m * 1000
    i_min = min(s["iy_mm"], s["iz_mm"])
    lam_bar = Lcr_mm / i_min / lam1
    chi = ec3_chi(lam_bar, IMPERFECTION_ALPHA[curve])
    Nb_kN = chi * s["A_mm2"] * fy / GAMMA_M1 / 1e3
    r.steps += [f"Mc,Rd = Wpl fy / gM0 = {Mc_kNm:.1f} kNm",
                f"Av ~ hw tw = {Av_mm2:.0f} mm2; Vpl,Rd = Av fy/sqrt3 = {Vc_kN:.1f} kN",
                f"lambda_bar = Lcr/(i_min*93.9eps) = {lam_bar:.3f}; chi (curve {curve}) = {chi:.3f}",
                f"Nb,Rd = chi A fy / gM1 = {Nb_kN:.1f} kN"]
    r.checks += [Check("Bending My", abs(M_kNm), Mc_kNm, "kNm", "EN 1993-1-1 6.2.5"),
                 Check("Shear Vz", abs(V_kN), Vc_kN, "kN", "EN 1993-1-1 6.2.6")]
    if N_kN > 0:
        r.checks.append(Check("Flexural buckling", N_kN, Nb_kN, "kN", "EN 1993-1-1 6.3.1"))
        inter = N_kN / Nb_kN + abs(M_kNm) / Mc_kNm
        r.steps.append(f"Combined (linear, k=1): N/Nb + M/Mc = {inter:.3f}")
        r.checks.append(Check("Combined N+M (simplified)", inter, 1.0, "-", UNVERIFIED))
    r.outputs.update(Mc_Rd_kNm=Mc_kNm, Vpl_Rd_kN=Vc_kN, Nb_Rd_kN=Nb_kN, chi=chi, lambda_bar=lam_bar)


def _aisc(r: CalcResult, s: dict, fy: float, L_m: float, K: float, N_kN: float, M_kNm: float,
          V_kN: float) -> None:
    Mc_kNm = PHI_B * fy * s["Wpl_y_mm3"] / 1e6
    Aw_mm2 = s["h_mm"] * s["tw_mm"]
    Vc_kN = PHI_V * 0.6 * fy * Aw_mm2 / 1e3
    slend = K * L_m * 1000 / min(s["iy_mm"], s["iz_mm"])
    fcr = aisc_fcr(fy, slend)
    Pc_kN = PHI_C * fcr * s["A_mm2"] / 1e3
    r.steps += [f"phiMn = 0.9 Fy Zx = {Mc_kNm:.1f} kNm",
                f"phiVn = {PHI_V} x 0.6 Fy d tw (Cv1=1) = {Vc_kN:.1f} kN",
                f"KL/r = {slend:.1f}; Fcr = {fcr:.1f} MPa; phiPn = {Pc_kN:.1f} kN"]
    r.checks += [Check("Bending Mx", abs(M_kNm), Mc_kNm, "kNm", "AISC 360 F2"),
                 Check("Shear", abs(V_kN), Vc_kN, "kN", "AISC 360 G2")]
    if N_kN > 0:
        r.checks.append(Check("Compression", N_kN, Pc_kN, "kN", "AISC 360 E3"))
        ratio = N_kN / Pc_kN
        inter = ratio + 8 / 9 * abs(M_kNm) / Mc_kNm if ratio >= 0.2 else ratio / 2 + abs(M_kNm) / Mc_kNm
        r.steps.append(f"H1-1 interaction = {inter:.3f}")
        r.checks.append(Check("Combined P+M", inter, 1.0, "-", "AISC 360 H1.1"))
    r.outputs.update(phiMn_kNm=Mc_kNm, phiVn_kN=Vc_kN, phiPn_kN=Pc_kN, Fcr_MPa=fcr, KL_r=slend)


def check_member(params: dict, family: str) -> CalcResult:
    """Check a steel I-section member. params: section, fy_MPa, L_m, K (1.0),
    N_kN (compression +), M_kNm, V_kN (factored design actions), buckling_curve (EC, 'b')."""
    check_family(family)
    r = CalcResult(f"Steel member check ({family})", family, dict(params))
    r.required_inputs = [k for k in REQUIRED if params.get(k) is None]
    r.assumptions += ["Member laterally restrained: lateral-torsional buckling NOT checked",
                      "Section assumed Class 1/2 (EC) or compact (US): local buckling NOT checked",
                      "Design actions are already factored (ULS / LRFD)",
                      "Section properties from data/steel_sections.csv - verify against manufacturer table",
                      "Combined check without bending amplification / interaction factors beyond stated formula"]
    if r.required_inputs:
        return r
    s = get_section(params["section"])
    fy = float(params["fy_MPa"])
    args = (r, s, fy, float(params["L_m"]), float(params.get("K", 1.0)), float(params.get("N_kN", 0.0)),
            float(params.get("M_kNm", 0.0)), float(params.get("V_kN", 0.0)))
    if family == "EC":
        _ec3(*args, params.get("buckling_curve", "b"))
    else:
        _aisc(*args)
    return r


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Steel member checks (EC3 / AISC 360)")
    ap.add_argument("command", choices=["member"])
    ap.add_argument("--input", required=True)
    ap.add_argument("--out", required=True)
    add_name_arg(ap)
    a = ap.parse_args(argv)
    data, extra = load_input_with_assumptions(a.input)
    r = check_member(data, data.get("family", "EC")).add_assumptions(extra)
    print(r.save(Path(a.out), a.name or "steel_member"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
