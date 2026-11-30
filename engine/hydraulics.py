"""Toolkit engine: hydraulics. DRAFT — must be reviewed and sealed by a licensed professional engineer before construction.

Stormwater (SI):
- rational method peak flow Q = C i A / 3.6e6  (i in mm/h, A in m2, Q in m3/s),
- Manning capacity of circular pipes (full and part-full) and rectangular/trapezoidal channels,
- pipe sizing from a standard diameter list,
- soakaway / retention volume for heavy tropical rainfall.
Rainfall intensity (design storm) and soil infiltration rate are REQUIRED site inputs.
The family argument is accepted for consistency; these hydraulic formulas are code-neutral.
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

STANDARD_DIAMETERS_mm = (100, 150, 225, 300, 375, 450, 525, 600, 675, 750, 900, 1050, 1200, 1350, 1500, 1800)


def rational_Q_m3_per_s(C: float, i_mm_per_h: float, A_m2: float) -> float:
    """Q = C i A with i converted mm/h -> m/s: Q = C * i/3.6e6 * A."""
    return C * i_mm_per_h * A_m2 / 3.6e6


def composite_C(areas: list[dict]) -> tuple[float, float]:
    """Area-weighted runoff coefficient from [{'A_m2':..., 'C':...}]. Returns (C, A_total_m2)."""
    A = sum(a["A_m2"] for a in areas)
    return sum(a["A_m2"] * a["C"] for a in areas) / A, A


def manning_Q(A_m2: float, P_m: float, S: float, n: float) -> float:
    """Manning: Q = (1/n) A R^(2/3) S^(1/2), R = A/P."""
    return A_m2 / n * (A_m2 / P_m) ** (2.0 / 3.0) * math.sqrt(S)


def circular_section(D_m: float, y_m: float) -> tuple[float, float]:
    """Area and wetted perimeter of a circular pipe flowing at depth y."""
    y_m = min(max(y_m, 0.0), D_m)
    theta = 2.0 * math.acos(1.0 - 2.0 * y_m / D_m)  # central angle
    A = D_m ** 2 / 8.0 * (theta - math.sin(theta))
    P = D_m * theta / 2.0
    return A, P


def pipe_full_Q(D_m: float, S: float, n: float) -> float:
    A, P = circular_section(D_m, D_m)
    return manning_Q(A, P, S, n)


def trapezoid_section(b_m: float, y_m: float, z: float = 0.0) -> tuple[float, float]:
    """Trapezoid bottom b, depth y, side slope z (H:V). z=0 gives a rectangle."""
    return (b_m + z * y_m) * y_m, b_m + 2.0 * y_m * math.sqrt(1 + z * z)


def _need(res: CalcResult, **vals) -> bool:
    res.required_inputs += [k for k, v in vals.items() if v is None]
    if res.required_inputs:
        res.assumptions.append("Calculation stopped: required site inputs missing.")
    return bool(res.required_inputs)


def rational(i_mm_per_h: float | None, areas: list[dict], family: str = "EC") -> CalcResult:
    """Peak runoff for catchment sub-areas [{'name','A_m2','C'}] at design intensity i (mm/h)."""
    check_family(family)
    res = CalcResult("Rational method peak runoff", family, dict(i_mm_per_h=i_mm_per_h, areas=areas))
    if _need(res, i_mm_per_h=i_mm_per_h):
        return res
    C, A = composite_C(areas)
    Q = rational_Q_m3_per_s(C, i_mm_per_h, A)
    res.assumptions += ["Rational method valid for small catchments (typically < ~80 ha); intensity for "
                        "duration = time of concentration and chosen return period supplied by user.",
                        "Runoff coefficients C supplied per surface."]
    res.steps += [f"C_composite = {C:.3f}; A = {A:.1f} m2",
                  f"Q = C i A / 3.6e6 = {C:.3f}*{i_mm_per_h}*{A:.1f}/3.6e6 = {Q:.4f} m3/s ({Q * 1e3:.1f} L/s)"]
    res.outputs.update(C=round(C, 4), A_m2=A, Q_m3_per_s=round(Q, 5), Q_L_per_s=round(Q * 1e3, 2))
    return res


def pipe_capacity(D_mm: float, S: float, n: float, Q_design_m3_per_s: float | None = None,
                  y_over_D: float = 1.0, family: str = "EC") -> CalcResult:
    """Manning capacity of a circular pipe at depth ratio y/D; optional check against design flow."""
    check_family(family)
    res = CalcResult("Pipe capacity (Manning)", family,
                     dict(D_mm=D_mm, S=S, n=n, Q_design_m3_per_s=Q_design_m3_per_s, y_over_D=y_over_D))
    D_m = D_mm / 1e3
    A, P = circular_section(D_m, y_over_D * D_m)
    Q = manning_Q(A, P, S, n)
    v = Q / A
    res.assumptions.append("Uniform steady flow; Manning n constant with depth.")
    res.steps.append(f"A = {A:.4f} m2, P = {P:.4f} m, R = {A / P:.4f} m; Q = {Q:.4f} m3/s; v = {v:.2f} m/s")
    if Q_design_m3_per_s is not None:
        res.checks.append(Check("Pipe flow vs capacity", Q_design_m3_per_s, Q, "m3/s"))
    res.outputs.update(Q_cap_m3_per_s=round(Q, 5), v_m_per_s=round(v, 3))
    return res


def channel_capacity(b_m: float, y_m: float, S: float, n: float, z: float = 0.0,
                     Q_design_m3_per_s: float | None = None, family: str = "EC") -> CalcResult:
    """Manning capacity of rectangular (z=0) or trapezoidal open channel."""
    check_family(family)
    res = CalcResult("Channel capacity (Manning)", family,
                     dict(b_m=b_m, y_m=y_m, S=S, n=n, z=z, Q_design_m3_per_s=Q_design_m3_per_s))
    A, P = trapezoid_section(b_m, y_m, z)
    Q = manning_Q(A, P, S, n)
    res.assumptions.append("Uniform flow at depth y (freeboard not included).")
    res.steps.append(f"A = {A:.4f} m2, P = {P:.4f} m; Q = {Q:.4f} m3/s; v = {Q / A:.2f} m/s")
    if Q_design_m3_per_s is not None:
        res.checks.append(Check("Channel flow vs capacity", Q_design_m3_per_s, Q, "m3/s"))
    res.outputs.update(Q_cap_m3_per_s=round(Q, 5), v_m_per_s=round(Q / A, 3))
    return res


def pipe_size(Q_design_m3_per_s: float, S: float, n: float, max_fill: float = 1.0,
              v_min_m_per_s: float = 0.6, family: str = "EC") -> CalcResult:
    """Smallest standard diameter whose capacity at y/D = max_fill carries Q; flags self-cleansing velocity."""
    check_family(family)
    res = CalcResult("Pipe sizing (Manning)", family,
                     dict(Q_design_m3_per_s=Q_design_m3_per_s, S=S, n=n, max_fill=max_fill, v_min_m_per_s=v_min_m_per_s))
    res.assumptions += [f"Standard diameters (mm): {STANDARD_DIAMETERS_mm}.",
                        f"Self-cleansing velocity target {v_min_m_per_s} m/s at full flow (check local authority)."]
    for D_mm in STANDARD_DIAMETERS_mm:
        D_m = D_mm / 1e3
        A, P = circular_section(D_m, max_fill * D_m)
        Q = manning_Q(A, P, S, n)
        if Q >= Q_design_m3_per_s:
            v_full = pipe_full_Q(D_m, S, n) / (math.pi * D_m ** 2 / 4)
            res.steps.append(f"D = {D_mm} mm: Q_cap = {Q:.4f} m3/s >= {Q_design_m3_per_s:.4f}; v_full = {v_full:.2f} m/s")
            res.checks.append(Check("Pipe flow vs capacity", Q_design_m3_per_s, Q, "m3/s"))
            res.checks.append(Check("Self-cleansing velocity", v_min_m_per_s, v_full, "m/s"))
            res.outputs.update(D_mm=D_mm, Q_cap_m3_per_s=round(Q, 5), v_full_m_per_s=round(v_full, 3))
            return res
    res.steps.append("No standard diameter is sufficient; use multiple pipes or a culvert/channel.")
    res.checks.append(Check("Pipe flow vs capacity", Q_design_m3_per_s, Q, "m3/s"))
    return res


def storage_volume(A_m2: float, C: float, storms: list[dict] | None,
                   infiltration_m_per_s: float | None = None, infil_area_m2: float = 0.0,
                   Q_out_m3_per_s: float = 0.0, safety_factor: float = 1.0,
                   provided_m3: float | None = None, family: str = "EC") -> CalcResult:
    """Soakaway / retention volume: max over storm durations of (inflow - outflow).

    storms: [{'duration_min':..., 'i_mm_per_h':...}] design IDF points for the chosen return period
    (REQUIRED — heavy tropical rainfall is site-specific). Inflow V_in = C i A t.
    Outflow = (infiltration rate / safety_factor * infil_area + Q_out) * t.
    Soakaway use requires infiltration_m_per_s from a site percolation test.
    """
    check_family(family)
    res = CalcResult("Soakaway / retention storage", family,
                     dict(A_m2=A_m2, C=C, storms=storms, infiltration_m_per_s=infiltration_m_per_s,
                          infil_area_m2=infil_area_m2, Q_out_m3_per_s=Q_out_m3_per_s,
                          safety_factor=safety_factor, provided_m3=provided_m3))
    need = {"storms (duration_min, i_mm_per_h)": storms or None}
    if infil_area_m2 > 0:
        need["infiltration_m_per_s"] = infiltration_m_per_s
    if _need(res, **need):
        return res
    q_inf = (infiltration_m_per_s or 0.0) / safety_factor * infil_area_m2
    res.assumptions += ["Simple mass balance; outflow constant over the storm; no initial losses.",
                        f"Infiltration factor of safety {safety_factor} applied to tested rate.",
                        "Storage starts empty (half-drain time to be checked separately)."]
    V_req, crit = 0.0, None
    for s in storms:
        t_s = s["duration_min"] * 60.0
        V_in = C * s["i_mm_per_h"] / 1e3 * (t_s / 3600.0) * A_m2
        V_out = (q_inf + Q_out_m3_per_s) * t_s
        V = V_in - V_out
        res.steps.append(f"D = {s['duration_min']} min, i = {s['i_mm_per_h']} mm/h: V_in = {V_in:.2f}, "
                         f"V_out = {V_out:.2f}, V = {V:.2f} m3")
        if V > V_req:
            V_req, crit = V, s["duration_min"]
    res.outputs.update(V_required_m3=round(V_req, 2), critical_duration_min=crit,
                       outflow_m3_per_s=round(q_inf + Q_out_m3_per_s, 6))
    if q_inf + Q_out_m3_per_s > 0 and V_req > 0:
        res.outputs["empty_time_h"] = round(V_req / (q_inf + Q_out_m3_per_s) / 3600.0, 2)
    if provided_m3 is not None:
        res.checks.append(Check("Storage volume", V_req, provided_m3, "m3"))
    return res


COMMANDS = {"rational": rational, "pipe": pipe_capacity, "channel": channel_capacity,
            "size": pipe_size, "storage": storage_volume}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Toolkit hydraulics / stormwater (DRAFT)")
    p.add_argument("command", choices=sorted(COMMANDS))
    p.add_argument("--input", required=True)
    p.add_argument("--out", required=True)
    add_name_arg(p)
    a = p.parse_args(argv)
    kwargs, extra = load_input_with_assumptions(a.input)
    kwargs.pop("command", None)
    res = COMMANDS[a.command](**kwargs).add_assumptions(extra)
    md = res.save(Path(a.out), a.name or f"hydraulics_{a.command}")
    print(f"{res.verdict}: {md}")
    if res.required_inputs:
        print("Required inputs:", ", ".join(res.required_inputs))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
