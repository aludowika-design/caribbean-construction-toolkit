"""Toolkit engine: bim.

Builds an IFC4 model (ifcopenshell) from a blueprint JSON (walls, slabs,
columns, beams) plus MEP systems routed orthogonally from structured specs
(ducts, pipes, cable trays, sprinklers) with IfcDistributionSystem assignment.

Internally every element is an axis-aligned box ("element dict"):
  {id, ifc_class, kind, system, size_mm, min_m:[x,y,z], max_m:[x,y,z]}
The same element list is written to <out>/elements.json for clash detection.
Units: metres. DRAFT — must be reviewed and sealed by a licensed professional engineer before construction.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.common import DRAFT_STAMP  # noqa: E402

MEP_CLASSES = {"duct": "IfcDuctSegment", "pipe": "IfcPipeSegment",
               "cable_tray": "IfcCableCarrierSegment", "sprinkler": "IfcFlowTerminal"}
STRUCT_CLASSES = {"wall": "IfcWall", "slab": "IfcSlab", "column": "IfcColumn", "beam": "IfcBeam"}
SPRINKLER_HEAD_MM = 50.0  # nominal box size used to represent a sprinkler head

BASE_ASSUMPTIONS = [
    "Geometry simplified to axis-aligned boxes; walls/beams must be orthogonal to x or y.",
    "MEP routes are orthogonal (x first, then y) at a constant elevation; no fittings modelled.",
    "Duct/tray size_mm = [width, height]; pipe size_mm = outside diameter (modelled as square box).",
    "Elevation of MEP = centreline height above the level's finished floor.",
]


# ---------------------------------------------------------------- geometry helpers
def _box(eid, ifc_class, kind, mn, mx, system="", size_mm=None, **extra) -> dict:
    mn2 = [min(a, b) for a, b in zip(mn, mx)]
    mx2 = [max(a, b) for a, b in zip(mn, mx)]
    return {"id": eid, "ifc_class": ifc_class, "kind": kind, "system": system,
            "size_mm": size_mm, "min_m": [round(v, 6) for v in mn2],
            "max_m": [round(v, 6) for v in mx2], **extra}


def segment_box(a_m, b_m, z_c_m, w_m, h_m) -> tuple[list, list]:
    """Box around an orthogonal plan segment a->b, width w (lateral), height h, centred at z."""
    (x0, y0), (x1, y1) = a_m, b_m
    if abs(x0 - x1) > 1e-9 and abs(y0 - y1) > 1e-9:
        raise ValueError(f"segment {a_m}->{b_m} is not orthogonal")
    if abs(y0 - y1) <= 1e-9:   # runs along x
        mn = [min(x0, x1), y0 - w_m / 2, z_c_m - h_m / 2]
        mx = [max(x0, x1), y0 + w_m / 2, z_c_m + h_m / 2]
    else:                      # runs along y
        mn = [x0 - w_m / 2, min(y0, y1), z_c_m - h_m / 2]
        mx = [x0 + w_m / 2, max(y0, y1), z_c_m + h_m / 2]
    return mn, mx


def orthogonal_path(points_m: list) -> list:
    """Insert corners so each consecutive pair is orthogonal (x first, then y)."""
    out = [list(points_m[0])]
    for p in points_m[1:]:
        last = out[-1]
        if abs(last[0] - p[0]) > 1e-9 and abs(last[1] - p[1]) > 1e-9:
            out.append([p[0], last[1]])
        out.append(list(p))
    return out


# ---------------------------------------------------------------- structure from blueprint
def structure_elements(bp: dict) -> tuple[list, list]:
    """Convert blueprint walls/slabs/columns/beams to element boxes. Returns (elements, required_inputs)."""
    levels = {lv["name"]: lv for lv in bp.get("levels", [])}
    els, req = [], []
    def z0(level):
        return float(levels[level]["elevation_m"])
    for w in bp.get("walls", []):
        t_m = w["thickness_mm"] / 1000.0
        mn, mx = segment_box(w["start_m"], w["end_m"], 0.0, t_m, 0.0)
        e0 = z0(w["level"])
        els.append(_box(w["id"], "IfcWall", "structure", mn[:2] + [e0], mx[:2] + [e0 + w["height_m"]],
                        "structure", [w["thickness_mm"]]))
    for s in bp.get("slabs", []):
        xs = [p[0] for p in s["polygon_m"]]
        ys = [p[1] for p in s["polygon_m"]]
        e0 = z0(s["level"])
        t_m = s["thickness_mm"] / 1000.0
        # slab top at level elevation
        els.append(_box(s["id"], "IfcSlab", "structure", [min(xs), min(ys), e0 - t_m],
                        [max(xs), max(ys), e0], "structure", [s["thickness_mm"]]))
    for c in bp.get("columns", []):
        sz = c["size_mm"]
        bx, by = (sz[0], sz[0]) if len(sz) == 1 else (sz[0], sz[1])
        x, y = c["at_m"]
        e0 = z0(c["level"])
        els.append(_box(c["id"], "IfcColumn", "structure", [x - bx / 2000, y - by / 2000, e0],
                        [x + bx / 2000, y + by / 2000, e0 + c["height_m"]], "structure", c["size_mm"]))
    for b in bp.get("beams", []):
        bw_mm, bh_mm = b["size_mm"][:2]
        lv = levels[b["level"]]
        if "soffit_m" in b:
            soffit_m = float(b["soffit_m"])
        elif "height_m" in lv:
            soffit_m = z0(b["level"]) + float(lv["height_m"]) - bh_mm / 1000.0
        else:
            req.append(f"beams[{b['id']}]: soffit_m or level height_m")
            continue
        mn, mx = segment_box(b["start_m"], b["end_m"], soffit_m + bh_mm / 2000.0,
                             bw_mm / 1000.0, bh_mm / 1000.0)
        els.append(_box(b["id"], "IfcBeam", "structure", mn, mx, "structure", b["size_mm"]))
    return els, req


# ---------------------------------------------------------------- MEP routing
def _size_wh_m(kind: str, size_mm) -> tuple[float, float]:
    if kind == "pipe":
        d = float(size_mm[0] if isinstance(size_mm, (list, tuple)) else size_mm)
        return d / 1000.0, d / 1000.0
    w, h = size_mm
    return w / 1000.0, h / 1000.0


def route_system(spec: dict, floor_elevation_m: float = 0.0) -> tuple[list, list]:
    """Route one structured MEP system spec into element boxes.

    spec keys: system (name), kind (duct|pipe|cable_tray|sprinkler), size_mm,
      elevation_m (centreline above floor), path_m [[x,y],...] (start, ..., end),
      branches [{from_m, to_m}] optional, parallel_runs (int, default 1),
      spacing_m (centre-to-centre between parallel runs; required if parallel_runs>1).
    Sprinkler: area_m [[xmin,ymin],[xmax,ymax]] and spacing_m instead of path.
    Returns (elements, required_inputs). Never assumes missing values.
    """
    name = spec.get("system", "unnamed")
    kind = spec.get("kind")
    req = []
    if kind not in MEP_CLASSES:
        return [], [f"{name}: kind (one of {list(MEP_CLASSES)})"]
    if spec.get("elevation_m") is None:
        req.append(f"{name}: elevation_m (above floor)")
    if kind == "sprinkler":
        for k in ("area_m", "spacing_m"):
            if spec.get(k) is None:
                req.append(f"{name}: {k}")
        if req:
            return [], req
        return _sprinklers(spec, floor_elevation_m), []
    if spec.get("size_mm") is None:
        req.append(f"{name}: size_mm")
    if not spec.get("path_m") or len(spec["path_m"]) < 2:
        req.append(f"{name}: path_m (start and end points)")
    n_runs = int(spec.get("parallel_runs", 1))
    if n_runs > 1 and spec.get("spacing_m") is None:
        req.append(f"{name}: spacing_m between parallel runs")
    if req:
        return [], req
    w_m, h_m = _size_wh_m(kind, spec["size_mm"])
    z_m = floor_elevation_m + float(spec["elevation_m"])
    els = []
    legs = [orthogonal_path(spec["path_m"])]
    for br in spec.get("branches", []):
        legs.append(orthogonal_path([br["from_m"], br["to_m"]]))
    for r in range(n_runs):
        off = (r - (n_runs - 1) / 2.0) * float(spec.get("spacing_m") or 0.0)
        for li, leg in enumerate(legs):
            for si, (a, b) in enumerate(zip(leg[:-1], leg[1:])):
                a2, b2 = _offset_segment(a, b, off)
                mn, mx = segment_box(a2, b2, z_m, w_m, h_m)
                els.append(_box(f"{name}-r{r + 1}-l{li}-s{si + 1}", MEP_CLASSES[kind], kind, mn, mx,
                                name, spec["size_mm"], elevation_m=float(spec["elevation_m"])))
    return els, []


def _offset_segment(a, b, off_m):
    """Shift an orthogonal segment laterally by off_m (perpendicular to its direction)."""
    if abs(a[1] - b[1]) <= 1e-9:
        return [a[0], a[1] + off_m], [b[0], b[1] + off_m]
    return [a[0] + off_m, a[1]], [b[0] + off_m, b[1]]


def _sprinklers(spec: dict, floor_elevation_m: float) -> list:
    (x0, y0), (x1, y1) = spec["area_m"]
    s_m = float(spec["spacing_m"])
    z_m = floor_elevation_m + float(spec["elevation_m"])
    h_m = SPRINKLER_HEAD_MM / 1000.0
    nx = max(int(round((x1 - x0) / s_m)), 1)
    ny = max(int(round((y1 - y0) / s_m)), 1)
    els = []
    for i in range(nx):
        for j in range(ny):
            x = x0 + (i + 0.5) * (x1 - x0) / nx
            y = y0 + (j + 0.5) * (y1 - y0) / ny
            els.append(_box(f"{spec['system']}-H{i + 1}-{j + 1}", "IfcFlowTerminal", "sprinkler",
                            [x - h_m / 2, y - h_m / 2, z_m - h_m / 2],
                            [x + h_m / 2, y + h_m / 2, z_m + h_m / 2], spec["system"],
                            [SPRINKLER_HEAD_MM], elevation_m=float(spec["elevation_m"])))
    return els


# ---------------------------------------------------------------- IFC writer
def _placement(f, xyz):
    pt = f.createIfcCartesianPoint([float(v) for v in xyz])
    return f.createIfcLocalPlacement(None, f.createIfcAxis2Placement3D(pt, None, None))


def _box_shape(f, ctx, el):
    mn, mx = el["min_m"], el["max_m"]
    dx, dy, dz = (max(mx[i] - mn[i], 1e-4) for i in range(3))
    prof = f.createIfcRectangleProfileDef(
        "AREA", None, f.createIfcAxis2Placement2D(f.createIfcCartesianPoint([dx / 2, dy / 2]), None),
        dx, dy)
    solid = f.createIfcExtrudedAreaSolid(
        prof, f.createIfcAxis2Placement3D(f.createIfcCartesianPoint([0.0, 0.0, 0.0]), None, None),
        f.createIfcDirection([0.0, 0.0, 1.0]), dz)
    rep = f.createIfcShapeRepresentation(ctx, "Body", "SweptSolid", [solid])
    return f.createIfcProductDefinitionShape(None, None, [rep])


def build_ifc(elements: list, project_name: str, levels: list, assumptions: list, out_ifc: Path):
    """Write an IFC4 file from element boxes; returns the ifcopenshell file."""
    import ifcopenshell
    import ifcopenshell.api as api
    f = ifcopenshell.file(schema="IFC4")
    project = api.run("root.create_entity", f, ifc_class="IfcProject", name=project_name)
    api.run("unit.assign_unit", f, length={"is_metric": True, "raw": "METERS"})
    model_ctx = api.run("context.add_context", f, context_type="Model")
    body = api.run("context.add_context", f, context_type="Model", context_identifier="Body",
                   target_view="MODEL_VIEW", parent=model_ctx)
    pset = api.run("pset.add_pset", f, product=project, name="Toolkit_Draft")
    api.run("pset.edit_pset", f, pset=pset, properties={
        "Stamp": DRAFT_STAMP, "Assumptions": " | ".join(assumptions)})
    site = api.run("root.create_entity", f, ifc_class="IfcSite", name="Site")
    bldg = api.run("root.create_entity", f, ifc_class="IfcBuilding", name="Building")
    api.run("aggregate.assign_object", f, products=[site], relating_object=project)
    api.run("aggregate.assign_object", f, products=[bldg], relating_object=site)
    levels = levels or [{"name": "Level 1", "elevation_m": 0.0}]
    storeys = []
    for lv in sorted(levels, key=lambda l: l["elevation_m"]):
        st = api.run("root.create_entity", f, ifc_class="IfcBuildingStorey", name=lv["name"])
        st.Elevation = float(lv["elevation_m"])
        storeys.append((float(lv["elevation_m"]), st))
    api.run("aggregate.assign_object", f, products=[s for _, s in storeys], relating_object=bldg)
    systems: dict = {}
    by_storey: dict = {}
    for el in elements:
        prod = api.run("root.create_entity", f, ifc_class=el["ifc_class"], name=el["id"])
        if el["kind"] == "sprinkler":
            prod.ObjectType = "SPRINKLER"
        prod.ObjectPlacement = _placement(f, el["min_m"])
        prod.Representation = _box_shape(f, body, el)
        st = _storey_for(storeys, el["min_m"][2])
        by_storey.setdefault(st, []).append(prod)
        if el["kind"] != "structure":
            ps = api.run("pset.add_pset", f, product=prod, name="Toolkit_MEP")
            api.run("pset.edit_pset", f, pset=ps, properties={
                "system": el["system"], "size_mm": json.dumps(el["size_mm"]),
                "elevation": float(el.get("elevation_m", 0.0))})
            if el["system"] not in systems:
                systems[el["system"]] = api.run("system.add_system", f,
                                                ifc_class="IfcDistributionSystem")
                systems[el["system"]].Name = el["system"]
            api.run("system.assign_system", f, products=[prod], system=systems[el["system"]])
    for st, prods in by_storey.items():
        api.run("spatial.assign_container", f, products=prods, relating_structure=st)
    out_ifc = Path(out_ifc)
    out_ifc.parent.mkdir(parents=True, exist_ok=True)
    f.write(str(out_ifc))
    return f


def _storey_for(storeys, z_m):
    chosen = storeys[0][1]
    for elev, st in storeys:
        if z_m >= elev - 0.5:   # slabs sit just below their level
            chosen = st
    return chosen


# ---------------------------------------------------------------- top level
def build_model(spec: dict, out_dir: Path) -> dict:
    """spec: {project, blueprint:{...} (optional), systems:[...], level (name for MEP)}.

    Writes model.ifc, elements.json and model_summary.json. Returns summary dict.
    """
    bp = spec.get("blueprint", {}) or {}
    assumptions = BASE_ASSUMPTIONS + list(spec.get("assumptions", [])) + list(bp.get("assumptions", []))
    els, req = structure_elements(bp)
    levels = bp.get("levels", [])
    lv_by_name = {lv["name"]: lv for lv in levels}
    for s in spec.get("systems", []):
        lv = lv_by_name.get(s.get("level"), {"elevation_m": 0.0})
        e, r = route_system(s, float(lv["elevation_m"]))
        els += e
        req += r
    out_dir = Path(out_dir)
    build_ifc(els, spec.get("project", bp.get("project", "Toolkit model")), levels,
              assumptions, out_dir / "model.ifc")
    summary = {"stamp": DRAFT_STAMP, "assumptions": assumptions, "required_inputs": req,
               "verdict": "CHECK", "n_elements": len(els),
               "counts": _counts(els), "files": ["model.ifc", "elements.json"]}
    (out_dir / "elements.json").write_text(json.dumps(
        {"stamp": DRAFT_STAMP, "assumptions": assumptions, "elements": els}, indent=2))
    (out_dir / "model_summary.json").write_text(json.dumps(summary, indent=2))
    return summary


def _counts(els):
    c: dict = {}
    for e in els:
        c[e["ifc_class"]] = c.get(e["ifc_class"], 0) + 1
    return c


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build IFC4 model with structure + MEP")
    ap.add_argument("command", choices=["build", "route"])
    ap.add_argument("--input", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    spec = json.loads(Path(a.input).read_text())
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    if a.command == "build":
        s = build_model(spec, out)
        print(json.dumps({k: s[k] for k in ("n_elements", "counts", "required_inputs")}))
    else:
        els, req = [], []
        for sys_spec in spec.get("systems", [spec]):
            e, r = route_system(sys_spec)
            els += e
            req += r
        (out / "routes.json").write_text(json.dumps(
            {"stamp": DRAFT_STAMP, "assumptions": BASE_ASSUMPTIONS, "required_inputs": req,
             "elements": els}, indent=2))
        print(json.dumps({"n_elements": len(els), "required_inputs": req}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
