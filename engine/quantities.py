"""Toolkit engine: quantities (take-off, IFC quantities, bar bending schedule).

DRAFT — must be reviewed and sealed by a licensed professional engineer before construction.

CLI:
  python engine/quantities.py takeoff --input elements.json --out <dir>
  python engine/quantities.py ifc     --input {"ifc_path": "..."} --out <dir>
  python engine/quantities.py bbs     --input bars.json --out <dir>
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.common import (DRAFT_STAMP, UNVERIFIED, CalcResult, Check, add_name_arg,  # noqa: E402
                           load_input_with_assumptions)

STEEL_MASS_FACTOR = 0.00617  # kg/m per mm^2 of d^2 (d in mm): m = 0.00617 d^2 kg/m
BOQ_COLUMNS = ["item", "code", "description", "unit", "qty"]
GROUND_SLAB_KINDS = ("ground_slab", "slab_on_grade")
SPACING_CLAUSE = "typical rule, " + UNVERIFIED


# ---------------------------------------------------------------- take-off
def concrete_volume_m3(L_m: float, B_m: float, H_m: float, count: int = 1) -> float:
    """Prismatic element volume."""
    return L_m * B_m * H_m * count


def formwork_area_m2(kind: str, L_m: float, B_m: float, H_m: float, count: int = 1) -> float:
    """Contact formwork area for simple elements.

    slab: soffit L*B; beam: soffit + 2 sides (L*(B+2H)); column: perimeter*H;
    wall: 2 faces L*H; footing: perimeter*H (sides only);
    ground_slab / slab_on_grade: edge forms only, perimeter*H (cast on the ground, no soffit).
    """
    k = kind.lower()
    if k in GROUND_SLAB_KINDS:
        a = 2 * (L_m + B_m) * H_m
    elif k == "slab":
        a = L_m * B_m
    elif k == "beam":
        a = L_m * (B_m + 2 * H_m)
    elif k == "column":
        a = 2 * (L_m + B_m) * H_m
    elif k == "wall":
        a = 2 * L_m * H_m
    elif k == "footing":
        a = 2 * (L_m + B_m) * H_m
    else:
        raise ValueError(f"unknown element kind {kind!r}")
    return a * count


def rebar_mass_kg(volume_m3: float, rate_kg_per_m3: float) -> float:
    """Rebar by density rate (kg per m3 of concrete) — a user input, never assumed."""
    return volume_m3 * rate_kg_per_m3


def blockwork_area_m2(L_m: float, H_m: float, openings_m2: float = 0.0, count: int = 1) -> float:
    """Net wall area less openings."""
    return max(L_m * H_m - openings_m2, 0.0) * count


def excavation_volume_m3(L_m: float, B_m: float, D_m: float, bulking: float = 0.0,
                         count: int = 1) -> float:
    """Bank volume L*B*D times (1 + bulking factor)."""
    return L_m * B_m * D_m * (1 + bulking) * count


def bbs_mass_kg(path, members: list[str] | None = None) -> float:
    """Total rebar mass from a BBS workbook written by write_bbs_xlsx (sheet 'BBS', column
    'mass_kg'); the TOTAL row is ignored. members: only rows whose 'member' is in the list."""
    from openpyxl import load_workbook
    ws = load_workbook(path, data_only=True)["BBS"]
    header, total = None, 0.0
    for vals in ws.iter_rows(values_only=True):
        if header is None:
            if vals and "mass_kg" in vals:
                header = list(vals)
            continue
        row = dict(zip(header, vals))
        if row.get("member") == "TOTAL" or row.get("mass_kg") is None:
            continue
        if members is not None and str(row.get("member")) not in {str(m) for m in members}:
            continue
        total += float(row["mass_kg"])
    if header is None:
        raise ValueError(f"{path}: no 'BBS' sheet header with a mass_kg column")
    return total


def takeoff(elements: list[dict], rebar_bbs: str | None = None) -> CalcResult:
    """Take-off from an element list.

    Element keys: id, kind (slab/ground_slab (= slab_on_grade)/beam/column/wall/footing/
    blockwork/excavation), L_m, B_m, H_m (or D_m), count, rebar_kg_per_m3, openings_m2, bulking,
    code_* overrides. Rebar: per element either rebar_kg_per_m3 or rebar_bbs (path to bbs.xlsx,
    optional bbs_members list to pick that element's rows); or a top-level rebar_bbs whose total
    mass replaces all kg/m3 rates.
    """
    res = CalcResult("Quantity take-off", "N/A", {"elements": elements, "rebar_bbs": rebar_bbs})
    res.assumptions += [
        "Gross prismatic dimensions; no deduction for openings <0.1 m3 in concrete.",
        "Formwork = contact area of simple shapes (sides/soffit as per element kind).",
        "Rebar from bar bending schedule mass where given, else user kg/m3 rate.",
    ]
    tot = {"concrete_m3": 0.0, "formwork_m2": 0.0, "rebar_kg": 0.0,
           "blockwork_m2": 0.0, "excavation_m3": 0.0, "ground_slab_m2": 0.0}
    if rebar_bbs is not None:
        m = bbs_mass_kg(rebar_bbs)
        tot["rebar_kg"] += m
        res.steps.append(f"rebar from BBS {Path(rebar_bbs).name}: {m:.1f} kg (all elements)")
        res.assumptions.append("Top-level rebar_bbs: BBS total mass used; element kg/m3 rates ignored.")
    for e in elements:
        k, n = e.get("kind", "").lower(), int(e.get("count", 1))
        eid = e.get("id", k)
        if k == "blockwork":
            a = blockwork_area_m2(e["L_m"], e["H_m"], e.get("openings_m2", 0.0), n)
            tot["blockwork_m2"] += a
            res.steps.append(f"{eid}: blockwork = ({e['L_m']}x{e['H_m']} - openings) x{n} = {a:.2f} m2")
        elif k == "excavation":
            if e.get("bulking") is None:
                res.required_inputs.append(f"{eid}: bulking factor (soil-specific)")
            v = excavation_volume_m3(e["L_m"], e["B_m"], e["D_m"], e.get("bulking") or 0.0, n)
            tot["excavation_m3"] += v
            res.steps.append(f"{eid}: excavation = {e['L_m']}x{e['B_m']}x{e['D_m']}x{n} = {v:.2f} m3")
        else:
            v = concrete_volume_m3(e["L_m"], e["B_m"], e["H_m"], n)
            f = formwork_area_m2(k, e["L_m"], e["B_m"], e["H_m"], n)
            tot["concrete_m3"] += v
            tot["formwork_m2"] += f
            res.steps.append(f"{eid}: concrete {v:.3f} m3, formwork {f:.2f} m2")
            if k in GROUND_SLAB_KINDS:
                a = e["L_m"] * e["B_m"] * n
                tot["ground_slab_m2"] += a
                res.steps.append(f"{eid}: ground slab area {a:.2f} m2 (for DPM / sub-base / finishing items)")
                if "Ground slab: formwork = edge forms only (no soffit); sub-base, DPM and joints are " \
                   "separate BOQ items." not in res.assumptions:
                    res.assumptions.append("Ground slab: formwork = edge forms only (no soffit); sub-base, "
                                           "DPM and joints are separate BOQ items.")
            rate = e.get("rebar_kg_per_m3")
            if rebar_bbs is not None:
                continue
            if e.get("rebar_bbs"):
                r = bbs_mass_kg(e["rebar_bbs"], e.get("bbs_members"))
                tot["rebar_kg"] += r
                res.steps.append(f"{eid}: rebar from BBS {Path(e['rebar_bbs']).name}"
                                 f"{' members ' + ', '.join(map(str, e['bbs_members'])) if e.get('bbs_members') else ''}"
                                 f" = {r:.1f} kg")
            elif rate is None:
                res.required_inputs.append(f"{eid}: rebar_kg_per_m3 (or a bar bending schedule)")
            else:
                r = rebar_mass_kg(v, rate)
                tot["rebar_kg"] += r
                res.steps.append(f"{eid}: rebar = {v:.3f} x {rate} = {r:.1f} kg")
    res.outputs = {k: round(v, 3) for k, v in tot.items()}
    return res


def takeoff_to_boq_rows(totals: dict, codes: dict | None = None) -> list[dict]:
    """Map take-off totals to BOQ rows using unit-rate codes (editable mapping)."""
    codes = codes or {}
    spec = [("concrete_m3", "CON-C30", "Concrete supplied and placed", "m3"),
            ("rebar_kg", "REB-B500", "Reinforcement cut, bent and fixed", "kg"),
            ("formwork_m2", "FWK-STD", "Formwork", "m2"),
            ("blockwork_m2", "BLK-200", "Blockwork", "m2"),
            ("excavation_m3", "EXC-GEN", "Excavation", "m3"),
            ("ground_slab_m2", "GSL-DPM", "Ground slab: DPM / sub-base preparation (area)", "m2")]
    rows = []
    for key, code, desc, unit in spec:
        q = totals.get(key, 0.0)
        if q:
            rows.append({"item": len(rows) + 1, "code": codes.get(key, code),
                         "description": desc, "unit": unit, "qty": round(q, 3)})
    return rows


def write_boq_xlsx(rows: list[dict], path: Path, assumptions: list[str]) -> Path:
    """BOQ workbook: sheet 'BOQ' (item, code, description, unit, qty) + 'Assumptions'."""
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "BOQ"
    ws.append([DRAFT_STAMP])
    ws.append(BOQ_COLUMNS)
    for r in rows:
        ws.append([r.get(c) for c in BOQ_COLUMNS])
    wa = wb.create_sheet("Assumptions")
    wa.append([DRAFT_STAMP])
    for a in assumptions:
        wa.append([a])
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


def read_boq_xlsx(path: Path) -> list[dict]:
    """Read rows written by write_boq_xlsx (header found by 'code' column)."""
    from openpyxl import load_workbook
    ws = load_workbook(path, data_only=True)["BOQ"]
    rows, header = [], None
    for vals in ws.iter_rows(values_only=True):
        if header is None:
            if vals and "code" in vals:
                header = list(vals)
            continue
        if any(v is not None for v in vals):
            rows.append(dict(zip(header, vals)))
    return rows


# ---------------------------------------------------------------- IFC
QTO_KEYS = {"length_m": ("Length",), "area_m2": ("NetArea", "NetSideArea", "GrossArea",
            "GrossSideArea", "NetFootprintArea", "OuterSurfaceArea"),
            "volume_m3": ("NetVolume", "GrossVolume")}


def _systems_of(el) -> list[str]:
    """Names of IfcSystem groups the element is assigned to."""
    names = []
    for rel in getattr(el, "HasAssignments", None) or []:
        if rel.is_a("IfcRelAssignsToGroup") and rel.RelatingGroup.is_a("IfcSystem"):
            names.append(rel.RelatingGroup.Name or "system")
    return names


def ifc_quantities(ifc_path: Path) -> CalcResult:
    """Count elements and sum Qto lengths/areas/volumes by IFC type (and system if assigned).

    Uses only quantities stored in the model (IfcElementQuantity); none are computed from geometry.
    """
    import ifcopenshell
    import ifcopenshell.util.element as ue
    res = CalcResult("Model quantities (IFC)", "N/A", {"ifc_path": str(ifc_path)})
    res.assumptions += ["Quantities read from IfcElementQuantity sets as authored; not re-measured.",
                        "Net values preferred over gross where both exist.",
                        "Units assumed SI (m, m2, m3) as per the model's project units — verify."]
    if not Path(ifc_path).exists():
        res.required_inputs.append(f"IFC file not found: {ifc_path}")
        return res
    model = ifcopenshell.open(str(ifc_path))
    groups: dict[str, dict] = {}
    for el in model.by_type("IfcElement"):
        systems = _systems_of(el)
        key = el.is_a() + (f" [{systems[0]}]" if systems else "")
        g = groups.setdefault(key, {"count": 0, "length_m": 0.0, "area_m2": 0.0, "volume_m3": 0.0,
                                    "no_qto": 0})
        g["count"] += 1
        qtos = ue.get_psets(el, qtos_only=True)
        flat: dict = {}
        for q in qtos.values():
            flat.update(q)
        if not flat:
            g["no_qto"] += 1
        for out_key, names in QTO_KEYS.items():
            for n in names:
                if isinstance(flat.get(n), (int, float)):
                    g[out_key] += float(flat[n])
                    break
    for k, g in groups.items():
        res.steps.append(f"{k}: n={g['count']}, L={g['length_m']:.2f} m, A={g['area_m2']:.2f} m2, "
                         f"V={g['volume_m3']:.3f} m3")
        if g["no_qto"]:
            res.required_inputs.append(f"{k}: {g['no_qto']} element(s) without quantity sets")
    res.outputs = {"groups": groups}
    return res


def ifc_boq_rows(groups: dict) -> list[dict]:
    """One BOQ row per type for the dominant measure (volume > area > length > count)."""
    rows = []
    for k, g in sorted(groups.items()):
        for unit, key in (("m3", "volume_m3"), ("m2", "area_m2"), ("m", "length_m")):
            if g[key]:
                rows.append({"item": len(rows) + 1, "code": "", "description": k, "unit": unit,
                             "qty": round(g[key], 3)})
                break
        else:
            rows.append({"item": len(rows) + 1, "code": "", "description": k, "unit": "nr",
                         "qty": g["count"]})
    return rows


# ---------------------------------------------------------------- bar bending schedule
def default_bend_radius_mm(d_mm: float) -> float:
    """Assumed minimum bend radius r: 2d for d<=16, 3.5d above (verify against BS 8666 table)."""
    return 2 * d_mm if d_mm <= 16 else 3.5 * d_mm


def closed_link_length_mm(d_mm: float, A_mm: float, B_mm: float, r_mm: float, hook_mm: float,
                          hook_angle_deg: float = 135.0) -> float:
    """Closed rectangular link (shape code 51) from GEOMETRY, not from the BS 8666 table formula.

    A, B = OUTSIDE dimensions of the link; r = internal bend radius; hook_mm = straight extension
    of each of the two end hooks; hook_angle_deg = bend angle of each end hook (default 135).
    Centreline: 4 straight sides of (A or B) - 2(r + d), 3 corner bends of 90 deg and 2 end
    bends of hook_angle_deg on radius (r + d/2), plus 2 hook extensions:
      L = 2(A + B) - 8(r + d) + (270 + 2 hook_angle)/360 * 2 pi (r + d/2) + 2 hook_mm
    """
    straight = 2 * (A_mm + B_mm) - 8 * (r_mm + d_mm)
    if straight <= 0:
        raise ValueError("link too small for the bend radius")
    arc = (270.0 + 2 * hook_angle_deg) / 360.0 * 2 * math.pi * (r_mm + d_mm / 2)
    return straight + arc + 2 * hook_mm


def cut_length_mm(shape_code: str, d_mm: float, A_mm: float, B_mm: float = 0.0,
                  C_mm: float = 0.0, r_mm: float | None = None, hook_mm: float | None = None,
                  hook_angle_deg: float = 135.0) -> float:
    """Cut length for simple BS 8666 shapes (formulas unverified against the standard's table).

    00 straight: A;  11 one 90-deg bend: A + B - 0.5r - d;  21 U-bar: A + B + C - r - 2d;
    51 closed link: geometric centreline length (closed_link_length_mm), hook_mm required.
    """
    r = default_bend_radius_mm(d_mm) if r_mm is None else r_mm
    if shape_code == "51":
        if hook_mm is None:
            raise ValueError("shape 51 needs hook_mm (straight extension per hook)")
        return closed_link_length_mm(d_mm, A_mm, B_mm, r, hook_mm, hook_angle_deg)
    if shape_code == "00":
        return A_mm
    if shape_code == "11":
        return A_mm + B_mm - 0.5 * r - d_mm
    if shape_code == "21":
        return A_mm + B_mm + C_mm - r - 2 * d_mm
    raise ValueError(f"shape code {shape_code!r} not supported (00, 11, 21, 51)")


def bar_mass_kg_per_m(d_mm: float) -> float:
    """Unit mass of a bar: 0.00617 d^2 kg/m (d in mm)."""
    return STEEL_MASS_FACTOR * d_mm ** 2


def min_clear_spacing_mm(d_mm: float, agg_mm: float) -> float:
    """Typical minimum clear bar spacing max(bar dia, aggregate size + 5 mm, 20 mm)
    (typical rule, clause to be verified)."""
    return max(d_mm, agg_mm + 5.0, 20.0)


def bar_bending_schedule(bars: list[dict], agg_mm: float | None = None) -> CalcResult:
    """bars: mark, member, d_mm, shape_code, A_mm, B_mm, C_mm, r_mm, hook_mm, hook_angle_deg,
    n_members, n_bars, and optionally spacing_mm (centre-to-centre) or clear_spacing_mm with
    agg_mm (max aggregate size; per bar or the agg_mm argument) for the clear-spacing check."""
    res = CalcResult("Bar bending schedule", "N/A", {"bars": bars, "agg_mm": agg_mm})
    res.assumptions += ["Shape codes 00/11/21 (simple-shape formulas per BS 8666 — verify) and 51 "
                        "closed link (length computed from geometry: centreline perimeter + 2 hooks; "
                        "hook_mm is a user input, not a table value).",
                        "Bend radius default 2d (d<=16) / 3.5d (d>16) if r_mm not given.",
                        "Mass = 0.00617 d^2 kg/m x total length; no wastage allowance."]
    rows, total = [], 0.0
    for b in bars:
        if b["shape_code"] == "51" and b.get("hook_mm") is None:
            res.required_inputs.append(f"{b['mark']}: hook_mm (straight hook extension of closed link, "
                                       "from the governing code / detailing standard)")
            continue
        L = cut_length_mm(b["shape_code"], b["d_mm"], b["A_mm"], b.get("B_mm", 0), b.get("C_mm", 0),
                          b.get("r_mm"), b.get("hook_mm"), float(b.get("hook_angle_deg", 135.0)))
        clear = b.get("clear_spacing_mm")
        if clear is None and b.get("spacing_mm") is not None:
            clear = float(b["spacing_mm"]) - b["d_mm"]
        if clear is not None:
            agg = b.get("agg_mm", agg_mm)
            if agg is None:
                res.required_inputs.append(f"{b['mark']}: agg_mm (max aggregate size) for clear spacing check")
            else:
                smin = min_clear_spacing_mm(b["d_mm"], float(agg))
                res.checks.append(Check(f"Min clear spacing {b['mark']} (s_min / s_clear)", smin,
                                        float(clear), "mm", SPACING_CLAUSE))
                res.steps.append(f"{b['mark']}: s_min = max(d={b['d_mm']}, agg+5={float(agg) + 5:.0f}, 20) = "
                                 f"{smin:.0f} mm vs clear {float(clear):.0f} mm")
        n = int(b.get("n_members", 1)) * int(b.get("n_bars", 1))
        m = bar_mass_kg_per_m(b["d_mm"]) * L / 1000 * n
        total += m
        rows.append({**b, "cut_length_mm": round(L), "total_no": n,
                     "total_length_m": round(L * n / 1000, 3), "mass_kg": round(m, 2)})
        res.steps.append(f"{b['mark']}: L={L:.0f} mm x {n} -> {m:.2f} kg")
    res.outputs = {"rows": rows, "total_mass_kg": round(total, 2)}
    return res


def write_bbs_xlsx(res: CalcResult, path: Path) -> Path:
    from openpyxl import Workbook
    cols = ["member", "mark", "d_mm", "shape_code", "A_mm", "B_mm", "C_mm", "hook_mm", "n_members", "n_bars",
            "total_no", "cut_length_mm", "total_length_m", "mass_kg"]
    wb = Workbook()
    ws = wb.active
    ws.title = "BBS"
    ws.append([DRAFT_STAMP])
    ws.append(cols)
    for r in res.outputs["rows"]:
        ws.append([r.get(c) for c in cols])
    ws.append(["TOTAL"] + [None] * (len(cols) - 2) + [res.outputs["total_mass_kg"]])
    wa = wb.create_sheet("Assumptions")
    wa.append([DRAFT_STAMP])
    for a in res.assumptions:
        wa.append([a])
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


# ---------------------------------------------------------------- CLI
def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("command", choices=["takeoff", "ifc", "bbs"])
    p.add_argument("--input", required=True)
    p.add_argument("--out", required=True)
    add_name_arg(p)
    a = p.parse_args(argv)
    data, extra = load_input_with_assumptions(a.input)
    out = Path(a.out)
    if a.command == "takeoff":
        res = takeoff(data["elements"], data.get("rebar_bbs")).add_assumptions(extra)
        res.save(out, a.name or "takeoff")
        print(write_boq_xlsx(takeoff_to_boq_rows(res.outputs, data.get("codes")),
                             out / (f"{a.name}_boq.xlsx" if a.name else "boq_takeoff.xlsx"), res.assumptions))
    elif a.command == "ifc":
        res = ifc_quantities(Path(data["ifc_path"])).add_assumptions(extra)
        res.save(out, a.name or "model_quantities")
        print(write_boq_xlsx(ifc_boq_rows(res.outputs.get("groups", {})),
                             out / (f"{a.name}_boq.xlsx" if a.name else "boq_model.xlsx"), res.assumptions))
    else:
        res = bar_bending_schedule(data["bars"], data.get("agg_mm")).add_assumptions(extra)
        res.save(out, a.name or "bbs")
        print(write_bbs_xlsx(res, out / f"{a.name or 'bbs'}.xlsx"))


if __name__ == "__main__":
    main()
