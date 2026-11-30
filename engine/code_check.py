"""Toolkit engine: code_check.

Rules engine for building_model.json (docs/specs/building_model_schema.md). Rule sets live in
data/code_rules/<name>.yaml (US_generic, EC_generic, caribbean_template ...). Every rule names a Python
function in this module; the function computes the check FROM THE MODEL (counts, distances, areas,
clearances) and returns status PASS / FAIL / CHECK, measured value, limit, method and proposed fixes.

Nothing here claims compliance: rule limits are typical start values ("verified": false) until the
user supplies the code text. Proposed fixes go to fixes.json for re-routing AFTER user approval;
they are never applied automatically.

Optional `site` block in building_model.json (not yet in the schema; needed by local/site rules):
  {"plot_polygon_m": [[x,y],...], "front_edge_indices": [0], "plot_area_m2": 1500,
   "lowest_original_ground_m": 0.0, "pools": [{"id","polygon_m"}], "outbuildings": [{"id","polygon_m","height_m"}],
   "main_buildings_count": 1, "parking_spaces": 10, "fire_wells_m": [[x,y]], "fire_access_points_m": [[x,y]],
   "confirmed_limits": {"<rule id>": {"<param>": value}}}

CLI: python engine/code_check.py check --input building_model.json --rules US_generic[,caribbean_template]
                                       --out <dir> [--clashes clashes.json]
Units: metres, m2, mm for sizes, L/s for airflow, hours for fire rating.
DRAFT — must be reviewed and sealed by a licensed professional engineer before construction.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import math
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import yaml  # noqa: E402

from engine.common import DATA, DRAFT_STAMP, UNVERIFIED  # noqa: E402

RULES_DIR = DATA / "code_rules"
ALIASES = {"US": "US_generic", "EC": "EC_generic", "CW": "caribbean_template", "caribbean": "caribbean_template",
           "local": "caribbean_template"}
SYMBOL = {"PASS": "✓", "FAIL": "✗", "CHECK": "?"}
ASSUMPTIONS = [
    "No rule is verified: every limit is a typical/start value until checked against code text supplied by the user.",
    "Travel distance: shortest path over a networkx graph of doors (Euclidean door-to-door inside each space) "
    "plus the straight line from the most remote polygon vertex/edge midpoint to a door of the space; "
    "spaces with no door path use straight line x factor to the nearest exit door. Furniture and internal "
    "obstacles are ignored.",
    "A door with swing 'out' is taken to open toward its to_space (direction of egress).",
    "Exits per storey = distinct to_space values of doors flagged exit on that level.",
    "Dwelling unit = distinct (level, unit) pair of spaces.",
    "Storey floor area = union of space and core polygons on the level (approximates gross area).",
    "Devices/windows belong to their `space` field, else to the space whose polygon contains them on their level.",
    "Window width_mm/height_mm are taken as the clear opening (gross frame size may be larger — confirm).",
    "Sprinkler check is coverage area per head only; spacing, wall distance and obstructions are not checked.",
    "Dryer duct elbows are detected from direction changes > 10 deg between consecutive segments "
    "(<= 60 deg counted as 45 deg, larger as 90 deg).",
    "Site data (plot, ground level, pools, outbuildings) come from the optional model `site` block; "
    "missing data give CHECK with the input listed.",
    "Project-specific local limits stay CHECK until the user confirms them for this plot "
    "(site.confirmed_limits[rule id]).",
]


# ====================================================================== rule loading
def rule_set_path(name: str) -> Path:
    name = ALIASES.get(name, name)
    return RULES_DIR / f"{name}.yaml"


def load_rule_set(name: str) -> dict:
    p = rule_set_path(name)
    if not p.exists():
        avail = sorted(x.stem for x in RULES_DIR.glob("*.yaml"))
        raise FileNotFoundError(f"no rule set {name!r} ({p}); available: {avail}")
    data = yaml.safe_load(p.read_text(encoding="utf-8"))
    for r in data.get("rules", []):
        r["rule_set"] = data.get("rule_set", p.stem)
    return data


def load_rules(names) -> list[dict]:
    """names: list or comma string of rule set names / family aliases (US, EC, CW)."""
    if isinstance(names, str):
        names = [n.strip() for n in names.split(",") if n.strip()]
    rules = []
    for n in names:
        rules += load_rule_set(n)["rules"]
    return rules


def default_rule_sets(model: dict) -> list[str]:
    brief = model.get("brief", {})
    out = []
    fam = brief.get("code_family")
    if fam in ("US", "EC"):
        out.append(f"{fam}_generic")
    j = brief.get("jurisdiction")
    if j and rule_set_path(j).exists() and ALIASES.get(j, j) not in out:
        out.append(ALIASES.get(j, j))
    if not out:
        raise ValueError("no --rules given and brief.code_family is not US/EC — ask the user which code family applies")
    return out


def _raw_param(rule: dict, key: str):
    v = rule.get("params", {}).get(key)
    return v.get("value") if isinstance(v, dict) and "value" in v else v


def P(rule: dict, key: str, default=None, model: "Model | None" = None):
    """Parameter value; a user-confirmed site limit overrides it."""
    if model is not None:
        conf = model.site.get("confirmed_limits", {}).get(rule.get("id"), {})
        if key in conf:
            return conf[key]
    v = _raw_param(rule, key)
    return default if v is None else v


# ====================================================================== geometry / model helpers
def _poly(pts):
    from shapely.geometry import Polygon
    if not pts or len(pts) < 3:
        return None
    p = Polygon([tuple(x[:2]) for x in pts])
    return p if p.is_valid else p.buffer(0)


def _pt(xy):
    from shapely.geometry import Point
    return Point(xy[0], xy[1])


def _d2(a, b) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _d3(a, b) -> float:
    return math.sqrt(sum((a[i] - b[i]) ** 2 for i in range(3)))


def _r(x, n=2):
    return None if x is None else (round(x, n) if isinstance(x, (int, float)) and math.isfinite(x) else x)


def _toward(p, q, dist):
    """Point `dist` from p toward q (2D)."""
    L = _d2(p, q)
    if L < 1e-9:
        return [p[0], p[1]]
    return [round(p[0] + (q[0] - p[0]) * dist / L, 3), round(p[1] + (q[1] - p[1]) * dist / L, 3)]


class Model:
    """Indexed view of building_model.json."""

    def __init__(self, data: dict):
        self.data = data
        self.site = data.get("site") or {}
        self.levels = sorted(data.get("levels", []), key=lambda lv: lv.get("elevation_m", 0.0))
        self.level_ids = [lv["id"] for lv in self.levels]
        self.level_by_id = {lv["id"]: lv for lv in self.levels}
        self.spaces = data.get("spaces", [])
        self.space_by_id = {s["id"]: s for s in self.spaces}
        self.space_poly = {s["id"]: _poly(s.get("polygon_m")) for s in self.spaces}
        self.doors = data.get("doors", [])
        self.windows = data.get("windows", [])
        self.cores = data.get("cores", [])
        self.core_poly = {c["id"]: _poly(c.get("polygon_m")) for c in self.cores}
        self.fixtures = data.get("fixtures", [])
        self.fixture_by_id = {f["id"]: f for f in self.fixtures}
        self.devices = data.get("devices", [])
        self.segments = data.get("segments", [])
        self.segment_by_id = {s["id"]: s for s in self.segments}
        self.connections = data.get("connections", [])

    # --- levels
    @property
    def n_storeys(self) -> int:
        return len(self.levels)

    def core_levels(self, core: dict) -> list[str]:
        """Core `levels` may be [first, last] or an explicit list: expand to the full range."""
        idx = [self.level_ids.index(x) for x in core.get("levels", []) if x in self.level_ids]
        if not idx:
            return list(self.level_ids)
        return self.level_ids[min(idx):max(idx) + 1]

    def ceiling_z(self, level: str, drop_m: float = 0.1) -> float:
        lv = self.level_by_id.get(level, {})
        return round(lv.get("elevation_m", 0.0) + lv.get("height_m", 3.0) - drop_m, 3)

    # --- spaces
    def stype(self, sid) -> str:
        return str(self.space_by_id.get(sid, {}).get("type", "")).lower()

    def spaces_on(self, level, types=None):
        return [s for s in self.spaces if s.get("level") == level
                and (types is None or str(s.get("type", "")).lower() in types)]

    def area(self, sid) -> float:
        p = self.space_poly.get(sid)
        return p.area if p is not None else float(self.space_by_id[sid].get("area_m2") or 0.0)

    def centroid(self, sid):
        p = self.space_poly.get(sid)
        return [round(p.centroid.x, 3), round(p.centroid.y, 3)] if p is not None else None

    def locate(self, item: dict):
        """Space id of a device/window/fixture: explicit `space`, else point-in-polygon on its level."""
        sid = item.get("space")
        if sid in self.space_by_id:
            return sid
        at = item.get("at_m")
        if at is None:
            return None
        pt = _pt(at)
        for s in self.spaces_on(item.get("level")):
            p = self.space_poly.get(s["id"])
            if p is not None and p.buffer(1e-6).contains(pt):
                return s["id"]
        return None

    def unit_key(self, sid):
        s = self.space_by_id.get(sid)
        if not s or not s.get("unit"):
            return None
        return f"{s['level']}-{s['unit']}"

    def units(self) -> dict:
        """{unit key: [space ids]}"""
        out: dict = {}
        for s in self.spaces:
            k = self.unit_key(s["id"])
            if k:
                out.setdefault(k, []).append(s["id"])
        return out

    def devices_of(self, dtype, level=None):
        return [d for d in self.devices if d.get("type") == dtype and (level is None or d.get("level") == level)]

    def devices_in_space(self, dtype, sid):
        return [d for d in self.devices_of(dtype) if self.locate(d) == sid]

    def doors_of_space(self, sid):
        return [d for d in self.doors if sid in (d.get("from_space"), d.get("to_space"))]

    def stair_regions(self, level):
        """[(id, polygon)] for stair cores serving the level and stair-type spaces on it."""
        out = [(c["id"], self.core_poly[c["id"]]) for c in self.cores
               if c.get("type") == "stair" and level in self.core_levels(c) and self.core_poly.get(c["id"]) is not None]
        out += [(s["id"], self.space_poly[s["id"]]) for s in self.spaces_on(level, {"stair"})
                if self.space_poly.get(s["id"]) is not None]
        return out

    def level_footprint(self, level):
        from shapely.ops import unary_union
        polys = [self.space_poly[s["id"]] for s in self.spaces_on(level) if self.space_poly.get(s["id"]) is not None
                 and self.stype(s["id"]) != "exterior"]
        polys += [self.core_poly[c["id"]] for c in self.cores
                  if level in self.core_levels(c) and self.core_poly.get(c["id"]) is not None]
        if not polys:
            return None
        return unary_union([p.buffer(0.05) for p in polys]).buffer(-0.05)

    def footprint(self):
        from shapely.ops import unary_union
        fps = [f for f in (self.level_footprint(lv) for lv in self.level_ids) if f is not None and not f.is_empty]
        return unary_union(fps) if fps else None

    def top_m(self):
        if not self.levels:
            return None
        return max(lv.get("elevation_m", 0.0) + lv.get("height_m", 0.0) for lv in self.levels)


# ====================================================================== result helpers
def result(status, measured, limit, unit="", method="", items=None, fixes=None, required=None, notes=None,
           elements=None):
    return {"status": status, "measured": measured, "limit": limit, "unit": unit, "method": method,
            "items": items or [], "fixes": fixes or [], "required_inputs": required or [],
            "notes": notes or [], "elements": sorted(set(elements or []))}


def fix(action, target, description, level=None, at_m=None, element_type=None, **kw):
    f = {"action": action, "target": target, "element_type": element_type, "level": level,
         "at_m": at_m, "description": description}
    f.update(kw)
    return f


def _no_data(what, required):
    return result("CHECK", None, None, method=f"no {what} in the model", required=[required])


# ====================================================================== rule functions — egress
def check_exits_per_storey(m: Model, rule: dict, ctx: dict) -> dict:
    min_ex = P(rule, "min_exits_per_storey", 2)
    se_units = P(rule, "single_exit_max_units_per_storey", 0)
    se_storeys = P(rule, "single_exit_max_storeys", 0)
    if not any(d.get("exit") for d in m.doors):
        return _no_data("exit doors", "doors flagged exit: true (exit stair / exterior doors)")
    units = m.units()
    items, fixes, worst = [], [], None
    for lv in m.level_ids:
        if not m.spaces_on(lv):
            continue
        exits = sorted({d.get("to_space") for d in m.doors if d.get("level") == lv and d.get("exit")})
        n_units = len([k for k in units if k.startswith(f"{lv}-")])
        ok = len(exits) >= min_ex or (len(exits) >= 1 and n_units <= se_units and m.n_storeys <= se_storeys)
        worst = len(exits) if worst is None else min(worst, len(exits))
        items.append({"level": lv, "units": n_units, "exits": len(exits), "exit_targets": exits, "ok": ok})
        if not ok:
            fixes.append(fix("provide", lv, f"provide a second exit (stair) reachable from {lv} ({n_units} units, "
                             f"{len(exits)} exit) or reduce to <= {se_units} units/storey and <= {se_storeys} storeys "
                             f"for a single exit", level=lv, element_type="exit_stair"))
    status = "FAIL" if fixes else "PASS"
    return result(status, worst, min_ex, "exits/storey",
                  f"distinct exit targets per level; single exit allowed if units <= {se_units} and "
                  f"storeys <= {se_storeys} (building has {m.n_storeys})", items, fixes,
                  elements=[f["target"] for f in fixes])


def check_floor_area(m: Model, rule: dict, ctx: dict) -> dict:
    lim = P(rule, "max_floor_area_m2")
    items, fixes, worst = [], [], 0.0
    for lv in m.level_ids:
        fp = m.level_footprint(lv)
        if fp is None:
            continue
        a = fp.area
        worst = max(worst, a)
        items.append({"level": lv, "area_m2": round(a, 1)})
        if a > lim:
            fixes.append(fix("provide", lv, f"{lv} floor area {a:.0f} m2 > {lim} m2: add a fire wall / compartment "
                             f"split, or confirm the allowable-area increase from the code text", level=lv,
                             element_type="fire_wall"))
    if not items:
        return _no_data("space polygons", "space polygon_m per level")
    return result("FAIL" if fixes else "PASS", _r(worst, 1), lim, "m2", "union of space + core polygons per level",
                  items, fixes)


def _travel_graph(m: Model, level):
    import networkx as nx
    G = nx.Graph()
    doors = [d for d in m.doors if d.get("level") == level and d.get("at_m")]
    for d in doors:
        G.add_node(d["id"], at=d["at_m"])
        if d.get("exit"):
            G.add_edge(d["id"], "EXIT", weight=0.0)
    by_space: dict = {}
    for d in doors:
        for s in (d.get("from_space"), d.get("to_space")):
            if s:
                by_space.setdefault(s, []).append(d)
    for ds in by_space.values():
        for i, a in enumerate(ds):
            for b in ds[i + 1:]:
                G.add_edge(a["id"], b["id"], weight=_d2(a["at_m"], b["at_m"]))
    dist = nx.single_source_dijkstra_path_length(G, "EXIT", weight="weight") if "EXIT" in G else {}
    return dist, by_space, doors


def _remote_points(poly):
    pts = list(poly.exterior.coords)[:-1]
    mids = [((pts[i][0] + pts[(i + 1) % len(pts)][0]) / 2, (pts[i][1] + pts[(i + 1) % len(pts)][1]) / 2)
            for i in range(len(pts))]
    return pts + mids


def check_travel_distance(m: Model, rule: dict, ctx: dict) -> dict:
    lim = P(rule, "max_travel_distance_m")
    factor = P(rule, "straight_line_factor", 1.5)
    excl = set(P(rule, "exclude_space_types", []) or [])
    exit_targets = {d.get("to_space") for d in m.doors if d.get("exit")}
    if not any(d.get("exit") for d in m.doors):
        return _no_data("exit doors", "doors flagged exit: true")
    items, fixes, worst, methods = [], [], 0.0, set()
    for lv in m.level_ids:
        dist, by_space, doors = _travel_graph(m, lv)
        exit_doors = [d for d in doors if d.get("exit")]
        for s in m.spaces_on(lv):
            sid = s["id"]
            poly = m.space_poly.get(sid)
            if m.stype(sid) in excl or sid in exit_targets or poly is None:
                continue
            reach = [d for d in by_space.get(sid, []) if d["id"] in dist]
            pts = _remote_points(poly)
            if reach:
                td = max(min(_d2(p, d["at_m"]) + dist[d["id"]] for d in reach) for p in pts)
                how = "graph"
            elif exit_doors:
                td = max(min(_d2(p, d["at_m"]) for d in exit_doors) for p in pts) * factor
                how = f"straight-line x {factor}"
            else:
                items.append({"space": sid, "travel_m": None, "method": "no exit on level"})
                fixes.append(fix("provide", sid, f"no exit reachable from {sid} on {lv}: add door path to an exit",
                                 level=lv, element_type="door"))
                continue
            methods.add(how)
            worst = max(worst, td)
            items.append({"space": sid, "travel_m": round(td, 2), "method": how})
            if td > lim:
                fixes.append(fix("provide", sid, f"travel distance from {sid} is {td:.1f} m > {lim} m: add an exit "
                                 f"closer to {sid} or re-plan the route", level=lv, element_type="exit"))
    if not items:
        return _no_data("occupied spaces with polygons", "space polygon_m and doors with at_m")
    return result("FAIL" if fixes else "PASS", _r(worst), lim, "m",
                  "travel distance via " + " / ".join(sorted(methods) or ["-"]) +
                  " (networkx over doors; most remote polygon point)", items, fixes,
                  elements=[f["target"] for f in fixes])


def check_exit_door_swing(m: Model, rule: dict, ctx: dict) -> dict:
    req = P(rule, "required_swing", "out")
    exits = [d for d in m.doors if d.get("exit")]
    if not exits:
        return _no_data("exit doors", "doors flagged exit: true")
    bad = [d for d in exits if d.get("swing") not in (req, None)]
    unknown = [d["id"] for d in exits if d.get("swing") is None]
    fixes = [fix("reverse_swing", d["id"], f"reverse swing of {d['id']} ({d.get('level')}) to open toward "
                 f"{d.get('to_space')} (direction of egress)", level=d.get("level"), at_m=d.get("at_m"),
                 element_type="door") for d in bad]
    status = "FAIL" if bad else ("CHECK" if unknown else "PASS")
    return result(status, len(bad), 0, "doors swinging against egress",
                  f"{len(exits)} exit doors; required swing '{req}' (toward to_space)",
                  [{"door": d["id"], "swing": d.get("swing")} for d in exits], fixes,
                  [f"swing of exit doors {unknown}"] if unknown else None, elements=[d["id"] for d in bad])


def check_escape_windows(m: Model, rule: dict, ctx: dict) -> dict:
    a_min = P(rule, "min_openable_area_m2")
    w_min = P(rule, "min_clear_width_mm")
    h_min = P(rule, "min_clear_height_mm")
    sill_max = P(rule, "max_sill_height_mm")
    beds = [s for s in m.spaces if m.stype(s["id"]) == "bedroom"]
    if not beds:
        return _no_data("bedrooms", "spaces of type bedroom")
    items, fixes, required, worst = [], [], [], None
    for b in beds:
        wins = [w for w in m.windows if m.locate(w) == b["id"] and w.get("egress")]
        best, ok = None, False
        for w in wins:
            vals = [w.get("openable_area_m2"), w.get("width_mm"), w.get("height_mm"), w.get("sill_mm")]
            if None in vals:
                required.append(f"openable_area_m2/width_mm/height_mm/sill_mm of window {w['id']}")
                continue
            good = vals[0] >= a_min and vals[1] >= w_min and vals[2] >= h_min and vals[3] <= sill_max
            best = vals[0] if best is None else max(best, vals[0])
            ok = ok or good
        items.append({"bedroom": b["id"], "egress_windows": [w["id"] for w in wins], "ok": ok})
        if best is not None:
            worst = best if worst is None else min(worst, best)
        if not ok and not (wins and required):
            fixes.append(fix("provide", b["id"], f"provide an egress window in {b['id']}: openable >= {a_min} m2, "
                             f"width >= {w_min} mm, height >= {h_min} mm, sill <= {sill_max} mm",
                             level=b.get("level"), element_type="window"))
    status = "FAIL" if fixes else ("CHECK" if required else "PASS")
    return result(status, _r(worst), a_min, "m2 openable (worst bedroom)",
                  f"each bedroom needs >= 1 egress window meeting area, width {w_min} mm, height {h_min} mm, "
                  f"sill {sill_max} mm", items, fixes, sorted(set(required)), elements=[f["target"] for f in fixes])


# ====================================================================== fire
def check_enclosure_rating(m: Model, rule: dict, ctx: dict) -> dict:
    types = set(P(rule, "core_types", ["stair", "elevator"]))
    thr = P(rule, "storeys_threshold", 4)
    req = P(rule, "min_rating_h_at_or_above_threshold") if m.n_storeys >= thr else P(rule, "min_rating_h_below_threshold")
    cores = [c for c in m.cores if c.get("type") in types]
    if not cores:
        return _no_data("stair/elevator cores", "cores of type stair/elevator with enclosure_rating_h")
    bad = [c for c in cores if c.get("enclosure_rating_h") is not None and c["enclosure_rating_h"] < req]
    unknown = [c["id"] for c in cores if c.get("enclosure_rating_h") is None]
    rated = [c["enclosure_rating_h"] for c in cores if c.get("enclosure_rating_h") is not None]
    fixes = [fix("upgrade", c["id"], f"upgrade {c['type']} enclosure {c['id']} from {c['enclosure_rating_h']} h to "
                 f">= {req} h (walls and door assemblies)", element_type="core") for c in bad]
    status = "FAIL" if bad else ("CHECK" if unknown else "PASS")
    return result(status, min(rated) if rated else None, req, "h",
                  f"{m.n_storeys} storeys (threshold {thr}) -> required {req} h",
                  [{"core": c["id"], "rating_h": c.get("enclosure_rating_h")} for c in cores], fixes,
                  [f"enclosure_rating_h of cores {unknown}"] if unknown else None, elements=[c["id"] for c in bad])


def check_stair_elevator_separation(m: Model, rule: dict, ctx: dict) -> dict:
    tol = P(rule, "max_overlap_m2", 0.01)
    stairs = [c for c in m.cores if c.get("type") == "stair" and m.core_poly.get(c["id"]) is not None]
    lifts = [c for c in m.cores if c.get("type") == "elevator" and m.core_poly.get(c["id"]) is not None]
    if not stairs:
        return _no_data("stair cores", "stair cores with polygon_m")
    if not lifts:
        return result("PASS", 0.0, tol, "m2", "no elevator cores in model")
    items, fixes, worst = [], [], 0.0
    for s in stairs:
        for e in lifts:
            if not set(m.core_levels(s)) & set(m.core_levels(e)):
                continue
            ov = m.core_poly[s["id"]].intersection(m.core_poly[e["id"]]).area
            worst = max(worst, ov)
            items.append({"stair": s["id"], "elevator": e["id"], "overlap_m2": round(ov, 3)})
            if ov > tol:
                fixes.append(fix("relocate", e["id"], f"elevator {e['id']} overlaps stair enclosure {s['id']} by "
                                 f"{ov:.2f} m2: give the hoistway its own rated enclosure outside the stair",
                                 element_type="core"))
    return result("FAIL" if fixes else "PASS", _r(worst, 3), tol, "m2 overlap", "shapely intersection of core plans",
                  items, fixes, elements=[f["target"] for f in fixes])


def check_fdc_location(m: Model, rule: dict, ctx: dict) -> dict:
    off = P(rule, "max_offset_from_facade_m")
    dmax = P(rule, "max_distance_to_access_m")
    fdcs = m.devices_of("fdc")
    ground = m.level_ids[0] if m.level_ids else None
    fp = m.level_footprint(ground) if ground else None
    access = m.site.get("fire_access_points_m")
    if fp is None:
        return _no_data("ground floor footprint", "space polygons on the ground level")
    if not fdcs:
        at = None
        if access:
            from shapely.ops import nearest_points
            p = nearest_points(fp.exterior if hasattr(fp, "exterior") else fp.boundary, _pt(access[0]))[0]
            at = [round(p.x, 3), round(p.y, 3)]
        return result("FAIL", 0, 1, "FDC", "no device of type fdc", fixes=[fix(
            "add", ground, "add FDC on the exterior wall nearest the fire department access point"
            + (f" at {at}" if at else ""), level=ground, at_m=at, element_type="fdc")],
            required=None if access else ["site.fire_access_points_m (fire department access / hydrant)"])
    items, fixes, required, worst = [], [], [], 0.0
    for f in fdcs:
        p = _pt(f["at_m"])
        d_facade = fp.boundary.distance(p)
        inside_deep = fp.contains(p) and d_facade > off
        d_acc = min(_d2(f["at_m"], a) for a in access) if access else None
        ok = not inside_deep and d_facade <= off and (d_acc is None or d_acc <= dmax)
        worst = max(worst, d_acc or 0.0)
        items.append({"fdc": f["id"], "facade_offset_m": round(d_facade, 2),
                      "distance_to_access_m": _r(d_acc), "ok": ok})
        if not ok:
            fixes.append(fix("relocate", f["id"], f"move FDC {f['id']} onto the exterior facade (offset {d_facade:.1f} m)"
                             + (f" within {dmax} m of access (now {d_acc:.1f} m)" if d_acc is not None else ""),
                             level=f.get("level"), element_type="fdc"))
    if not access:
        required.append("site.fire_access_points_m (fire department access / hydrant location)")
    status = "FAIL" if fixes else ("CHECK" if required else "PASS")
    return result(status, _r(worst) if access else None, dmax, "m to access",
                  f"FDC within {off} m of ground floor facade line and within {dmax} m of access", items, fixes,
                  required, elements=[f["target"] for f in fixes])


def check_pull_stations(m: Model, rule: dict, ctx: dict) -> dict:
    dmax = P(rule, "max_distance_from_exit_door_m")
    exits = [d for d in m.doors if d.get("exit") and d.get("at_m")]
    if not exits:
        return _no_data("exit doors", "doors flagged exit: true with at_m")
    items, fixes, worst = [], [], 0.0
    for d in exits:
        ps = m.devices_of("pull_station", d.get("level"))
        dist = min((_d2(d["at_m"], p["at_m"]) for p in ps), default=float("inf"))
        worst = max(worst, dist)
        items.append({"door": d["id"], "nearest_pull_station_m": _r(dist)})
        if dist > dmax:
            c = m.centroid(d.get("from_space")) or d["at_m"]
            at = _toward(d["at_m"], c, 0.5) + [round(m.level_by_id.get(d.get("level"), {}).get("elevation_m", 0) + 1.2, 3)]
            fixes.append(fix("add", d["id"], f"add pull station within {dmax} m of exit door {d['id']} "
                             f"({d.get('level')}) at {at}", level=d.get("level"), at_m=at, element_type="pull_station"))
    return result("FAIL" if fixes else "PASS", _r(worst), dmax, "m", "horizontal distance exit door -> nearest pull "
                  "station on the same level", items, fixes, elements=[f["target"] for f in fixes])


def check_smoke_in_bedrooms(m: Model, rule: dict, ctx: dict) -> dict:
    types = set(P(rule, "bedroom_types", ["bedroom"]))
    beds = [s for s in m.spaces if m.stype(s["id"]) in types]
    if not beds:
        return _no_data("bedrooms", "spaces of type bedroom")
    missing = [b for b in beds if not m.devices_in_space("smoke_detector", b["id"])]
    fixes = []
    for b in missing:
        c = m.centroid(b["id"])
        at = c + [m.ceiling_z(b["level"])] if c else None
        fixes.append(fix("add", b["id"], f"add smoke detector in {b['id']} at room centre {at}", level=b["level"],
                         at_m=at, element_type="smoke_detector", system="fire_alarm"))
    return result("FAIL" if missing else "PASS", len(missing), 0, "bedrooms without detector",
                  f"{len(beds)} bedrooms checked", [{"bedroom": b["id"]} for b in missing], fixes,
                  elements=[b["id"] for b in missing])


def check_smoke_outside_sleeping(m: Model, rule: dict, ctx: dict) -> dict:
    types = set(P(rule, "bedroom_types", ["bedroom"]))
    ignore = set(P(rule, "ignore_adjacent_types", []) or [])
    dmax = P(rule, "max_distance_from_bedroom_door_m")
    beds = [s for s in m.spaces if m.stype(s["id"]) in types]
    if not beds:
        return _no_data("bedrooms", "spaces of type bedroom")
    items, fixes, required, worst = [], [], [], 0.0
    for b in beds:
        best, cand = float("inf"), None
        for d in m.doors_of_space(b["id"]):
            other = d["to_space"] if d.get("from_space") == b["id"] else d.get("from_space")
            if not other or m.stype(other) in types or m.stype(other) in ignore or not d.get("at_m"):
                continue
            cand = cand or (d, other)
            for sd in m.devices_in_space("smoke_detector", other):
                best = min(best, _d2(d["at_m"], sd["at_m"]))
        if cand is None:
            required.append(f"door from {b['id']} to a circulation/living space")
            continue
        worst = max(worst, best)
        items.append({"bedroom": b["id"], "adjacent_space": cand[1], "nearest_detector_m": _r(best)})
        if best > dmax:
            d, other = cand
            c = m.centroid(other) or d["at_m"]
            at = _toward(d["at_m"], c, 0.5) + [m.ceiling_z(b["level"])]
            fixes.append(fix("add", other, f"add smoke detector in {other} outside {b['id']} within {dmax} m of door "
                             f"{d['id']}, at {at}", level=b["level"], at_m=at, element_type="smoke_detector",
                             system="fire_alarm"))
    status = "FAIL" if fixes else ("CHECK" if required else "PASS")
    return result(status, _r(worst), dmax, "m (bedroom door -> detector outside)",
                  "detector in the non-bedroom space beyond each bedroom door", items, fixes, required,
                  elements=[f["target"] for f in fixes])


def check_sprinkler_coverage(m: Model, rule: dict, ctx: dict) -> dict:
    cov = P(rule, "max_coverage_per_head_m2")
    exempt = set(P(rule, "exempt_space_types", []) or [])
    spaces = [s for s in m.spaces if m.stype(s["id"]) not in exempt]
    if not spaces:
        return _no_data("spaces", "spaces with polygon_m")
    items, fixes, worst = [], [], 0.0
    for s in spaces:
        heads = m.devices_in_space("sprinkler", s["id"])
        c = min([cov] + [h.get("props", {}).get("coverage_m2") for h in heads if h.get("props", {}).get("coverage_m2")])
        a = m.area(s["id"])
        need = max(1, math.ceil(a / c - 1e-9)) if a > 0 else 0
        per = a / len(heads) if heads else float("inf")
        worst = max(worst, per if a > 0 else 0.0)
        items.append({"space": s["id"], "area_m2": round(a, 2), "heads": len(heads), "required": need})
        if len(heads) < need:
            n = need - len(heads)
            ctr = m.centroid(s["id"])
            fixes.append(fix("add", s["id"], f"add {n} sprinkler head(s) in {s['id']} ({a:.1f} m2, {len(heads)} "
                             f"present, {need} required at {c} m2/head)", level=s["level"],
                             at_m=(ctr + [m.ceiling_z(s["level"], 0.05)]) if ctr else None,
                             element_type="sprinkler", system="sprinkler", count=n))
    return result("FAIL" if fixes else "PASS", _r(worst), cov, "m2 per head (worst space)",
                  "heads required = ceil(area / coverage)", items, fixes, elements=[f["target"] for f in fixes])


def check_standpipe_valves(m: Model, rule: dict, ctx: dict) -> dict:
    thr = P(rule, "required_from_storeys")
    dmax = P(rule, "max_distance_from_stair_m")
    stairs = [c for c in m.cores if c.get("type") == "stair" and m.core_poly.get(c["id"]) is not None]
    if not stairs:
        return _no_data("stair cores", "stair cores with polygon_m")
    if m.n_storeys < thr:
        return result("PASS", m.n_storeys, thr, "storeys", f"not required: {m.n_storeys} storeys < {thr} "
                      "(threshold is a typical value — confirm)")
    items, fixes = [], []
    for c in stairs:
        poly = m.core_poly[c["id"]]
        for lv in m.core_levels(c):
            hv = [h for h in m.devices_of("hose_valve", lv) if poly.distance(_pt(h["at_m"])) <= dmax]
            items.append({"stair": c["id"], "level": lv, "hose_valves": [h["id"] for h in hv]})
            if not hv:
                ctr = [round(poly.centroid.x, 3), round(poly.centroid.y, 3),
                       round(m.level_by_id[lv].get("elevation_m", 0) + 1.0, 3)]
                fixes.append(fix("add", f"{c['id']}@{lv}", f"add standpipe hose valve in {c['id']} at {lv} landing "
                                 f"{ctr}", level=lv, at_m=ctr, element_type="hose_valve", system="standpipe"))
    return result("FAIL" if fixes else "PASS", len(fixes), 0, "stair-levels without hose valve",
                  f"hose valve within {dmax} m of each stair on each level served", items, fixes,
                  elements=[f["target"].split("@")[0] for f in fixes])


def check_no_receptacles_in_stairs(m: Model, rule: dict, ctx: dict) -> dict:
    lim = P(rule, "max_receptacles", 0)
    found, fixes = [], []
    for r in m.devices_of("receptacle"):
        lv = r.get("level")
        sid = m.locate(r)
        hit = sid if m.stype(sid) == "stair" else None
        poly = m.space_poly.get(sid) if hit else None
        if not hit and r.get("at_m"):
            for rid, p in m.stair_regions(lv):
                if p.contains(_pt(r["at_m"])):
                    hit, poly = rid, p
                    break
        if hit:
            found.append({"receptacle": r["id"], "stair": hit, "level": lv})
            at = None
            if poly is not None and r.get("at_m"):
                from shapely.ops import nearest_points
                b = nearest_points(poly.exterior, _pt(r["at_m"]))[0]
                c = poly.centroid
                at = _toward([b.x, b.y], [2 * b.x - c.x, 2 * b.y - c.y], 0.3)
            fixes.append(fix("relocate", r["id"], f"remove receptacle {r['id']} from stair {hit} ({lv}); relocate "
                             f"outside the stair enclosure" + (f" near {at}" if at else ""), level=lv, at_m=at,
                             element_type="receptacle", system="electrical"))
    return result("FAIL" if len(found) > lim else "PASS", len(found), lim, "receptacles in stairs",
                  "receptacle space type stair or point inside a stair core polygon", found, fixes,
                  elements=[f["receptacle"] for f in found])


# ====================================================================== plumbing / mechanical
def _seg_len(s) -> float:
    return _d3(s["start_m"], s["end_m"])


def check_trap_arm_length(m: Model, rule: dict, ctx: dict) -> dict:
    table = {float(k): float(v) for k, v in (P(rule, "max_length_m_by_size_mm") or {}).items()}
    arms = [s for s in m.segments if s.get("role") == "trap_arm"]
    if not arms:
        return _no_data("trap arm segments", "drainage segments with role trap_arm")
    sizes = sorted(table)
    items, fixes, required, worst = [], [], [], 0.0
    for s in arms:
        size = s.get("size_mm")
        if not isinstance(size, (int, float)):
            required.append(f"size_mm of trap arm {s['id']}")
            continue
        key = max([k for k in sizes if k <= size + 1e-6], default=sizes[0])
        lim = table[key]
        L = _seg_len(s)
        worst = max(worst, L / lim)
        items.append({"segment": s["id"], "size_mm": size, "length_m": round(L, 2), "max_m": lim})
        if L > lim:
            fixes.append(fix("reroute", s["id"], f"trap arm {s['id']} (DN{size}) is {L:.2f} m > {lim} m: move the vent "
                             f"connection / stack closer to fixture {s.get('from')} or upsize", level=s.get("level"),
                             element_type="segment", system="drainage"))
    status = "FAIL" if fixes else ("CHECK" if required else "PASS")
    return result(status, _r(worst, 3), 1.0, "length / max length (worst)",
                  "3D length of each trap_arm segment vs size table (largest table size <= pipe size)", items,
                  fixes, required, elements=[f["target"] for f in fixes])


def check_fixture_venting(m: Model, rule: dict, ctx: dict) -> dict:
    types = set(P(rule, "vented_fixture_types", []) or [])
    fx = [f for f in m.fixtures if f.get("type") in types]
    if not fx:
        return _no_data("drained fixtures", "fixtures (wc, basin, shower ...)")
    conn = {c.get("fixture"): c for c in m.connections}
    vents = {s["id"] for s in m.segments if s.get("system") == "vent"}
    missing, fixes = [], []
    for f in fx:
        v = conn.get(f["id"], {}).get("vent")
        vs = v if isinstance(v, list) else [v] if v else []
        if not any(x in vents for x in vs):
            missing.append(f["id"])
            fixes.append(fix("add", f["id"], f"add vent for fixture {f['id']} (connect its trap arm to a vent "
                             f"within the trap-arm limit)", level=f.get("level"), at_m=f.get("at_m"),
                             element_type="segment", system="vent"))
    return result("FAIL" if missing else "PASS", len(missing), 0, "fixtures without vent",
                  f"{len(fx)} fixtures; connections[].vent must reference a vent segment",
                  [{"fixture": x} for x in missing], fixes, elements=missing)


def _follow(m: Model, start: dict, system: str) -> list[dict]:
    chain, seen, cur = [start], {start["id"]}, start
    while True:
        nxt = [s for s in m.segments if s.get("system") == system and s["id"] not in seen
               and (s.get("from") == cur["id"] or cur.get("to") == s["id"])]
        if not nxt:
            return chain
        cur = nxt[0]
        seen.add(cur["id"])
        chain.append(cur)


def _angle_deg(a, b) -> float:
    va = [a["end_m"][i] - a["start_m"][i] for i in range(3)]
    vb = [b["end_m"][i] - b["start_m"][i] for i in range(3)]
    na, nb = math.sqrt(sum(x * x for x in va)), math.sqrt(sum(x * x for x in vb))
    if na < 1e-9 or nb < 1e-9:
        return 0.0
    c = max(-1.0, min(1.0, sum(va[i] * vb[i] for i in range(3)) / (na * nb)))
    return math.degrees(math.acos(c))


def check_dryer_duct(m: Model, rule: dict, ctx: dict) -> dict:
    lim = P(rule, "max_developed_length_m")
    e90 = P(rule, "equiv_length_90_elbow_m")
    e45 = P(rule, "equiv_length_45_elbow_m")
    dryers = [f for f in m.fixtures if f.get("type") == "dryer"]
    if not dryers:
        return result("PASS", 0, lim, "m", "no dryers in model")
    items, fixes, worst = [], [], 0.0
    for d in dryers:
        starts = [s for s in m.segments if s.get("system") == "exhaust" and s.get("from") == d["id"]]
        if not starts:
            items.append({"dryer": d["id"], "developed_m": None})
            fixes.append(fix("add", d["id"], f"add exhaust duct from dryer {d['id']} to the exterior (<= {lim} m "
                             f"developed)", level=d.get("level"), at_m=d.get("at_m"), element_type="segment",
                             system="exhaust"))
            continue
        chain = _follow(m, starts[0], "exhaust")
        L = sum(_seg_len(s) for s in chain)
        angles = [_angle_deg(a, b) for a, b in zip(chain, chain[1:])]
        n45 = sum(1 for a in angles if 10 < a <= 60)
        n90 = sum(1 for a in angles if a > 60)
        dev = L + n90 * e90 + n45 * e45
        worst = max(worst, dev)
        items.append({"dryer": d["id"], "segments": [s["id"] for s in chain], "straight_m": round(L, 2),
                      "elbows_90": n90, "elbows_45": n45, "developed_m": round(dev, 2)})
        if dev > lim:
            fixes.append(fix("reroute", d["id"], f"dryer duct from {d['id']} developed length {dev:.2f} m > {lim} m "
                             f"({L:.2f} m straight + {n90}x90 + {n45}x45 elbows): reroute to the nearest exterior "
                             f"wall / remove elbows", level=d.get("level"), element_type="segment", system="exhaust",
                             segments=[s["id"] for s in chain]))
    return result("FAIL" if fixes else "PASS", _r(worst), lim, "m developed (worst)",
                  f"straight length + {e90} m per 90 deg elbow + {e45} m per 45 deg elbow", items, fixes,
                  elements=[f["target"] for f in fixes])


def _airflow_l_s(dev):
    p = dev.get("props", {}) or {}
    if p.get("airflow_l_s") is not None:
        return float(p["airflow_l_s"])
    if p.get("airflow_m3_h") is not None:
        return float(p["airflow_m3_h"]) / 3.6
    if p.get("airflow_cfm") is not None:
        return float(p["airflow_cfm"]) * 0.471947
    return None


def check_exhaust_airflow(m: Model, rule: dict, ctx: dict) -> dict:
    types = set(P(rule, "space_types", []) or [])
    qmin = P(rule, "min_airflow_l_s")
    spaces = [s for s in m.spaces if m.stype(s["id"]) in types]
    if not spaces:
        return result("PASS", None, qmin, "L/s", f"no spaces of type {sorted(types)}")
    items, fixes, required, worst = [], [], [], None
    for s in spaces:
        fans = m.devices_in_space("exhaust_fan", s["id"])
        flows = [_airflow_l_s(f) for f in fans]
        if fans and any(q is None for q in flows):
            required.append(f"props.airflow_l_s of exhaust devices in {s['id']}")
        q = sum(x for x in flows if x is not None)
        worst = q if worst is None else min(worst, q)
        items.append({"space": s["id"], "fans": [f["id"] for f in fans], "airflow_l_s": round(q, 1)})
        if q < qmin and not (fans and any(x is None for x in flows)):
            ctr = m.centroid(s["id"])
            fixes.append(fix("add" if not fans else "upsize", s["id"], f"{'add' if not fans else 'upsize'} exhaust "
                             f"in {s['id']} to >= {qmin} L/s (now {q:.0f} L/s)", level=s["level"],
                             at_m=(ctr + [m.ceiling_z(s["level"])]) if ctr else None, element_type="exhaust_fan",
                             system="exhaust"))
    status = "FAIL" if fixes else ("CHECK" if required else "PASS")
    return result(status, _r(worst, 1), qmin, "L/s (worst space)", "sum of props.airflow_l_s of exhaust_fan devices "
                  "in the space", items, fixes, required, elements=[f["target"] for f in fixes])


def check_submeters(m: Model, rule: dict, ctx: dict) -> dict:
    nmin = P(rule, "min_submeters_per_unit", 1)
    units = m.units()
    if not units:
        return _no_data("dwelling units", "spaces with unit ids")
    count = {k: 0 for k in units}
    for d in m.devices_of("submeter"):
        k = m.unit_key(m.locate(d))
        pu = (d.get("props") or {}).get("unit")
        if not k and pu:
            k = pu if pu in count else f"{d.get('level')}-{pu}"
        if k in count:
            count[k] += 1
    missing = [k for k, n in count.items() if n < nmin]
    fixes = []
    for k in missing:
        sids = units[k]
        entry = next((d for d in m.doors for s in sids if s in (d.get("from_space"), d.get("to_space"))
                      and ({d.get("from_space"), d.get("to_space")} - set(sids))), None)
        at = entry.get("at_m") if entry else m.centroid(sids[0])
        fixes.append(fix("add", k, f"add water submeter for unit {k} on its cold-water branch at the unit entry "
                         f"{at}", level=k.split("-")[0], at_m=at, element_type="submeter", system="cold_water"))
    return result("FAIL" if missing else "PASS", min(count.values()), nmin, "submeters per unit (min)",
                  f"{len(units)} units", [{"unit": k, "submeters": n} for k, n in count.items()], fixes,
                  elements=missing)


def check_zero_clashes(m: Model, rule: dict, ctx: dict) -> dict:
    lim = P(rule, "max_clashes", 0)
    cl = ctx.get("clashes")
    if cl is None:
        return result("CHECK", None, lim, "clashes", "no clash report supplied",
                      required=["clash report JSON from engine/clash.py (--clashes)"])
    lst = cl.get("clashes", []) if isinstance(cl, dict) else list(cl)
    fixes = []
    for c in lst:
        s = c.get("suggestion") or {}
        fixes.append(fix("reroute", s.get("move_element") or c.get("a"),
                         f"clash {c.get('id')} ({c.get('type')}) {c.get('a')} x {c.get('b')}: "
                         f"{s.get('action', 'reroute')} {s.get('move_element', c.get('a'))} by {s.get('by_mm', '?')} mm",
                         at_m=c.get("location_m"), element_type="segment", clash_id=c.get("id")))
    return result("FAIL" if len(lst) > lim else "PASS", len(lst), lim, "clashes", "count from engine/clash.py report",
                  [{"clash": c.get("id"), "a": c.get("a"), "b": c.get("b"), "type": c.get("type")} for c in lst],
                  fixes, elements=[x for c in lst for x in (c.get("a"), c.get("b")) if x])


# ====================================================================== local / site rules (placeholder zoning rules)
def _plot(m: Model):
    return _poly(m.site.get("plot_polygon_m"))


def _edges(m: Model, which: str):
    """[(index, LineString)] of plot edges: 'front' = site.front_edge_indices; 'side_rear' = the rest."""
    from shapely.geometry import LineString
    pts = m.site.get("plot_polygon_m") or []
    edges = [(i, LineString([tuple(pts[i][:2]), tuple(pts[(i + 1) % len(pts)][:2])])) for i in range(len(pts))]
    front = m.site.get("front_edge_indices")
    if front is None:
        return (edges if which != "front" else None), front
    return [e for e in edges if (e[0] in front) == (which == "front")], front


def check_site_setback(m: Model, rule: dict, ctx: dict) -> dict:
    which = P(rule, "edges", "side_rear")
    lim = P(rule, "min_setback_m", model=m)
    fp = m.footprint()
    if _plot(m) is None:
        return _no_data("plot boundary", "site.plot_polygon_m (survey coordinates)")
    if fp is None:
        return _no_data("building footprint", "space polygons")
    edges, front = _edges(m, which)
    if edges is None:
        return _no_data("front edge", "site.front_edge_indices (which plot edges face the road)")
    notes = [] if front is not None else ["site.front_edge_indices not given: all plot edges treated as side/rear"]
    items = [{"edge": i, "distance_m": round(fp.distance(e), 3)} for i, e in edges]
    d = min(x["distance_m"] for x in items)
    fixes = [] if d >= lim else [fix("relocate", "building", f"building is {d:.2f} m from plot edge(s) "
                                     f"{[x['edge'] for x in items if x['distance_m'] < lim]} (min {lim} m): shift "
                                     f"the building by {lim - d:.2f} m or apply for a variance", element_type="building")]
    return result("FAIL" if fixes else "PASS", d, lim, "m", f"min distance footprint (facade line, overhangs not "
                  f"modelled) to {which} edges", items, fixes, notes=notes)


def check_vrije_ruimte(m: Model, rule: dict, ctx: dict) -> dict:
    thr = P(rule, "facade_height_threshold_m", model=m)
    ratio = P(rule, "ratio_of_facade_height", model=m)
    g = m.site.get("lowest_original_ground_m")
    if _plot(m) is None:
        return _no_data("plot boundary", "site.plot_polygon_m")
    if g is None:
        return _no_data("ground level", "site.lowest_original_ground_m (ground level survey)")
    fp, top = m.footprint(), m.top_m()
    if fp is None or top is None:
        return _no_data("building footprint/levels", "space polygons and levels")
    h = top - g
    if h <= thr:
        return result("PASS", round(h, 2), thr, "m facade height", f"facade {h:.2f} m <= {thr} m: rule not triggered")
    need = ratio * h
    d = fp.distance(_plot(m).exterior)
    fixes = [] if d >= need else [fix("relocate", "building", f"free space {d:.2f} m < {ratio} x {h:.2f} m = "
                                      f"{need:.2f} m: shift building or lower facade", element_type="building")]
    return result("FAIL" if fixes else "PASS", round(d, 3), round(need, 3), "m", f"facade height {h:.2f} m "
                  f"(top of highest level - lowest original ground)", fixes=fixes)


def check_outbuildings_height(m: Model, rule: dict, ctx: dict) -> dict:
    width = P(rule, "vrije_ruimte_width_m", model=m)
    hmax = P(rule, "max_height_m", model=m)
    obs = m.site.get("outbuildings")
    plot = _plot(m)
    if plot is None:
        return _no_data("plot boundary", "site.plot_polygon_m")
    if obs is None:
        return _no_data("outbuildings list", "site.outbuildings (carport, sauna, pergola ... with polygon_m and "
                        "height_m; [] if none)")
    items, fixes, required = [], [], []
    for o in obs:
        p = _poly(o.get("polygon_m"))
        if p is None or o.get("height_m") is None:
            required.append(f"polygon_m and height_m of outbuilding {o.get('id')}")
            continue
        d = p.distance(plot.exterior)
        in_zone = d < width
        items.append({"outbuilding": o.get("id"), "distance_m": round(d, 2), "height_m": o["height_m"],
                      "in_vrije_ruimte": in_zone})
        if in_zone and o["height_m"] > hmax:
            fixes.append(fix("modify", o.get("id"), f"outbuilding {o.get('id')} is {o['height_m']} m high inside the "
                             f"free space ({d:.2f} m from boundary): lower to <= {hmax} m or move >= {width} m "
                             f"from the boundary", element_type="outbuilding"))
    status = "FAIL" if fixes else ("CHECK" if required else "PASS")
    return result(status, max([x["height_m"] for x in items if x["in_vrije_ruimte"]], default=0.0), hmax, "m",
                  f"outbuildings within {width} m of the boundary", items, fixes, required)


def check_pool_distance(m: Model, rule: dict, ctx: dict) -> dict:
    lim = P(rule, "min_distance_m", model=m)
    plot, pools = _plot(m), m.site.get("pools")
    if plot is None:
        return _no_data("plot boundary", "site.plot_polygon_m")
    if pools is None:
        return _no_data("pool data", "site.pools (polygon_m per pool; [] if none)")
    if not pools:
        return result("PASS", None, lim, "m", "no pools")
    items = [{"pool": p.get("id"), "distance_m": round(_poly(p["polygon_m"]).distance(plot.exterior), 3)}
             for p in pools]
    d = min(x["distance_m"] for x in items)
    fixes = [fix("relocate", x["pool"], f"pool {x['pool']} is {x['distance_m']} m from the boundary (min {lim} m): "
                 f"shift by {lim - x['distance_m']:.2f} m", element_type="pool") for x in items if x["distance_m"] < lim]
    return result("FAIL" if fixes else "PASS", d, lim, "m", "pool polygon to plot boundary (measuring point open: "
                  "water edge vs shell)", items, fixes)


def check_building_height(m: Model, rule: dict, ctx: dict) -> dict:
    lim = P(rule, "max_building_height_m", model=m)
    g = m.site.get("lowest_original_ground_m")
    top = m.top_m()
    if g is None:
        return _no_data("ground level", "site.lowest_original_ground_m (lowest original ground along the facade)")
    if top is None:
        return _no_data("levels", "levels with elevation_m and height_m")
    h = top - g
    fixes = [] if h <= lim else [fix("modify", "building", f"building height {h:.2f} m > {lim} m: lower the roof "
                                     f"or apply for a variance (version A within the rule)", element_type="building")]
    return result("FAIL" if fixes else "PASS", round(h, 3), lim, "m", "top of highest level - lowest original ground "
                  "(PV, balustrades, lift overrun not included)", fixes=fixes)


def check_density(m: Model, rule: dict, ctx: dict) -> dict:
    lim = P(rule, "min_land_per_dwelling_m2", model=m)
    area = m.site.get("plot_area_m2") or (_plot(m).area if _plot(m) is not None else None)
    n = len(m.units())
    if area is None:
        return _no_data("plot area", "site.plot_area_m2 or site.plot_polygon_m (survey)")
    if not n:
        return _no_data("dwelling units", "spaces with unit ids")
    v = area / n
    fixes = [] if v >= lim else [fix("modify", "programme", f"{v:.0f} m2 land per dwelling < {lim} m2: reduce to "
                                     f"<= {math.floor(area / lim)} dwellings or add land", element_type="programme")]
    return result("FAIL" if fixes else "PASS", round(v, 1), lim, "m2/dwelling", f"{area:.0f} m2 / {n} dwellings",
                  fixes=fixes)


def check_main_buildings_per_ha(m: Model, rule: dict, ctx: dict) -> dict:
    lim = P(rule, "max_main_buildings_per_ha", model=m)
    area = m.site.get("plot_area_m2") or (_plot(m).area if _plot(m) is not None else None)
    n = m.site.get("main_buildings_count")
    if area is None:
        return _no_data("plot area", "site.plot_area_m2 or site.plot_polygon_m")
    if n is None:
        return _no_data("main building count", "site.main_buildings_count (how the planning authority counts them is open)")
    v = n / (area / 10000.0)
    fixes = [] if v <= lim else [fix("modify", "programme", f"{v:.2f} main buildings/ha > {lim}", element_type="programme")]
    return result("FAIL" if fixes else "PASS", round(v, 2), lim, "1/ha", f"{n} / ({area:.0f} m2 / 10000)", fixes=fixes)


def check_within_plot(m: Model, rule: dict, ctx: dict) -> dict:
    lim = P(rule, "max_area_outside_m2", 0.0, model=m)
    plot, fp = _plot(m), m.footprint()
    if plot is None:
        return _no_data("plot boundary", "site.plot_polygon_m")
    if fp is None:
        return _no_data("building footprint", "space polygons")
    out = fp.difference(plot).area
    fixes = [] if out <= lim + 1e-6 else [fix("relocate", "building", f"{out:.2f} m2 of the footprint is outside the "
                                              "plot: move inside the boundary", element_type="building")]
    return result("FAIL" if fixes else "PASS", round(out, 3), lim, "m2 outside plot", "footprint minus plot polygon",
                  fixes=fixes)


def check_parking(m: Model, rule: dict, ctx: dict) -> dict:
    per = P(rule, "min_spaces_per_dwelling", model=m)
    n_units = len(m.units())
    have = m.site.get("parking_spaces")
    if have is None:
        return _no_data("parking count", "site.parking_spaces")
    need = math.ceil(per * n_units)
    fixes = [] if have >= need else [fix("add", "site", f"add {need - have} parking spaces ({have} < {need})",
                                         element_type="parking")]
    return result("FAIL" if fixes else "PASS", have, need, "spaces", f"{per} per dwelling x {n_units} dwellings",
                  fixes=fixes)


def check_fire_well_distance(m: Model, rule: dict, ctx: dict) -> dict:
    lim = P(rule, "max_distance_m", model=m)
    wells, fp = m.site.get("fire_wells_m"), m.footprint()
    if not wells:
        return _no_data("fire wells", "site.fire_wells_m (fire well / hydrant positions)")
    if fp is None:
        return _no_data("building footprint", "space polygons")
    d = min(fp.distance(_pt(w)) for w in wells)
    fixes = [] if d <= lim else [fix("add", "site", f"nearest fire well {d:.1f} m > {lim} m: add a fire well closer",
                                     element_type="fire_well")]
    return result("FAIL" if fixes else "PASS", round(d, 2), lim, "m", "footprint to nearest fire well", fixes=fixes)


def check_authority_input(m: Model, rule: dict, ctx: dict) -> dict:
    return result("CHECK", None, None, method="authority input required — cannot be computed from the model",
                  required=[P(rule, "required_input", "authority confirmation")])


# ====================================================================== runner
def _verified(rule: dict) -> bool:
    """A rule counts as verified only with a source document AND verified: true."""
    return bool(rule.get("verified") is True and rule.get("source_document")
                and rule.get("clause") not in (None, "", UNVERIFIED))


def run_rule(m: Model, rule: dict, ctx: dict) -> dict:
    fn = globals().get(rule.get("function", ""))
    if not callable(fn) or not rule["function"].startswith("check_"):
        res = result("CHECK", None, None, method=f"function {rule.get('function')!r} not found in engine/code_check.py",
                     required=[f"implement {rule.get('function')}"])
    else:
        try:
            res = fn(m, rule, ctx)
        except Exception as exc:  # one broken rule must not stop the report
            res = result("CHECK", None, None, method=f"error: {type(exc).__name__}: {exc}",
                         required=["model data for this rule (see error)"])
    if rule.get("scope") == "project_specific" and rule.get("id") not in m.site.get("confirmed_limits", {}) \
            and res["status"] != "CHECK":
        res["notes"].append(f"computed {res['status']} against a project-specific start value; reported CHECK until "
                            f"the limit is confirmed for this plot")
        res["required_inputs"].append(f"confirm limit for this plot (site.confirmed_limits['{rule['id']}'])")
        res["status"] = "CHECK"
    for f in res["fixes"]:
        f["rule_id"] = rule.get("id")
    lim_src = sorted({v.get("limit_source") for v in (rule.get("params") or {}).values()
                      if isinstance(v, dict) and v.get("limit_source")})
    out = {"rule_id": rule.get("id"), "rule_set": rule.get("rule_set"), "family": rule.get("family"),
           "check": rule.get("check"), "code": rule.get("code"), "clause": rule.get("clause") or UNVERIFIED,
           "clause_as_cited_in_source": rule.get("clause_as_cited_in_source"),
           "source_document": rule.get("source_document"), "source_page": rule.get("source_page"),
           "verified": _verified(rule), "scope": rule.get("scope"), "function": rule.get("function"),
           "limit_source": lim_src, **res, "symbol": SYMBOL[res["status"]]}
    if rule.get("verified") is True and not out["verified"]:
        out["notes"].append("rule says verified: true but has no source_document/clause — treated as unverified")
    return out


def run_checks(model: dict, rule_sets=None, clashes=None) -> dict:
    m = Model(model)
    names = rule_sets or default_rule_sets(model)
    if isinstance(names, str):
        names = [n.strip() for n in names.split(",") if n.strip()]
    rules = load_rules(names)
    ctx = {"clashes": clashes}
    results = [run_rule(m, r, ctx) for r in rules]
    n = {s: sum(r["status"] == s for r in results) for s in ("PASS", "FAIL", "CHECK")}
    if clashes is None:
        n_cl, cl_txt = None, "clashes not checked"
    else:
        lst = clashes.get("clashes", []) if isinstance(clashes, dict) else list(clashes)
        n_cl, cl_txt = len(lst), f"{len(lst)} clashes"
    headline = f"{n['PASS']}/{len(results)} checks passed · {cl_txt}"
    required = sorted({x for r in results for x in r["required_inputs"]} | set(model.get("required_inputs", [])))
    return {"stamp": DRAFT_STAMP, "project": model.get("project", ""),
            "generated": _dt.datetime.now().isoformat(timespec="seconds"), "rule_sets": names,
            "summary": {"total": len(results), "passed": n["PASS"], "failed": n["FAIL"], "check": n["CHECK"],
                        "n_clashes": n_cl, "verified_rules": sum(r["verified"] for r in results),
                        "headline": headline},
            "disclaimer": "Draft rule check against unverified typical limits. Not a compliance statement.",
            "assumptions": ASSUMPTIONS + list(model.get("assumptions", [])), "required_inputs": required,
            "results": results}


def fixes_doc(report: dict) -> dict:
    fixes = [f for r in report["results"] if r["status"] == "FAIL" for f in r["fixes"]]
    for i, f in enumerate(fixes, 1):
        f["fix_id"] = f"FX{i:03d}"
        f["approved"] = False
    return {"stamp": DRAFT_STAMP, "project": report["project"],
            "status": "PROPOSED — not applied. Re-route only after the user approves each fix (set approved: true).",
            "n_fixes": len(fixes), "fixes": fixes}


# ====================================================================== outputs
def _fmt(v, unit=""):
    if v is None:
        return "—"
    if isinstance(v, float):
        v = f"{v:.3g}" if abs(v) < 1000 else f"{v:.0f}"
    return f"{v} {unit}".strip()


def to_markdown(report: dict) -> str:
    s = report["summary"]
    L = [f"# Code check — {report['project']}", "", f"**{DRAFT_STAMP}**", "",
         f"## {s['headline']}", "",
         f"Rule sets: {', '.join(report['rule_sets'])} · PASS {s['passed']} · FAIL {s['failed']} · "
         f"CHECK {s['check']} · verified rules {s['verified_rules']}/{s['total']}", "",
         f"_{report['disclaimer']}_", "", "## Checks", ""]
    for r in report["results"]:
        fx = "; ".join(f["description"] for f in r["fixes"]) if r["status"] == "FAIL" else ""
        L.append(f"- {r['symbol']} **{r['rule_id']}** {r['check']} — measured {_fmt(r['measured'])} vs limit "
                 f"{_fmt(r['limit'])} {r['unit']} — {r['clause']}" + (f" ({r['code']})" if r.get('code') else "") +
                 f" — verified: {'yes' if r['verified'] else 'no'}" + (f" — fix: {fx}" if fx else "") +
                 (f" — needs: {'; '.join(r['required_inputs'])}" if r["required_inputs"] else ""))
    L += ["", "## Assumptions"] + [f"- {a}" for a in report["assumptions"]]
    if report["required_inputs"]:
        L += ["", "## Required inputs"] + [f"- {x}" for x in report["required_inputs"]]
    L += ["", f"**{DRAFT_STAMP}**", ""]
    return "\n".join(L)


def _font():
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    for p in ("/System/Library/Fonts/Supplemental/Arial Unicode.ttf", "/Library/Fonts/Arial Unicode.ttf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        if Path(p).exists():
            try:
                pdfmetrics.registerFont(TTFont("CAUni", p))
                return "CAUni"
            except Exception:
                continue
    return None


def write_pdf(report: dict, path: Path) -> Path:
    from xml.sax.saxutils import escape
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    font = _font()
    sym = SYMBOL if font else {"PASS": "PASS", "FAIL": "FAIL", "CHECK": "?"}
    ss = getSampleStyleSheet()
    base = font or "Helvetica"
    body = ParagraphStyle("b", parent=ss["Normal"], fontName=base, fontSize=7, leading=8.5)
    norm = ParagraphStyle("n", parent=ss["Normal"], fontName=base, fontSize=9)
    h2 = ParagraphStyle("h", parent=ss["Heading2"], fontName=base)
    title = ParagraphStyle("t", parent=ss["Title"], fontName=base)
    s = report["summary"]
    E = lambda x: escape(str(x))  # noqa: E731
    story = [Paragraph(f"Code check — {E(report['project'])}", title),
             Paragraph(f"<b>{E(DRAFT_STAMP)}</b>", norm), Spacer(1, 6),
             Paragraph(f"<b>{E(s['headline'])}</b>", ParagraphStyle("hl", parent=norm, fontSize=14, leading=18)),
             Paragraph(E(f"Rule sets: {', '.join(report['rule_sets'])} · FAIL {s['failed']} · CHECK {s['check']} · "
                         f"verified rules {s['verified_rules']}/{s['total']}. {report['disclaimer']}"), norm),
             Spacer(1, 6)]
    rows = [[Paragraph(f"<b>{h}</b>", body) for h in
             ("", "Rule", "Check", "Measured", "Limit", "Clause / code", "Verified", "Fix / needs")]]
    for r in report["results"]:
        fixes = [f["description"] for f in r["fixes"]] if r["status"] == "FAIL" else []
        fx = "; ".join(fixes[:5]) + (f"; … and {len(fixes) - 5} more (see fixes.json)" if len(fixes) > 5 else "")
        needs = list(r["required_inputs"])
        need = "; ".join(needs[:5]) + (f"; … +{len(needs) - 5} more" if len(needs) > 5 else "")
        rows.append([Paragraph(f"<b>{sym[r['status']]}</b>", body), Paragraph(E(r["rule_id"]), body),
                     Paragraph(E(r["check"]), body), Paragraph(E(_fmt(r["measured"])), body),
                     Paragraph(E(f"{_fmt(r['limit'])} {r['unit']}"), body),
                     Paragraph(E(f"{r['clause']} ({r.get('code') or r.get('source_document') or '-'})"), body),
                     Paragraph("yes" if r["verified"] else "no", body),
                     Paragraph(E(" | ".join(x for x in (fx, f"needs: {need}" if need else "") if x)), body)])
    t = Table(rows, colWidths=[22, 60, 182, 50, 70, 120, 36, 230], repeatRows=1)
    style = [("GRID", (0, 0), (-1, -1), 0.25, colors.grey), ("VALIGN", (0, 0), (-1, -1), "TOP"),
             ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey)]
    col = {"PASS": colors.Color(0.85, 0.95, 0.85), "FAIL": colors.Color(1, 0.85, 0.85),
           "CHECK": colors.Color(1, 0.96, 0.8)}
    for i, r in enumerate(report["results"], 1):
        style.append(("BACKGROUND", (0, i), (0, i), col[r["status"]]))
    t.setStyle(TableStyle(style))
    story += [t, Paragraph("Assumptions", h2)] + [Paragraph(E(f"- {a}"), body) for a in report["assumptions"]]
    if report["required_inputs"]:
        story += [Paragraph("Required inputs", h2)] + [Paragraph(E(f"- {x}"), body) for x in report["required_inputs"]]
    story += [Spacer(1, 8), Paragraph(f"<b>{E(DRAFT_STAMP)}</b>", norm)]

    def stamp(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica-Bold", 8)
        canvas.setFillColor(colors.red)
        canvas.drawString(30, 12, "DRAFT — " + DRAFT_STAMP.replace("DRAFT — ", ""))
        canvas.drawRightString(landscape(A4)[0] - 30, 12, f"page {doc.page}")
        canvas.restoreState()

    SimpleDocTemplate(str(path), pagesize=landscape(A4), leftMargin=24, rightMargin=24, topMargin=24,
                      bottomMargin=28).build(story, onFirstPage=stamp, onLaterPages=stamp)
    return path


def write_outputs(report: dict, out_dir) -> dict:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    paths = {"json": out / "code_check.json", "md": out / "code_check.md", "pdf": out / "code_check.pdf",
             "fixes": out / "fixes.json"}
    paths["json"].write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    paths["md"].write_text(to_markdown(report), encoding="utf-8")
    write_pdf(report, paths["pdf"])
    paths["fixes"].write_text(json.dumps(fixes_doc(report), indent=2, ensure_ascii=False), encoding="utf-8")
    return paths


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Code check of building_model.json against data/code_rules/*.yaml")
    ap.add_argument("command", choices=["check"])
    ap.add_argument("--input", required=True, help="building_model.json")
    ap.add_argument("--rules", default=None, help="comma list, e.g. US_generic,caribbean_template (default: from brief)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--clashes", default=None, help="clashes.json from engine/clash.py")
    a = ap.parse_args(argv)
    model = json.loads(Path(a.input).read_text(encoding="utf-8"))
    clashes = json.loads(Path(a.clashes).read_text(encoding="utf-8")) if a.clashes else None
    rep = run_checks(model, a.rules, clashes)
    paths = write_outputs(rep, a.out)
    print(json.dumps({"headline": rep["summary"]["headline"], **{k: rep["summary"][k] for k in
                      ("passed", "failed", "check", "total")},
                      "failed_rules": [r["rule_id"] for r in rep["results"] if r["status"] == "FAIL"],
                      "outputs": {k: str(v) for k, v in paths.items()}}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
