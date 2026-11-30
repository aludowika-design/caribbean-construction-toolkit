"""Toolkit engine: retaining. DRAFT — must be reviewed and sealed by a licensed professional engineer before construction.

Cantilever reinforced-concrete retaining wall (per metre run):
- active earth pressure coefficient (Rankine or Coulomb),
- uniform surcharge,
- sliding, overturning and bearing checks,
- stem design shear/moment at the stem base.
Soil strength (phi'), unit weight and allowable bearing are REQUIRED site inputs.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.common import CalcResult, Check, check_family, add_name_arg, load_input_with_assumptions

GAMMA_CONCRETE_kN_per_m3 = 25.0


def ka_rankine(phi_deg: float, beta_deg: float = 0.0) -> float:
    """Rankine active coefficient; sloping backfill beta (pressure parallel to slope)."""
    phi, beta = math.radians(phi_deg), math.radians(beta_deg)
    if beta == 0:
        return (1 - math.sin(phi)) / (1 + math.sin(phi))
    cb, cp = math.cos(beta), math.cos(phi)
    root = math.sqrt(cb ** 2 - cp ** 2)
    return cb * (cb - root) / (cb + root)


def kp_rankine(phi_deg: float) -> float:
    phi = math.radians(phi_deg)
    return (1 + math.sin(phi)) / (1 - math.sin(phi))


def ka_coulomb(phi_deg: float, delta_deg: float = 0.0, beta_deg: float = 0.0, alpha_deg: float = 90.0) -> float:
    """Coulomb active coefficient. alpha_deg = angle of wall back from horizontal (90 = vertical),
    delta = wall friction, beta = backfill slope."""
    phi, d, b, a = (math.radians(x) for x in (phi_deg, delta_deg, beta_deg, alpha_deg))
    num = math.sin(a + phi) ** 2
    root = math.sqrt(math.sin(phi + d) * math.sin(phi - b) / (math.sin(a - d) * math.sin(a + b)))
    den = math.sin(a) ** 2 * math.sin(a - d) * (1 + root) ** 2
    return num / den


def cantilever_wall(family: str, H_m: float, phi_deg: float | None, gamma_soil_kN_per_m3: float | None,
                    q_allow_kPa: float | None, B_m: float, toe_m: float, t_base_m: float,
                    t_stem_m: float, q_surcharge_kPa: float = 0.0, method: str = "rankine",
                    delta_deg: float = 0.0, beta_deg: float = 0.0, mu_base: float | None = None,
                    include_passive: bool = False, D_front_m: float = 0.0) -> CalcResult:
    """Stability and stem forces for a cantilever wall with vertical stem and level/sloping backfill.

    H_m: total height from underside of base to top of retained soil. Pressure acts on the vertical
    virtual back through the heel. Soil on the heel is stabilising; soil on the toe is ignored.
    mu_base: base friction coefficient; if None, tan(2/3 phi') is used and stated as an assumption.
    """
    check_family(family)
    inputs = dict(family=family, H_m=H_m, phi_deg=phi_deg, gamma_soil_kN_per_m3=gamma_soil_kN_per_m3,
                  q_allow_kPa=q_allow_kPa, B_m=B_m, toe_m=toe_m, t_base_m=t_base_m, t_stem_m=t_stem_m,
                  q_surcharge_kPa=q_surcharge_kPa, method=method, delta_deg=delta_deg,
                  beta_deg=beta_deg, mu_base=mu_base, include_passive=include_passive, D_front_m=D_front_m)
    res = CalcResult("Cantilever retaining wall", family, inputs)
    for name, v in dict(phi_deg=phi_deg, gamma_soil_kN_per_m3=gamma_soil_kN_per_m3,
                        q_allow_kPa=q_allow_kPa).items():
        if v is None:
            res.required_inputs.append(name)
    if res.required_inputs:
        res.assumptions.append("Calculation stopped: required site inputs missing.")
        return res
    if method == "rankine":
        Ka = ka_rankine(phi_deg, beta_deg)
    elif method == "coulomb":
        Ka = ka_coulomb(phi_deg, delta_deg, beta_deg)
    else:
        raise ValueError("method must be 'rankine' or 'coulomb'")
    if mu_base is None:
        mu_base = math.tan(math.radians(2.0 / 3.0 * phi_deg))
        res.assumptions.append("Base friction mu = tan(2/3 phi') (cast-in-place on soil) — confirm with geotechnical engineer.")
    g = gamma_soil_kN_per_m3
    heel_m = B_m - toe_m - t_stem_m
    h_stem_m = H_m - t_base_m
    if heel_m < 0:
        raise ValueError("toe + stem exceed base width")
    res.assumptions += [
        f"{method.title()} active pressure on vertical plane through heel; horizontal component used"
        + (" (wall friction/slope components ignored for stability)." if method == "coulomb" or beta_deg else "."),
        "Groundwater below base (no water pressure) — confirm; drainage behind wall required.",
        "Soil over toe ignored; passive resistance " + ("included." if include_passive else "ignored."),
        "Concrete 25 kN/m3; per metre run.",
    ]
    # actions (characteristic, per m)
    Pa_soil_kN = 0.5 * Ka * g * H_m ** 2
    Pa_q_kN = Ka * q_surcharge_kPa * H_m
    Mo_soil_kNm = Pa_soil_kN * H_m / 3.0
    Mo_q_kNm = Pa_q_kN * H_m / 2.0
    W_stem = GAMMA_CONCRETE_kN_per_m3 * t_stem_m * h_stem_m
    W_base = GAMMA_CONCRETE_kN_per_m3 * B_m * t_base_m
    W_heel_soil = g * heel_m * h_stem_m
    W_q = q_surcharge_kPa * heel_m
    x_stem = toe_m + t_stem_m / 2.0
    x_base = B_m / 2.0
    x_heel = toe_m + t_stem_m + heel_m / 2.0
    Mr_G = W_stem * x_stem + W_base * x_base + W_heel_soil * x_heel
    V_G = W_stem + W_base + W_heel_soil
    Pp_kN = 0.5 * kp_rankine(phi_deg) * g * D_front_m ** 2 if include_passive else 0.0
    res.steps += [f"Ka = {Ka:.4f}; heel = {heel_m:.3f} m; stem height = {h_stem_m:.3f} m",
                  f"Pa(soil) = 0.5 Ka g H^2 = {Pa_soil_kN:.2f} kN/m at H/3; Pa(q) = Ka q H = {Pa_q_kN:.2f} kN/m at H/2",
                  f"Weights: stem {W_stem:.2f}, base {W_base:.2f}, heel soil {W_heel_soil:.2f}, surcharge on heel {W_q:.2f} kN/m"]

    if family == "EC":
        # EQU for overturning, GEO factored actions (DA1-C1 style) for sliding
        gG_stb, gG_dst, gQ = 0.9, 1.1, 1.5
        res.assumptions.append("EC: overturning EQU 0.9G stb / 1.1G dst / 1.5Q; sliding with 1.35G earth, 1.5Q, "
                               "resistance unfactored (DA1-C1 style). Verify national annex.")
        Mo = gG_dst * Mo_soil_kNm + gQ * Mo_q_kNm
        Mr = gG_stb * Mr_G
        H_d = 1.35 * Pa_soil_kN + 1.5 * Pa_q_kN
        R_d = mu_base * V_G + Pp_kN
        res.checks.append(Check("Overturning (EQU)", Mo, Mr, "kNm/m"))
        res.checks.append(Check("Sliding", H_d, R_d, "kN/m"))
    else:
        FS_ot, FS_sl = 2.0, 1.5
        res.assumptions.append(f"US: allowable-stress factors of safety, overturning >= {FS_ot}, sliding >= {FS_sl} "
                               "(common practice, IBC/ASCE references to be verified).")
        Mo = Mo_soil_kNm + Mo_q_kNm
        Mr = Mr_G
        res.checks.append(Check(f"Overturning (FS {FS_ot})", Mo * FS_ot, Mr, "kNm/m"))
        res.checks.append(Check(f"Sliding (FS {FS_sl})", (Pa_soil_kN + Pa_q_kN) * FS_sl,
                                mu_base * V_G + Pp_kN, "kN/m"))
    res.steps.append(f"M_overturning = {Mo:.2f} kNm/m; M_resisting = {Mr:.2f} kNm/m")

    # bearing (service, surcharge on heel included)
    V_s = V_G + W_q
    M_net = Mr_G + W_q * x_heel - Mo_soil_kNm - Mo_q_kNm
    x_R = M_net / V_s
    e_m = B_m / 2.0 - x_R
    if abs(e_m) <= B_m / 6.0:
        qmax = V_s / B_m * (1 + 6 * abs(e_m) / B_m)
        qmin = V_s / B_m * (1 - 6 * abs(e_m) / B_m)
    elif 0 < x_R < B_m:
        qmax = 2 * V_s / (3 * min(x_R, B_m - x_R))
        qmin = 0.0
    else:
        qmax, qmin = float("inf"), 0.0
    res.steps.append(f"Bearing: V = {V_s:.2f} kN/m, e = {e_m:.3f} m (B/6 = {B_m / 6:.3f}); "
                     f"q_max = {qmax:.1f}, q_min = {qmin:.1f} kPa")
    res.checks.append(Check("Bearing pressure (service)", qmax, q_allow_kPa, "kPa"))
    res.checks.append(Check("Eccentricity within middle third", abs(e_m), B_m / 6.0, "m"))

    # stem design forces at top of base
    gE, gQs = (1.35, 1.5) if family == "EC" else (1.6, 1.6)
    V_stem = gE * 0.5 * Ka * g * h_stem_m ** 2 + gQs * Ka * q_surcharge_kPa * h_stem_m
    M_stem = gE * Ka * g * h_stem_m ** 3 / 6.0 + gQs * Ka * q_surcharge_kPa * h_stem_m ** 2 / 2.0
    res.assumptions.append(f"Stem ULS factors: earth {gE}, surcharge {gQs}"
                           + (" (ASCE 7 lateral earth H factor 1.6)." if family == "US" else "."))
    res.steps.append(f"Stem base: V_d = {V_stem:.2f} kN/m, M_d = {M_stem:.2f} kNm/m")
    res.outputs.update(Ka=round(Ka, 4), Pa_soil_kN_per_m=round(Pa_soil_kN, 2), Pa_q_kN_per_m=round(Pa_q_kN, 2),
                       V_G_kN_per_m=round(V_G, 2), Mr_kNm_per_m=round(Mr_G, 2),
                       Mo_kNm_per_m=round(Mo_soil_kNm + Mo_q_kNm, 2), e_m=round(e_m, 3),
                       q_max_kPa=round(qmax, 1), q_min_kPa=round(qmin, 1), mu_base=round(mu_base, 3),
                       V_stem_design_kN_per_m=round(V_stem, 2), M_stem_design_kNm_per_m=round(M_stem, 2))
    return res


def earth_pressure(phi_deg: float | None, method: str = "rankine", delta_deg: float = 0.0,
                   beta_deg: float = 0.0, alpha_deg: float = 90.0, family: str = "EC") -> CalcResult:
    """Report Ka (Rankine or Coulomb) and Kp (Rankine)."""
    check_family(family)
    res = CalcResult("Earth pressure coefficients", family,
                     dict(phi_deg=phi_deg, method=method, delta_deg=delta_deg, beta_deg=beta_deg, alpha_deg=alpha_deg))
    if phi_deg is None:
        res.required_inputs.append("phi_deg")
        return res
    Ka = ka_rankine(phi_deg, beta_deg) if method == "rankine" else ka_coulomb(phi_deg, delta_deg, beta_deg, alpha_deg)
    res.assumptions.append("Cohesionless soil, drained parameters.")
    res.steps.append(f"Ka ({method}) = {Ka:.4f}; Kp (Rankine) = {kp_rankine(phi_deg):.4f}")
    res.outputs.update(Ka=round(Ka, 4), Kp=round(kp_rankine(phi_deg), 4))
    return res


COMMANDS = {"cantilever": cantilever_wall, "pressure": earth_pressure}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Toolkit retaining walls (DRAFT)")
    p.add_argument("command", choices=sorted(COMMANDS))
    p.add_argument("--input", required=True)
    p.add_argument("--out", required=True)
    add_name_arg(p)
    a = p.parse_args(argv)
    kwargs, extra = load_input_with_assumptions(a.input)
    kwargs.pop("command", None)
    res = COMMANDS[a.command](**kwargs).add_assumptions(extra)
    md = res.save(Path(a.out), a.name or f"retaining_{a.command}")
    print(f"{res.verdict}: {md}")
    if res.required_inputs:
        print("Required inputs:", ", ".join(res.required_inputs))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
