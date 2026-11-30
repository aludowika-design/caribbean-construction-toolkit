"""Toolkit engine: foundations. DRAFT — must be reviewed and sealed by a licensed professional engineer before construction.

Pad and strip footings:
- plan sizing for allowable bearing pressure (q_allow_kPa is a REQUIRED site input),
- one-way shear, punching shear and flexural reinforcement (EC2 or ACI 318),
- overturning / sliding / uplift stability under wind.

Simplifications (also written into every result's assumptions):
- concentric square/rectangular pad on uniform soil pressure for the strength checks;
- moments only enter the service bearing check (trapezoidal / triangular pressure);
- no shear reinforcement; slab-like footing behaviour.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.common import UNVERIFIED, CalcResult, Check, check_family, add_name_arg, load_input_with_assumptions

GAMMA_CONCRETE_kN_per_m3 = 25.0


# ---------------------------------------------------------------- materials
def fctm_MPa(fck_MPa: float) -> float:
    """EC2 mean tensile strength for classes <= C50/60: 0.30 fck^(2/3)."""
    return 0.30 * fck_MPa ** (2.0 / 3.0)


def flexure_steel_EC_mm2(M_kNm: float, b_mm: float, d_mm: float, fck_MPa: float, fyk_MPa: float) -> float:
    """EC2 rectangular stress block, singly reinforced: z = d(0.5+sqrt(0.25-K/1.134)) <= 0.95d."""
    M_Nmm = M_kNm * 1e6
    K = M_Nmm / (b_mm * d_mm ** 2 * fck_MPa)
    if K > 0.167:
        raise ValueError(f"K = {K:.3f} > 0.167: compression steel required, increase depth")
    z_mm = min(d_mm * (0.5 + math.sqrt(0.25 - K / 1.134)), 0.95 * d_mm)
    return M_Nmm / (0.87 * fyk_MPa * z_mm)


def flexure_steel_US_mm2(Mu_kNm: float, b_mm: float, d_mm: float, fc_MPa: float, fy_MPa: float,
                         phi: float = 0.9) -> float:
    """ACI Whitney block: Mu = phi As fy (d - a/2), a = As fy / (0.85 fc b). Solved as quadratic."""
    Mu_Nmm = Mu_kNm * 1e6
    Rn_MPa = Mu_Nmm / (phi * b_mm * d_mm ** 2)
    term = 1.0 - 2.0 * Rn_MPa / (0.85 * fc_MPa)
    if term < 0:
        raise ValueError("section too shallow for Mu, increase depth")
    rho = 0.85 * fc_MPa / fy_MPa * (1.0 - math.sqrt(term))
    return rho * b_mm * d_mm


def min_steel_mm2(family: str, b_mm: float, h_mm: float, d_mm: float, fck_MPa: float, fy_MPa: float) -> float:
    """EC2: max(0.26 fctm/fyk, 0.0013) b d.  ACI footing/slab: 0.0018 b h (Grade 420)."""
    if family == "EC":
        return max(0.26 * fctm_MPa(fck_MPa) / fy_MPa, 0.0013) * b_mm * d_mm
    return 0.0018 * b_mm * h_mm


def shear_capacity_EC_kN(b_mm: float, d_mm: float, fck_MPa: float, As_mm2: float) -> float:
    """EC2 VRd,c = max(CRd,c k (100 rho fck)^(1/3), vmin) b d, CRd,c = 0.18/1.5."""
    k = min(1.0 + math.sqrt(200.0 / d_mm), 2.0)
    rho = min(As_mm2 / (b_mm * d_mm), 0.02)
    v_MPa = 0.18 / 1.5 * k * (100.0 * rho * fck_MPa) ** (1.0 / 3.0)
    vmin_MPa = 0.035 * k ** 1.5 * math.sqrt(fck_MPa)
    return max(v_MPa, vmin_MPa) * b_mm * d_mm / 1e3


def shear_capacity_US_kN(b_mm: float, d_mm: float, fc_MPa: float, phi: float = 0.75) -> float:
    """ACI simplified one-way shear phi Vc = phi 0.17 lambda sqrt(fc) b d (lambda = 1)."""
    return phi * 0.17 * math.sqrt(fc_MPa) * b_mm * d_mm / 1e3


def punching_stress_capacity_US_MPa(fc_MPa: float, cx_mm: float, cy_mm: float, d_mm: float,
                                    b0_mm: float, alpha_s: float = 40.0, phi: float = 0.75) -> float:
    """ACI two-way: phi * min(0.33, 0.17(1+2/beta), 0.083(2+alpha_s d/b0)) sqrt(fc)."""
    beta = max(cx_mm, cy_mm) / min(cx_mm, cy_mm)
    coef = min(0.33, 0.17 * (1 + 2 / beta), 0.083 * (2 + alpha_s * d_mm / b0_mm))
    return phi * coef * math.sqrt(fc_MPa)


# ---------------------------------------------------------------- bearing
def bearing_pressure_kPa(N_kN: float, B_m: float, L_m: float, M_kNm: float = 0.0) -> tuple[float, float]:
    """Max/min service pressure with uniaxial moment about the axis parallel to B (eccentricity along L).

    e <= L/6: q = N/A (1 +/- 6e/L).  e > L/6: triangular, qmax = 2N/(3 B (L/2 - e)), qmin = 0.
    """
    A_m2 = B_m * L_m
    if N_kN <= 0:
        raise ValueError("net vertical load must be compressive for bearing check")
    e_m = abs(M_kNm) / N_kN
    if e_m <= L_m / 6.0:
        return N_kN / A_m2 * (1 + 6 * e_m / L_m), N_kN / A_m2 * (1 - 6 * e_m / L_m)
    if e_m >= L_m / 2.0:
        return float("inf"), 0.0
    return 2 * N_kN / (3 * B_m * (L_m / 2.0 - e_m)), 0.0


def _missing(res: CalcResult, **vals) -> bool:
    for name, v in vals.items():
        if v is None:
            res.required_inputs.append(name)
    return bool(res.required_inputs)


def _round_up(x: float, step: float) -> float:
    return math.ceil(x / step - 1e-9) * step


# ---------------------------------------------------------------- pad footing
def pad_footing(family: str, N_G_kN: float, N_Q_kN: float, q_allow_kPa: float | None,
                cx_mm: float = 400.0, cy_mm: float = 400.0, h_mm: float = 600.0,
                cover_mm: float = 50.0, bar_mm: float = 16.0, fck_MPa: float = 30.0,
                fy_MPa: float = 500.0, M_kNm: float = 0.0, B_m: float | None = None,
                soil_over_m: float = 0.0, gamma_soil_kN_per_m3: float | None = None,
                size_step_m: float = 0.05, target_util: float = 0.90,
                max_size_steps: int = 100) -> CalcResult:
    """Square pad footing under a centric column: size for bearing, then shear, punching and flexure.

    If B_m is None the pad is auto-sized: smallest B (step size_step_m) for which the governing
    utilisation of ALL checks is <= target_util (default 0.90, a design margin below the 0.95
    CHECK band). If plan size alone cannot reach it (depth-governed shear/punching), B is sized
    for bearing at target_util and the result says to increase h_mm.

    N_G_kN/N_Q_kN are characteristic (unfactored) permanent/variable column loads.
    q_allow_kPa is the allowable (service) net bearing pressure from the geotechnical report.
    """
    check_family(family)
    inputs = dict(family=family, N_G_kN=N_G_kN, N_Q_kN=N_Q_kN, q_allow_kPa=q_allow_kPa, cx_mm=cx_mm,
                  cy_mm=cy_mm, h_mm=h_mm, cover_mm=cover_mm, bar_mm=bar_mm, fck_MPa=fck_MPa,
                  fy_MPa=fy_MPa, M_kNm=M_kNm, B_m=B_m, soil_over_m=soil_over_m,
                  gamma_soil_kN_per_m3=gamma_soil_kN_per_m3,
                  target_util=target_util if B_m is None else None)
    res = CalcResult("Pad footing design", family, inputs)
    need = {"q_allow_kPa": q_allow_kPa}
    if soil_over_m > 0:
        need["gamma_soil_kN_per_m3"] = gamma_soil_kN_per_m3
    if _missing(res, **need):
        res.assumptions.append("Calculation stopped: required site inputs missing.")
        return res
    gs = gamma_soil_kN_per_m3 or 0.0
    h_m = h_mm / 1e3
    w_self_kPa = GAMMA_CONCRETE_kN_per_m3 * h_m + gs * soil_over_m
    res.assumptions += [
        "Square pad, column centric; uniform soil pressure for strength checks.",
        f"Footing self-weight {GAMMA_CONCRETE_kN_per_m3} kN/m3 concrete plus soil over footing included in bearing.",
        "Bearing check uses characteristic (service) loads against allowable pressure.",
        "Strength checks use net factored pressure (self-weight cancels its own shear/moment).",
        "No shear reinforcement; single layer each way at depth d = h - cover - bar.",
    ]
    if family == "EC":
        gG, gQ = 1.35, 1.5
        res.assumptions.append("EC ULS factors 1.35G + 1.5Q (EN 1990 STR, eq. 6.10).")
    else:
        gG, gQ = 1.2, 1.6
        res.assumptions.append("US strength factors 1.2D + 1.6L (ASCE 7 basic combination).")

    N_sls_kN = N_G_kN + N_Q_kN
    q_net_avail_kPa = q_allow_kPa - w_self_kPa
    if q_net_avail_kPa <= 0:
        raise ValueError("allowable pressure is exhausted by footing self-weight")
    args = (family, N_G_kN, N_Q_kN, q_allow_kPa, cx_mm, cy_mm, h_mm, cover_mm, bar_mm, fck_MPa,
            fy_MPa, M_kNm, w_self_kPa, gG, gQ)
    if B_m is not None:
        _pad_at_B(res, B_m, *args)
        return res
    # ---- auto-sizing to a target utilisation (design margin below the 0.95 CHECK band)
    target = float(target_util)
    B0 = _round_up(math.sqrt(N_sls_kN / (target * q_net_avail_kPa)), size_step_m)
    while bearing_pressure_kPa(N_sls_kN + w_self_kPa * B0 ** 2, B0, B0, M_kNm)[0] > target * q_allow_kPa:
        B0 += size_step_m
    base_assumptions = list(res.assumptions)
    chosen = None
    B_try = B0
    for _ in range(max_size_steps):
        trial = CalcResult(res.title, family, dict(inputs), list(base_assumptions))
        try:
            _pad_at_B(trial, B_try, *args)
        except ValueError:      # section too shallow for flexure: larger B only makes it worse
            break
        if max(c.utilization for c in trial.checks) <= target:
            chosen = trial
            break
        B_try = round(B_try + size_step_m, 6)
    note = (f"Auto-sizing: B is the smallest plan size (step {size_step_m} m) giving governing "
            f"utilisation <= {target:.2f} (target margin, keeps the result clear of the 0.95 "
            "CHECK band); user may override target_util or give B_m.")
    if chosen is None:
        chosen = CalcResult(res.title, family, dict(inputs), list(base_assumptions))
        _pad_at_B(chosen, B0, *args)
        gov = max(chosen.checks, key=lambda c: c.utilization)
        note += (f" Target NOT reachable by plan size alone up to {max_size_steps} steps (governing: "
                 f"{gov.name}, util {gov.utilization:.2f}): B sized for bearing only; increase h_mm.")
    chosen.assumptions.append(note)
    chosen.outputs["target_util"] = target
    return chosen


def _pad_at_B(res: CalcResult, B_m: float, family: str, N_G_kN: float, N_Q_kN: float,
              q_allow_kPa: float, cx_mm: float, cy_mm: float, h_mm: float, cover_mm: float,
              bar_mm: float, fck_MPa: float, fy_MPa: float, M_kNm: float, w_self_kPa: float,
              gG: float, gQ: float) -> CalcResult:
    """Bearing, flexure, one-way shear and punching checks of a square pad of side B_m."""
    N_sls_kN = N_G_kN + N_Q_kN
    A_m2 = B_m * B_m
    N_tot_kN = N_sls_kN + w_self_kPa * A_m2
    qmax_kPa, qmin_kPa = bearing_pressure_kPa(N_tot_kN, B_m, B_m, M_kNm)
    res.steps += [f"N_sls = {N_sls_kN:.1f} kN; self-weight+overburden = {w_self_kPa:.2f} kPa",
                  f"B = {B_m:.2f} m (A = {A_m2:.2f} m2); q_max = {qmax_kPa:.1f} kPa, q_min = {qmin_kPa:.1f} kPa"]
    res.checks.append(Check("Bearing pressure (service)", qmax_kPa, q_allow_kPa, "kPa"))

    N_Ed_kN = gG * N_G_kN + gQ * N_Q_kN
    q_u_kPa = N_Ed_kN / A_m2
    d_mm = h_mm - cover_mm - bar_mm  # mean of two layers ~ h - c - 1.0 bar
    B_mm = B_m * 1e3
    c_mm = max(cx_mm, cy_mm)
    a_m = (B_m - c_mm / 1e3) / 2.0
    res.steps += [f"N_Ed = {gG}*{N_G_kN} + {gQ}*{N_Q_kN} = {N_Ed_kN:.1f} kN; q_u = {q_u_kPa:.1f} kPa",
                  f"d = {d_mm:.0f} mm; cantilever from column face a = {a_m:.3f} m"]
    _strength_checks(res, family, q_u_kPa, B_m, a_m, d_mm, h_mm, fck_MPa, fy_MPa)

    # punching
    d_m = d_mm / 1e3
    cx_m, cy_m = cx_mm / 1e3, cy_mm / 1e3
    if family == "EC":
        # basic control perimeter at 2d (rounded corners)
        u_m = 2 * (cx_m + cy_m) + 4 * math.pi * d_m
        A_in_m2 = cx_m * cy_m + 2 * 2 * d_m * (cx_m + cy_m) + math.pi * (2 * d_m) ** 2
        V_red_kN = N_Ed_kN - q_u_kPa * min(A_in_m2, A_m2)
        v_Ed_MPa = V_red_kN * 1e3 / (u_m * 1e3 * d_mm)
        As_prov = res.outputs["As_req_mm2_per_m"]
        v_Rd_MPa = shear_capacity_EC_kN(1000.0, d_mm, fck_MPa, As_prov) * 1e3 / (1000.0 * d_mm)
        res.steps.append(f"Punching at 2d: u1 = {u_m:.3f} m, V_Ed,red = {V_red_kN:.1f} kN, "
                         f"v_Ed = {v_Ed_MPa:.3f} MPa, v_Rd,c = {v_Rd_MPa:.3f} MPa (no 2d/a enhancement)")
        res.checks.append(Check("Punching shear at 2d", v_Ed_MPa, v_Rd_MPa, "MPa"))
    else:
        b0_m = 2 * (cx_m + d_m) + 2 * (cy_m + d_m)
        A_in_m2 = (cx_m + d_m) * (cy_m + d_m)
        Vu_kN = N_Ed_kN - q_u_kPa * min(A_in_m2, A_m2)
        vu_MPa = Vu_kN * 1e3 / (b0_m * 1e3 * d_mm)
        phi_vc = punching_stress_capacity_US_MPa(fck_MPa, cx_mm, cy_mm, d_mm, b0_m * 1e3)
        res.steps.append(f"Punching at d/2: b0 = {b0_m:.3f} m, Vu = {Vu_kN:.1f} kN, "
                         f"vu = {vu_MPa:.3f} MPa, phi vc = {phi_vc:.3f} MPa")
        res.checks.append(Check("Punching shear at d/2", vu_MPa, phi_vc, "MPa"))
    res.outputs.update(B_m=round(B_m, 3), h_mm=h_mm, d_mm=d_mm, N_Ed_kN=round(N_Ed_kN, 1),
                       q_u_kPa=round(q_u_kPa, 1), q_max_sls_kPa=round(qmax_kPa, 1))
    return res


def _strength_checks(res: CalcResult, family: str, q_u_kPa: float, b_m: float, a_m: float,
                     d_mm: float, h_mm: float, fck_MPa: float, fy_MPa: float) -> None:
    """Flexure at column/wall face and one-way shear at d from face, per metre width."""
    M_kNm_per_m = q_u_kPa * a_m ** 2 / 2.0
    if family == "EC":
        As_mm2 = flexure_steel_EC_mm2(M_kNm_per_m, 1000.0, d_mm, fck_MPa, fy_MPa)
    else:
        As_mm2 = flexure_steel_US_mm2(M_kNm_per_m, 1000.0, d_mm, fck_MPa, fy_MPa)
    As_min = min_steel_mm2(family, 1000.0, h_mm, d_mm, fck_MPa, fy_MPa)
    As_req = max(As_mm2, As_min)
    res.steps.append(f"M_face = q_u a^2/2 = {M_kNm_per_m:.1f} kNm/m; As = {As_mm2:.0f}, "
                     f"As,min = {As_min:.0f} -> As,req = {As_req:.0f} mm2/m")
    shear_arm_m = max(a_m - d_mm / 1e3, 0.0)
    V_kN_per_m = q_u_kPa * shear_arm_m
    if family == "EC":
        V_cap = shear_capacity_EC_kN(1000.0, d_mm, fck_MPa, As_req)
    else:
        V_cap = shear_capacity_US_kN(1000.0, d_mm, fck_MPa)
    res.steps.append(f"One-way shear at d from face: V = {V_kN_per_m:.1f} kN/m, capacity = {V_cap:.1f} kN/m")
    res.checks.append(Check("One-way shear at d from face", V_kN_per_m, V_cap, "kN/m"))
    res.outputs.update(M_face_kNm_per_m=round(M_kNm_per_m, 2), As_req_mm2_per_m=round(As_req, 0),
                       V_d_kN_per_m=round(V_kN_per_m, 2), V_cap_kN_per_m=round(V_cap, 2))


# ---------------------------------------------------------------- strip footing
def strip_footing(family: str, w_G_kN_per_m: float, w_Q_kN_per_m: float, q_allow_kPa: float | None,
                  wall_mm: float = 200.0, h_mm: float = 400.0, cover_mm: float = 50.0,
                  bar_mm: float = 12.0, fck_MPa: float = 30.0, fy_MPa: float = 500.0,
                  B_m: float | None = None, size_step_m: float = 0.05) -> CalcResult:
    """Continuous strip under a wall, per metre run: width for bearing, transverse flexure and shear."""
    check_family(family)
    inputs = dict(family=family, w_G_kN_per_m=w_G_kN_per_m, w_Q_kN_per_m=w_Q_kN_per_m,
                  q_allow_kPa=q_allow_kPa, wall_mm=wall_mm, h_mm=h_mm, cover_mm=cover_mm,
                  bar_mm=bar_mm, fck_MPa=fck_MPa, fy_MPa=fy_MPa, B_m=B_m)
    res = CalcResult("Strip footing design", family, inputs)
    if _missing(res, q_allow_kPa=q_allow_kPa):
        res.assumptions.append("Calculation stopped: required site inputs missing.")
        return res
    gG, gQ = (1.35, 1.5) if family == "EC" else (1.2, 1.6)
    res.assumptions += ["Concentric wall load, per metre run; uniform soil pressure.",
                        f"ULS factors {gG}G + {gQ}Q.", "Footing self-weight 25 kN/m3 included in bearing."]
    w_self_kPa = GAMMA_CONCRETE_kN_per_m3 * h_mm / 1e3
    w_sls = w_G_kN_per_m + w_Q_kN_per_m
    if B_m is None:
        B_m = max(_round_up(w_sls / (q_allow_kPa - w_self_kPa), size_step_m), wall_mm / 1e3)
    q_sls_kPa = w_sls / B_m + w_self_kPa
    res.steps.append(f"B = {B_m:.2f} m; q = {q_sls_kPa:.1f} kPa")
    res.checks.append(Check("Bearing pressure (service)", q_sls_kPa, q_allow_kPa, "kPa"))
    w_Ed = gG * w_G_kN_per_m + gQ * w_Q_kN_per_m
    q_u_kPa = w_Ed / B_m
    d_mm = h_mm - cover_mm - bar_mm / 2.0
    a_m = (B_m - wall_mm / 1e3) / 2.0
    res.steps.append(f"w_Ed = {w_Ed:.1f} kN/m; q_u = {q_u_kPa:.1f} kPa; d = {d_mm:.0f} mm; a = {a_m:.3f} m")
    _strength_checks(res, family, q_u_kPa, 1.0, a_m, d_mm, h_mm, fck_MPa, fy_MPa)
    res.outputs.update(B_m=round(B_m, 3), q_sls_kPa=round(q_sls_kPa, 1), q_u_kPa=round(q_u_kPa, 1))
    return res


# ---------------------------------------------------------------- stability
def footing_stability(family: str, B_m: float, L_m: float, G_kN: float, uplift_W_kN: float = 0.0,
                      H_W_kN: float = 0.0, M_W_kNm: float = 0.0, mu_base: float | None = None,
                      lever_H_m: float = 0.0, q_allow_kPa: float | None = None) -> CalcResult:
    """Overturning, sliding and uplift of a footing under wind.

    G_kN: total permanent stabilising load (structure + footing + soil over).
    uplift_W_kN: characteristic wind uplift; H_W_kN: wind shear at top of footing applied at lever_H_m
    above the base; M_W_kNm: wind moment at the top of footing. mu_base: base friction coefficient
    (from geotechnical report — REQUIRED). Overturning is about the toe edge along L.
    """
    check_family(family)
    inputs = dict(family=family, B_m=B_m, L_m=L_m, G_kN=G_kN, uplift_W_kN=uplift_W_kN, H_W_kN=H_W_kN,
                  M_W_kNm=M_W_kNm, mu_base=mu_base, lever_H_m=lever_H_m, q_allow_kPa=q_allow_kPa)
    res = CalcResult("Footing stability under wind", family, inputs)
    if _missing(res, mu_base=mu_base):
        res.assumptions.append("Calculation stopped: required site inputs missing.")
        return res
    if family == "EC":
        gG_stb, gW = 0.9, 1.5
        res.assumptions.append("EC EQU-style factors: 0.9 G favourable, 1.5 W destabilising (EN 1990 Table A1.2(A); verify NA).")
    else:
        gG_stb, gW = 0.9, 1.0
        res.assumptions.append("US strength combination 0.9D + 1.0W (ASCE 7).")
    if family == "EC":
        res.assumptions.append("Wind actions are characteristic values supplied by the user (site wind "
                               "speed not assumed).")
    else:
        res.assumptions.append("Wind actions are strength-level (ASCE 7) values supplied by the user, "
                               "used with 1.0W (site wind speed not assumed).")
    V_stb_kN = gG_stb * G_kN
    V_dst_kN = gW * uplift_W_kN
    Mo_kNm = gW * (M_W_kNm + H_W_kN * lever_H_m) + V_dst_kN * L_m / 2.0
    Mr_kNm = V_stb_kN * L_m / 2.0
    res.steps += [f"Stabilising V = {gG_stb}*{G_kN} = {V_stb_kN:.1f} kN; uplift = {V_dst_kN:.1f} kN",
                  f"M_overturning (about toe) = {Mo_kNm:.1f} kNm; M_resisting = {Mr_kNm:.1f} kNm"]
    res.checks.append(Check("Uplift", V_dst_kN, V_stb_kN, "kN"))
    res.checks.append(Check("Overturning", Mo_kNm, Mr_kNm, "kNm"))
    F_res_kN = mu_base * max(V_stb_kN - V_dst_kN, 0.0)
    res.checks.append(Check("Sliding", gW * H_W_kN, F_res_kN, "kN"))
    res.steps.append(f"Sliding resistance = mu (V_stb - uplift) = {F_res_kN:.1f} kN vs {gW * H_W_kN:.1f} kN")
    if q_allow_kPa is not None:
        N_kN = G_kN - uplift_W_kN
        M_kNm = M_W_kNm + H_W_kN * lever_H_m
        if N_kN > 0:
            qmax, _ = bearing_pressure_kPa(N_kN, B_m, L_m, M_kNm)
            res.checks.append(Check("Bearing under wind (service)", qmax, q_allow_kPa, "kPa"))
    res.outputs.update(V_stb_kN=round(V_stb_kN, 2), Mo_kNm=round(Mo_kNm, 2), Mr_kNm=round(Mr_kNm, 2),
                       sliding_resistance_kN=round(F_res_kN, 2))
    return res


# ---------------------------------------------------------------- CLI
COMMANDS = {"pad": pad_footing, "strip": strip_footing, "stability": footing_stability}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Toolkit foundations (DRAFT)")
    p.add_argument("command", choices=sorted(COMMANDS))
    p.add_argument("--input", required=True, help="JSON file with keyword arguments")
    p.add_argument("--out", required=True, help="output directory")
    add_name_arg(p)
    a = p.parse_args(argv)
    kwargs, extra = load_input_with_assumptions(a.input)
    kwargs.pop("command", None)
    res = COMMANDS[a.command](**kwargs).add_assumptions(extra)
    md = res.save(Path(a.out), a.name or f"footing_{a.command}")
    print(f"{res.verdict}: {md}")
    if res.required_inputs:
        print("Required inputs:", ", ".join(res.required_inputs))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
