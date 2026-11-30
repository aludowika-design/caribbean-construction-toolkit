"""Toolkit engine: pavement. DRAFT — must be reviewed and sealed by a licensed professional engineer before construction.

- Flexible pavement: AASHTO 1993 structural number (SN) from design ESALs and subgrade resilient
  modulus (from CBR via MR[psi] ~= 1500 CBR), then layer check SN = sum(a_i D_i m_i).
- Rigid slab: Westergaard interior / edge / corner stresses vs. concrete flexural strength.
Subgrade CBR and modulus of subgrade reaction k are REQUIRED site inputs (never assumed).
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scipy.optimize import brentq

from engine.common import CalcResult, Check, check_family, add_name_arg, load_input_with_assumptions

PSI_PER_MPA = 145.0377
MM_PER_IN = 25.4
ZR_BY_RELIABILITY = {50: 0.0, 75: -0.674, 80: -0.841, 85: -1.037, 90: -1.282, 95: -1.645, 99: -2.327}


def mr_psi_from_cbr(cbr_pct: float) -> float:
    """Heukelom & Klomp correlation used in AASHTO 1993: MR (psi) = 1500 CBR (fine-grained, CBR <= 10)."""
    return 1500.0 * cbr_pct


def aashto_log_w18(SN: float, ZR: float, S0: float, dPSI: float, MR_psi: float) -> float:
    """AASHTO 1993 flexible pavement design equation, returns log10(W18)."""
    return (ZR * S0 + 9.36 * math.log10(SN + 1) - 0.20
            + math.log10(dPSI / (4.2 - 1.5)) / (0.40 + 1094.0 / (SN + 1) ** 5.19)
            + 2.32 * math.log10(MR_psi) - 8.07)


def required_SN(W18: float, ZR: float, S0: float, dPSI: float, MR_psi: float) -> float:
    target = math.log10(W18)
    return brentq(lambda sn: aashto_log_w18(sn, ZR, S0, dPSI, MR_psi) - target, 0.1, 20.0)


def flexible(W18: float | None, cbr_pct: float | None, layers: list[dict], reliability_pct: int = 90,
             S0: float = 0.45, dPSI: float = 1.7, family: str = "US") -> CalcResult:
    """AASHTO 1993 flexible design check.

    layers: [{'name','D_mm','a','m'}] top down (a = layer coefficient per inch, m = drainage coefficient).
    W18: design 80 kN ESALs over the design life (traffic study / estimate — REQUIRED).
    """
    check_family(family)
    res = CalcResult("Flexible pavement (AASHTO 1993 SN)", family,
                     dict(W18=W18, cbr_pct=cbr_pct, layers=layers, reliability_pct=reliability_pct, S0=S0, dPSI=dPSI))
    res.required_inputs += [k for k, v in dict(W18=W18, cbr_pct=cbr_pct).items() if v is None]
    if res.required_inputs:
        res.assumptions.append("Calculation stopped: required inputs missing.")
        return res
    if family == "EC":
        res.assumptions.append("Eurocodes do not cover pavement thickness design; AASHTO 1993 method used "
                               "as the stated method — confirm local road authority requirements.")
    ZR = ZR_BY_RELIABILITY[reliability_pct]
    MR_psi = mr_psi_from_cbr(cbr_pct)
    SN_req = required_SN(W18, ZR, S0, dPSI, MR_psi)
    res.assumptions += [f"MR = 1500 CBR psi (= {MR_psi / PSI_PER_MPA:.1f} MPa); valid mainly for fine-grained soils.",
                        f"Reliability {reliability_pct}% (ZR = {ZR}), S0 = {S0}, dPSI = {dPSI}.",
                        "Layer coefficients and drainage coefficients supplied by user."]
    res.steps.append(f"Solve AASHTO equation: SN_required = {SN_req:.2f}")
    SN_prov = 0.0
    for L in layers:
        D_in = L["D_mm"] / MM_PER_IN
        contrib = L["a"] * D_in * L.get("m", 1.0)
        SN_prov += contrib
        res.steps.append(f"{L['name']}: {L['D_mm']} mm = {D_in:.2f} in x a {L['a']} x m {L.get('m', 1.0)} = {contrib:.2f}")
    res.checks.append(Check("Structural number", SN_req, SN_prov, "SN"))
    res.outputs.update(MR_psi=MR_psi, MR_MPa=round(MR_psi / PSI_PER_MPA, 1), SN_required=round(SN_req, 3),
                       SN_provided=round(SN_prov, 3))
    return res


def radius_of_relative_stiffness_m(E_MPa: float, h_m: float, nu: float, k_MN_per_m3: float) -> float:
    """l = [E h^3 / (12 (1 - nu^2) k)]^(1/4)."""
    return (E_MPa * h_m ** 3 / (12 * (1 - nu ** 2) * k_MN_per_m3)) ** 0.25


def westergaard_stresses_MPa(P_kN: float, a_m: float, h_m: float, E_MPa: float, nu: float,
                             k_MN_per_m3: float) -> dict:
    """Westergaard (with Bradbury/Ioannides-style common forms) interior, edge and corner stresses."""
    P_MN = P_kN / 1e3
    l = radius_of_relative_stiffness_m(E_MPa, h_m, nu, k_MN_per_m3)
    b = a_m if a_m >= 1.724 * h_m else math.sqrt(1.6 * a_m ** 2 + h_m ** 2) - 0.675 * h_m
    interior = 3 * P_MN * (1 + nu) / (2 * math.pi * h_m ** 2) * (math.log(l / b) + 0.6159)
    edge = 0.803 * P_MN / h_m ** 2 * (4 * math.log10(l / a_m) + 0.666 * a_m / l - 0.034)
    corner = 3 * P_MN / h_m ** 2 * (1 - (a_m * math.sqrt(2) / l) ** 0.6)
    return dict(l_m=l, b_m=b, interior=interior, edge=edge, corner=corner)


def rigid(P_kN: float, tyre_kPa: float, h_mm: float, k_MN_per_m3: float | None, fck_MPa: float,
          E_MPa: float | None = None, nu: float = 0.15, safety_factor: float = 2.0,
          position: str = "edge", family: str = "EC") -> CalcResult:
    """Unreinforced concrete slab check for a single wheel load (Westergaard).

    P_kN: wheel load; tyre_kPa: contact pressure (circular contact area). k: modulus of subgrade
    reaction from plate load test / correlation (REQUIRED). Allowable stress = flexural strength / FS.
    """
    check_family(family)
    res = CalcResult("Rigid pavement slab (Westergaard)", family,
                     dict(P_kN=P_kN, tyre_kPa=tyre_kPa, h_mm=h_mm, k_MN_per_m3=k_MN_per_m3, fck_MPa=fck_MPa,
                          E_MPa=E_MPa, nu=nu, safety_factor=safety_factor, position=position))
    if k_MN_per_m3 is None:
        res.required_inputs.append("k_MN_per_m3")
        res.assumptions.append("Calculation stopped: required site inputs missing.")
        return res
    if family == "EC":
        fctm = 0.30 * fck_MPa ** (2 / 3)
        f_fl = max((1.6 - h_mm / 1000.0) * fctm, fctm)
        E = E_MPa or 22000.0 * ((fck_MPa + 8) / 10.0) ** 0.3
        res.assumptions.append("EC2 flexural strength fctm,fl = max((1.6 - h/1000) fctm, fctm); Ecm = 22[(fck+8)/10]^0.3 GPa.")
    else:
        f_fl = 0.62 * math.sqrt(fck_MPa)
        E = E_MPa or 4700.0 * math.sqrt(fck_MPa)
        res.assumptions.append("ACI modulus of rupture fr = 0.62 sqrt(f'c); Ec = 4700 sqrt(f'c).")
    a_m = math.sqrt(P_kN / (math.pi * tyre_kPa))
    h_m = h_mm / 1e3
    s = westergaard_stresses_MPa(P_kN, a_m, h_m, E, nu, k_MN_per_m3)
    res.assumptions += ["Single circular wheel load, no load transfer at joints, no curling stresses.",
                        f"Allowable = flexural strength / {safety_factor} (fatigue not explicitly checked)."]
    res.steps += [f"Contact radius a = sqrt(P/(pi p)) = {a_m:.4f} m; E = {E:.0f} MPa",
                  f"l = {s['l_m']:.4f} m; b = {s['b_m']:.4f} m",
                  f"Stresses (MPa): interior {s['interior']:.3f}, edge {s['edge']:.3f}, corner {s['corner']:.3f}"]
    sigma = s[position] if position in ("interior", "edge", "corner") else max(s["interior"], s["edge"], s["corner"])
    res.checks.append(Check(f"Slab tensile stress ({position})", sigma, f_fl / safety_factor, "MPa"))
    res.outputs.update(a_m=round(a_m, 4), l_m=round(s["l_m"], 4), f_flex_MPa=round(f_fl, 3),
                       sigma_interior_MPa=round(s["interior"], 3), sigma_edge_MPa=round(s["edge"], 3),
                       sigma_corner_MPa=round(s["corner"], 3))
    return res


COMMANDS = {"flexible": flexible, "rigid": rigid}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Toolkit pavement design (DRAFT)")
    p.add_argument("command", choices=sorted(COMMANDS))
    p.add_argument("--input", required=True)
    p.add_argument("--out", required=True)
    add_name_arg(p)
    a = p.parse_args(argv)
    kwargs, extra = load_input_with_assumptions(a.input)
    kwargs.pop("command", None)
    res = COMMANDS[a.command](**kwargs).add_assumptions(extra)
    md = res.save(Path(a.out), a.name or f"pavement_{a.command}")
    print(f"{res.verdict}: {md}")
    if res.required_inputs:
        print("Required inputs:", ", ".join(res.required_inputs))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
