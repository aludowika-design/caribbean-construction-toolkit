"""Toolkit engine: 2D/3D frame analysis wrapper on PyNite (Pynite.FEModel3D).

DRAFT — must be reviewed and sealed by a licensed professional engineer before construction.
Internal units: kN, m (E in kN/m2, I in m4). Inputs use MPa and mm for properties.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.common import (DRAFT_STAMP, CalcResult, Check, add_name_arg, check_family,
                           load_input_with_assumptions)

SUPPORT_TYPES = {"fixed": [True] * 6, "pinned": [True, True, True, False, False, False],
                 "roller_y": [False, True, False, False, False, False]}
ASSUMPTIONS = ["Linear elastic first-order analysis (no P-Delta unless analysis='pdelta')",
               "Loads and combination factors are taken from the input (generate them with loads.py)",
               "Section/material properties as input; verify against manufacturer tables",
               "2D frames ('plane': 'XY') restrain out-of-plane DOFs DZ, RX, RY at every node",
               "Reactions listed only at the nodes named in 'supports' (the 2D out-of-plane "
               "restraints are modelling devices, not supports)",
               "Drift limit applied only to serviceability combinations: names containing 'SLS' or "
               "'serviceability' (case-insensitive) or listed in 'sls_combos'"]
SLS_TOKENS = ("sls", "serviceability")


def sls_combos(spec: dict) -> list[str]:
    """Serviceability combinations: explicitly flagged in spec['sls_combos'] or named SLS /
    serviceability. Only these get the drift-limit check."""
    flagged = set(spec.get("sls_combos") or [])
    unknown = flagged - set(spec.get("combos", {}))
    if unknown:
        raise ValueError(f"sls_combos not in combos: {sorted(unknown)}")
    return [c for c in spec.get("combos", {})
            if c in flagged or any(t in c.lower() for t in SLS_TOKENS)]


def mpa_to_kpa(v_MPa: float) -> float:
    return v_MPa * 1000.0


def mm4_to_m4(v_mm4: float) -> float:
    return v_mm4 * 1e-12


def mm2_to_m2(v_mm2: float) -> float:
    return v_mm2 * 1e-6


def build_model(spec: dict):
    """Create a Pynite FEModel3D from the JSON spec."""
    from Pynite import FEModel3D
    m = FEModel3D()
    for name, xyz in spec["nodes"].items():
        m.add_node(name, *[float(c) for c in xyz])
    for name, p in spec["materials"].items():
        m.add_material(name, mpa_to_kpa(p["E_MPa"]), mpa_to_kpa(p["G_MPa"]), p.get("nu", 0.3),
                       p.get("rho_kg_m3", 0.0) * 9.81e-3)
    for name, s in spec["sections"].items():
        m.add_section(name, mm2_to_m2(s["A_mm2"]), mm4_to_m4(s["Iy_mm4"]), mm4_to_m4(s["Iz_mm4"]),
                      mm4_to_m4(s["J_mm4"]))
    for mem in spec["members"]:
        m.add_member(mem["name"], mem["i"], mem["j"], mem["material"], mem["section"])
        if mem.get("releases"):
            m.def_releases(mem["name"], **mem["releases"])
    for node, sup in spec["supports"].items():
        flags = SUPPORT_TYPES[sup] if isinstance(sup, str) else list(sup)
        m.def_support(node, *flags)
    if spec.get("plane") == "XY":
        for node in spec["nodes"]:
            n = m.nodes[node]
            m.def_support(node, n.support_DX, n.support_DY, True, True, True, n.support_RZ)
    for ld in spec.get("node_loads", []):
        m.add_node_load(ld["node"], ld["dir"], float(ld["P_kN"]), case=ld["case"])
    for ld in spec.get("member_loads", []):
        w = float(ld["w_kN_per_m"])
        m.add_member_dist_load(ld["member"], ld["dir"], w, float(ld.get("w2_kN_per_m", w)), case=ld["case"])
    for name, factors in spec["combos"].items():
        m.add_load_combo(name, factors)
    return m


def collect_results(m, spec: dict) -> dict:
    """Member force envelopes, reactions and displacements per combo."""
    res = {"members": [], "reactions": [], "displacements": [], "drifts": []}
    for combo in spec["combos"]:
        for name, mem in m.members.items():
            res["members"].append({
                "combo": combo, "member": name,
                "N_max_kN": mem.max_axial(combo), "N_min_kN": mem.min_axial(combo),
                "Vy_absmax_kN": max(abs(mem.max_shear("Fy", combo)), abs(mem.min_shear("Fy", combo))),
                "Vz_absmax_kN": max(abs(mem.max_shear("Fz", combo)), abs(mem.min_shear("Fz", combo))),
                "Mz_absmax_kNm": max(abs(mem.max_moment("Mz", combo)), abs(mem.min_moment("Mz", combo))),
                "My_absmax_kNm": max(abs(mem.max_moment("My", combo)), abs(mem.min_moment("My", combo)))})
        for name, n in m.nodes.items():
            res["displacements"].append({"combo": combo, "node": name, "DX_mm": n.DX[combo] * 1000,
                                         "DY_mm": n.DY[combo] * 1000, "DZ_mm": n.DZ[combo] * 1000})
            if name in spec.get("supports", {}):
                res["reactions"].append({"combo": combo, "node": name, "FX_kN": n.RxnFX[combo],
                                         "FY_kN": n.RxnFY[combo], "FZ_kN": n.RxnFZ[combo],
                                         "MZ_kNm": n.RxnMZ[combo]})
        for node, h_m in spec.get("drift_nodes", {}).items():
            dx_mm = m.nodes[node].DX[combo] * 1000
            res["drifts"].append({"combo": combo, "node": node, "height_m": h_m, "DX_mm": dx_mm,
                                  "drift_ratio": abs(dx_mm) / (h_m * 1000)})
    for group in res.values():
        for row in group:
            for k, v in row.items():
                if isinstance(v, float):
                    row[k] = round(v, 4)
    return res


def plot_frame(m, path: Path, title: str = "Frame") -> Path:
    """Matplotlib elevation (X-Y) of the frame with node and member labels."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(8, 6))
    for name, mem in m.members.items():
        xs, ys = [mem.i_node.X, mem.j_node.X], [mem.i_node.Y, mem.j_node.Y]
        ax.plot(xs, ys, "k-", lw=2)
        ax.text(sum(xs) / 2, sum(ys) / 2, name, color="blue", fontsize=8)
    for name, n in m.nodes.items():
        ax.plot(n.X, n.Y, "o", color="red" if n.support_DY else "black")
        ax.text(n.X, n.Y, f" {name}", fontsize=8)
    ax.set_aspect("equal")
    ax.set_xlabel("X [m]")
    ax.set_ylabel("Y [m]")
    ax.set_title(f"{title}\n{DRAFT_STAMP}", fontsize=8)
    fig.savefig(path, dpi=120)
    plt.close(fig)
    return path


def missing_inputs(spec: dict) -> list[str]:
    return [k for k in ("nodes", "materials", "sections", "members", "supports", "combos") if not spec.get(k)]


def analyze(spec: dict, family: str = "EC") -> tuple[CalcResult, object]:
    """Run the analysis; returns (CalcResult, model or None)."""
    check_family(family)
    r = CalcResult(f"Frame analysis ({family})", family,
                   {k: spec.get(k) for k in ("nodes", "supports", "combos", "plane")},
                   assumptions=list(ASSUMPTIONS))
    r.required_inputs = missing_inputs(spec)
    if r.required_inputs:
        return r, None
    m = build_model(spec)
    if spec.get("analysis") == "pdelta":
        m.analyze_PDelta()
    else:
        m.analyze(check_statics=False)
    r.outputs = collect_results(m, spec)
    r.steps.append(f"Analysed {len(m.nodes)} nodes, {len(m.members)} members, {len(spec['combos'])} combos")
    limit = spec.get("drift_limit_ratio")
    sls = sls_combos(spec)
    r.outputs["sls_combos"] = sls
    if limit and r.outputs["drifts"]:
        r.steps.append(f"Drift limit {limit} checked for serviceability combos only: {sls or 'none'}; "
                       "drifts of strength combos are reported but not checked")
        for d in r.outputs["drifts"]:
            if d["combo"] in sls:
                r.checks.append(Check(f"Drift {d['node']} {d['combo']}", d["drift_ratio"], float(limit), "-"))
        if not sls:
            r.required_inputs.append("sls_combos (serviceability combination(s) for the drift check; "
                                     "name them 'SLS ...' or list them)")
    if r.outputs["drifts"] and not limit:
        r.required_inputs.append("drift_limit_ratio (from governing code / project criteria)")
    return r, m


def write_tables(r: CalcResult, out: Path, prefix: str = "frame") -> None:
    """CSV tables <prefix>_<table>.csv with draft stamp and assumptions in header comment lines."""
    for key, rows in r.outputs.items():
        if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
            continue
        with open(out / f"{prefix}_{key}.csv", "w", newline="", encoding="utf-8") as f:
            f.write(f"# {DRAFT_STAMP}\n# Assumptions: {'; '.join(r.assumptions)}\n")
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Frame analysis (PyNite)")
    ap.add_argument("command", choices=["analyze"])
    ap.add_argument("--input", required=True)
    ap.add_argument("--out", required=True)
    add_name_arg(ap)
    a = ap.parse_args(argv)
    spec, extra = load_input_with_assumptions(a.input)
    out = Path(a.out)
    r, m = analyze(spec, spec.get("family", "EC"))
    r.add_assumptions(extra)
    print(r.save(out, a.name or "frame_analysis"))
    if m is not None:
        write_tables(r, out, a.name or "frame")
        print(plot_frame(m, out / f"{a.name or 'frame'}.png", r.title))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
