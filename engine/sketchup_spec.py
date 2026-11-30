"""sketchup_spec.py — strict validation and "lowering" of a Toolkit SketchUp drawing SPEC.

A SPEC (see docs/sketchup-spec.md) is the human/AI-friendly JSON: walls with openings, roofs, pools ...
`lower(spec)` turns it into a LOWERED document that contains only four node kinds:
  group (nesting) · prism (footprint polygon + z0 + height -> face + pushpull) ·
  mesh (explicit faces, used for gable roofs) · text (label)
Both the SketchUp Ruby builder (engine/sketchup_ruby/builder.rb) and the pure-Python preview read the
SAME lowered document, so what you preview is what SketchUp is asked to draw.

Units: metres. x east, y north, z up. Nothing here needs SketchUp.
DRAFT — concept geometry, not for construction.
"""
from __future__ import annotations

import math
import re
from typing import Any

SPEC_VERSION = 1
LOWERED_FORMAT = "constructai-sketchup-lowered"
LIMIT_M = 2000.0           # coordinates and sizes must stay within +-2 km
MAX_OBJECTS = 5000
MAX_DEPTH = 8
MAX_POINTS = 500
MODEL_STAMP = "DRAFT — concept, not for construction"
EPS = 1e-9

_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_\-]{0,62}$")
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")

_COMMON = {"type", "name", "layer", "material"}
_KEYS = {
    "extrude": (_COMMON | {"footprint", "z0", "height"}, {"footprint", "height"}),
    "box": (_COMMON | {"origin", "size"}, {"origin", "size"}),
    "slab": (_COMMON | {"footprint", "z0", "thickness"}, {"footprint", "thickness"}),
    "wall": (_COMMON | {"path", "thickness", "height", "z0", "openings"}, {"path", "thickness", "height"}),
    "roof": (_COMMON | {"kind", "footprint", "z0", "thickness", "parapet", "ridge_height", "ridge_dir",
                        "overhang"}, {"kind", "footprint"}),
    "pool": (_COMMON | {"origin", "size", "depth", "z0", "wall_thickness", "freeboard", "water_material"},
             {"origin", "size", "depth"}),
    "text": ({"type", "name", "layer", "text", "point"}, {"text", "point"}),
    "group": (_COMMON | {"objects"}, {"objects"}),
}
_TOP_KEYS = {"spec_version", "name", "description", "units", "materials", "objects", "scenes", "export"}
_OPENING_KEYS = {"kind", "segment", "offset", "width", "height", "sill", "glass"}
_PARAPET_KEYS = {"height", "thickness", "material"}
_SCENE_KEYS = {"name", "eye", "target"}
_EXPORT_KEYS = {"png", "dae", "width", "height"}
_MATERIAL_KEYS = {"rgb", "alpha"}


class SpecError(ValueError):
    """Raised with ALL validation messages (one per line)."""

    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("\n".join(errors))


# ----------------------------------------------------------------------------- validation helpers
def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


class _V:
    def __init__(self) -> None:
        self.errs: list[str] = []

    def err(self, path: str, msg: str) -> None:
        self.errs.append(f"{path}: {msg}")

    def num(self, v: Any, path: str, lo: float = -LIMIT_M, hi: float = LIMIT_M, positive: bool = False):
        if not _is_num(v):
            self.err(path, f"must be a finite number, got {v!r}")
            return None
        if positive and v <= 0:
            self.err(path, f"must be > 0, got {v}")
            return None
        if v < lo or v > hi:
            self.err(path, f"{v} outside allowed range [{lo:g}, {hi:g}] m")
            return None
        return float(v)

    def pt(self, v: Any, path: str, dims: int):
        if not isinstance(v, list) or len(v) != dims:
            self.err(path, f"must be a list of {dims} numbers")
            return None
        out = [self.num(c, f"{path}[{i}]") for i, c in enumerate(v)]
        return None if any(c is None for c in out) else out

    def poly(self, v: Any, path: str, closed_ok: bool = False):
        if not isinstance(v, list) or not 3 <= len(v) <= MAX_POINTS:
            self.err(path, f"must be a list of 3..{MAX_POINTS} [x, y] points")
            return None
        pts = [self.pt(p, f"{path}[{i}]", 2) for i, p in enumerate(v)]
        if any(p is None for p in pts):
            return None
        if closed_ok and _same(pts[0], pts[-1]):
            pts = pts[:-1]
        if len(pts) < 3:
            self.err(path, "needs at least 3 distinct points")
            return None
        for i in range(len(pts)):
            if _same(pts[i], pts[(i + 1) % len(pts)]):
                self.err(path, f"duplicate consecutive point at index {i}")
                return None
        if _self_intersects(pts):
            self.err(path, "polygon edges cross each other (self-intersection)")
            return None
        if abs(_area(pts)) < 1e-6:
            self.err(path, "polygon has (almost) zero area")
            return None
        return pts

    def label(self, v: Any, path: str, maxlen: int = 80) -> bool:
        if not isinstance(v, str) or not v.strip() or len(v) > maxlen or _CTRL_RE.search(v):
            self.err(path, f"must be a non-empty text of at most {maxlen} characters without control characters")
            return False
        return True

    def keys(self, obj: dict, allowed: set, required: set, path: str) -> None:
        for k in obj:
            if k not in allowed:
                self.err(path, f"unknown key {k!r} (allowed: {', '.join(sorted(allowed))})")
        for k in required:
            if k not in obj:
                self.err(path, f"missing required key {k!r}")


def _same(a, b) -> bool:
    return abs(a[0] - b[0]) < 1e-9 and abs(a[1] - b[1]) < 1e-9


def _area(pts) -> float:
    return 0.5 * sum(pts[i][0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * pts[i][1]
                     for i in range(len(pts)))


def _seg_cross(a, b, c, d) -> bool:
    def o(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    return o(a, b, c) * o(a, b, d) < -1e-12 and o(c, d, a) * o(c, d, b) < -1e-12


def _self_intersects(pts) -> bool:
    n = len(pts)
    for i in range(n):
        a, b = pts[i], pts[(i + 1) % n]
        for j in range(i + 1, n):
            if j == i or (j + 1) % n == i or (i + 1) % n == j:
                continue
            if _seg_cross(a, b, pts[j], pts[(j + 1) % n]):
                return True
    return False


# ----------------------------------------------------------------------------- validation
def validate(spec: Any) -> dict:
    """Validate strictly. Returns a summary dict; raises SpecError listing every problem."""
    v = _V()
    if not isinstance(spec, dict):
        raise SpecError(["spec: must be a JSON object"])
    v.keys(spec, _TOP_KEYS, {"spec_version", "name", "objects"}, "spec")
    if spec.get("spec_version") != SPEC_VERSION:
        v.err("spec_version", f"must be {SPEC_VERSION}")
    nm = spec.get("name")
    if not (isinstance(nm, str) and _NAME_RE.match(nm)):
        v.err("name", "must match [A-Za-z0-9][A-Za-z0-9_-]{0,62} (used as the .skp file name)")
    if "description" in spec:
        v.label(spec["description"], "description", 2000)
    if spec.get("units", "m") != "m":
        v.err("units", "only 'm' (metres) is supported")

    mats = spec.get("materials", {})
    if not isinstance(mats, dict):
        v.err("materials", "must be an object {name: {rgb:[r,g,b], alpha?}}")
        mats = {}
    for mn, md in mats.items():
        p = f"materials.{mn}"
        v.label(mn, p, 60)
        if not isinstance(md, dict):
            v.err(p, "must be an object")
            continue
        v.keys(md, _MATERIAL_KEYS, {"rgb"}, p)
        rgb = md.get("rgb")
        if not (isinstance(rgb, list) and len(rgb) == 3 and all(
                isinstance(c, int) and not isinstance(c, bool) and 0 <= c <= 255 for c in rgb)):
            v.err(p + ".rgb", "must be [r, g, b] integers 0..255")
        if "alpha" in md and not (_is_num(md["alpha"]) and 0.05 <= md["alpha"] <= 1.0):
            v.err(p + ".alpha", "must be a number between 0.05 and 1")

    objs = spec.get("objects")
    count = [0]
    if not isinstance(objs, list) or not objs:
        v.err("objects", "must be a non-empty list")
    else:
        _check_objects(v, objs, "objects", mats, 0, count)

    scenes = spec.get("scenes", [])
    if not isinstance(scenes, list) or len(scenes) > 20:
        v.err("scenes", "must be a list of at most 20 scenes")
        scenes = []
    seen = set()
    for i, s in enumerate(scenes):
        p = f"scenes[{i}]"
        if not isinstance(s, dict):
            v.err(p, "must be an object")
            continue
        v.keys(s, _SCENE_KEYS, _SCENE_KEYS, p)
        if v.label(s.get("name"), p + ".name", 60):
            if s["name"] in seen:
                v.err(p + ".name", "duplicate scene name")
            seen.add(s["name"])
        e, t = v.pt(s.get("eye"), p + ".eye", 3), v.pt(s.get("target"), p + ".target", 3)
        if e and t and math.dist(e, t) < 1e-6:
            v.err(p, "eye and target must differ")

    ex = spec.get("export", {})
    if not isinstance(ex, dict):
        v.err("export", "must be an object")
    else:
        v.keys(ex, _EXPORT_KEYS, set(), "export")
        for k in ("png", "dae"):
            if k in ex and not isinstance(ex[k], bool):
                v.err(f"export.{k}", "must be true or false")
        for k in ("width", "height"):
            if k in ex and not (isinstance(ex[k], int) and not isinstance(ex[k], bool) and 100 <= ex[k] <= 4096):
                v.err(f"export.{k}", "must be an integer 100..4096")

    if v.errs:
        raise SpecError(v.errs)
    return {"name": spec["name"], "objects": count[0], "materials": len(mats), "scenes": len(scenes)}


def _check_objects(v: _V, objs: list, path: str, mats: dict, depth: int, count: list) -> None:
    if depth > MAX_DEPTH:
        v.err(path, f"groups nested deeper than {MAX_DEPTH}")
        return
    for i, o in enumerate(objs):
        p = f"{path}[{i}]"
        count[0] += 1
        if count[0] > MAX_OBJECTS:
            v.err(p, f"more than {MAX_OBJECTS} objects")
            return
        if not isinstance(o, dict):
            v.err(p, "must be an object")
            continue
        t = o.get("type")
        if t not in _KEYS:
            v.err(p + ".type", f"must be one of {sorted(_KEYS)}, got {t!r}")
            continue
        allowed, required = _KEYS[t]
        v.keys(o, allowed, required, f"{p}({t})")
        for k in ("name", "layer"):
            if k in o:
                v.label(o[k], f"{p}.{k}", 60)
        for k in ("material", "water_material"):
            if k in o and o[k] not in mats:
                v.err(f"{p}.{k}", f"material {o[k]!r} is not defined in 'materials'")
        _CHECK[t](v, o, p, mats, depth, count)


def _chk_extrude(v, o, p, mats, depth, count):
    v.poly(o.get("footprint"), p + ".footprint")
    v.num(o.get("z0", 0), p + ".z0")
    v.num(o.get("height"), p + ".height", positive=True)


def _chk_box(v, o, p, mats, depth, count):
    v.pt(o.get("origin"), p + ".origin", 3)
    s = o.get("size")
    if not isinstance(s, list) or len(s) != 3:
        v.err(p + ".size", "must be [dx, dy, dz]")
    else:
        for i, c in enumerate(s):
            v.num(c, f"{p}.size[{i}]", positive=True)


def _chk_slab(v, o, p, mats, depth, count):
    v.poly(o.get("footprint"), p + ".footprint")
    v.num(o.get("z0", 0), p + ".z0")
    v.num(o.get("thickness"), p + ".thickness", hi=20, positive=True)


def _chk_wall(v, o, p, mats, depth, count):
    path = o.get("path")
    pts = None
    if not isinstance(path, list) or not 2 <= len(path) <= MAX_POINTS:
        v.err(p + ".path", f"must be a list of 2..{MAX_POINTS} [x, y] points")
    else:
        pts = [v.pt(q, f"{p}.path[{i}]", 2) for i, q in enumerate(path)]
        if any(q is None for q in pts):
            pts = None
        else:
            for i in range(len(pts) - 1):
                if _same(pts[i], pts[i + 1]):
                    v.err(p + ".path", f"zero-length segment {i}")
                    pts = None
                    break
    v.num(o.get("thickness"), p + ".thickness", hi=10, positive=True)
    H = v.num(o.get("height"), p + ".height", hi=500, positive=True)
    v.num(o.get("z0", 0), p + ".z0")
    ops = o.get("openings", [])
    if not isinstance(ops, list):
        v.err(p + ".openings", "must be a list")
        return
    per_seg: dict[int, list] = {}
    for j, op in enumerate(ops):
        q = f"{p}.openings[{j}]"
        if not isinstance(op, dict):
            v.err(q, "must be an object")
            continue
        v.keys(op, _OPENING_KEYS, {"kind", "offset", "width", "height"}, q)
        kind = op.get("kind")
        if kind not in ("window", "door"):
            v.err(q + ".kind", "must be 'window' or 'door'")
        seg = op.get("segment", 0)
        if not (isinstance(seg, int) and not isinstance(seg, bool) and seg >= 0):
            v.err(q + ".segment", "must be an integer >= 0")
            continue
        off = v.num(op.get("offset"), q + ".offset", lo=0)
        w = v.num(op.get("width"), q + ".width", positive=True)
        h = v.num(op.get("height"), q + ".height", positive=True)
        sill = v.num(op.get("sill", 0.0 if kind == "door" else 0.9), q + ".sill", lo=0)
        if "glass" in op and op["glass"] not in mats:
            v.err(q + ".glass", f"material {op['glass']!r} is not defined in 'materials'")
        if None in (off, w, h, sill):
            continue
        if pts is not None:
            if seg >= len(pts) - 1:
                v.err(q + ".segment", f"wall has only {len(pts) - 1} segment(s)")
                continue
            L = math.dist(pts[seg], pts[seg + 1])
            if off + w > L + 1e-9:
                v.err(q, f"opening ({off:g}+{w:g} m) is longer than segment {seg} ({L:.3f} m)")
        if H is not None and sill + h > H + 1e-9:
            v.err(q, f"sill+height ({sill + h:g} m) exceeds wall height {H:g} m")
        per_seg.setdefault(seg, []).append((off, off + w, q))
    for seg, lst in per_seg.items():
        lst.sort()
        for a, b in zip(lst, lst[1:]):
            if b[0] < a[1] - 1e-9:
                v.err(b[2], f"overlaps another opening on segment {seg}")


def _is_axis_rect(pts) -> bool:
    if len(pts) != 4:
        return False
    xs, ys = sorted({round(q[0], 9) for q in pts}), sorted({round(q[1], 9) for q in pts})
    return len(xs) == 2 and len(ys) == 2


def _chk_roof(v, o, p, mats, depth, count):
    kind = o.get("kind")
    if kind not in ("flat", "gable"):
        v.err(p + ".kind", "must be 'flat' or 'gable'")
        return
    pts = v.poly(o.get("footprint"), p + ".footprint")
    v.num(o.get("z0", 0), p + ".z0")
    if kind == "flat":
        for k in ("ridge_height", "ridge_dir", "overhang"):
            if k in o:
                v.err(p + "." + k, "only valid for kind 'gable'")
        if "thickness" not in o:
            v.err(p, "flat roof needs 'thickness'")
        else:
            v.num(o["thickness"], p + ".thickness", hi=20, positive=True)
        if "parapet" in o:
            pp = o["parapet"]
            if not isinstance(pp, dict):
                v.err(p + ".parapet", "must be an object {height, thickness, material?}")
            else:
                v.keys(pp, _PARAPET_KEYS, {"height", "thickness"}, p + ".parapet")
                v.num(pp.get("height"), p + ".parapet.height", hi=20, positive=True)
                v.num(pp.get("thickness"), p + ".parapet.thickness", hi=5, positive=True)
                if "material" in pp and pp["material"] not in mats:
                    v.err(p + ".parapet.material", f"material {pp['material']!r} is not defined")
                if pts and _is_num(pp.get("thickness")):
                    inner = _offset_inward(pts, pp["thickness"] / 2.0)
                    if inner is None:
                        v.err(p + ".parapet.thickness", "too thick for this footprint")
    else:
        for k in ("thickness", "parapet"):
            if k in o:
                v.err(p + "." + k, "only valid for kind 'flat'")
        if pts and not _is_axis_rect(pts):
            v.err(p + ".footprint", "gable roof needs an axis-aligned rectangle (4 points)")
        if "ridge_height" not in o:
            v.err(p, "gable roof needs 'ridge_height'")
        else:
            v.num(o["ridge_height"], p + ".ridge_height", hi=100, positive=True)
        if o.get("ridge_dir") not in ("x", "y"):
            v.err(p + ".ridge_dir", "must be 'x' or 'y' (ridge runs parallel to that axis)")
        if "overhang" in o:
            v.num(o["overhang"], p + ".overhang", hi=10, lo=0)


def _chk_pool(v, o, p, mats, depth, count):
    v.pt(o.get("origin"), p + ".origin", 2)
    s = o.get("size")
    if not isinstance(s, list) or len(s) != 2:
        v.err(p + ".size", "must be [length_x, width_y] (internal clear size)")
    else:
        for i, c in enumerate(s):
            v.num(c, f"{p}.size[{i}]", positive=True)
    v.num(o.get("depth"), p + ".depth", hi=10, positive=True)
    v.num(o.get("z0", 0), p + ".z0")
    v.num(o.get("wall_thickness", 0.25), p + ".wall_thickness", hi=2, positive=True)
    d = o.get("depth")
    fb = v.num(o.get("freeboard", 0.15), p + ".freeboard", lo=0, hi=2)
    if fb is not None and _is_num(d) and fb >= d:
        v.err(p + ".freeboard", "must be smaller than the depth")


def _chk_text(v, o, p, mats, depth, count):
    v.label(o.get("text"), p + ".text", 200)
    v.pt(o.get("point"), p + ".point", 3)


def _chk_group(v, o, p, mats, depth, count):
    kids = o.get("objects")
    if not isinstance(kids, list) or not kids:
        v.err(p + ".objects", "must be a non-empty list")
    else:
        _check_objects(v, kids, p + ".objects", mats, depth + 1, count)


_CHECK = {"extrude": _chk_extrude, "box": _chk_box, "slab": _chk_slab, "wall": _chk_wall,
          "roof": _chk_roof, "pool": _chk_pool, "text": _chk_text, "group": _chk_group}


def _offset_inward(pts, d):
    """Mitre-offset a simple polygon inward by d (exact for rectilinear footprints). None if it collapses."""
    from shapely.geometry import Polygon
    g = Polygon(pts).buffer(-d, join_style=2, mitre_limit=5.0)
    if g.is_empty or g.geom_type != "Polygon" or g.area < 1e-6:
        return None
    ring = list(g.exterior.coords)[:-1]
    return [[float(x), float(y)] for x, y in ring]


# ----------------------------------------------------------------------------- lowering
def _ccw(pts):
    return pts if _area(pts) > 0 else pts[::-1]


def _r(x: float) -> float:
    return round(float(x), 6)


class _Lower:
    def __init__(self, spec: dict):
        self.spec = spec

    def prism(self, name, fp, z0, h, layer, mat):
        return {"kind": "prism", "name": name, "layer": layer, "material": mat,
                "footprint": [[_r(a), _r(b)] for a, b in _ccw([list(q) for q in fp])],
                "z0": _r(z0), "height": _r(h)}

    def rect(self, x0, y0, x1, y1):
        return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]

    def obj(self, o: dict, inh_layer, inh_mat) -> dict:
        layer = o.get("layer", inh_layer)
        mat = o.get("material", inh_mat)
        name = o.get("name") or o["type"]
        return getattr(self, "_l_" + o["type"])(o, name, layer, mat)

    def _l_extrude(self, o, name, layer, mat):
        return self.prism(name, o["footprint"], o.get("z0", 0), o["height"], layer, mat)

    def _l_slab(self, o, name, layer, mat):
        return self.prism(name, o["footprint"], o.get("z0", 0), o["thickness"], layer, mat)

    def _l_box(self, o, name, layer, mat):
        (x, y, z), (dx, dy, dz) = o["origin"], o["size"]
        return self.prism(name, self.rect(x, y, x + dx, y + dy), z, dz, layer, mat)

    def _l_text(self, o, name, layer, mat):
        return {"kind": "text", "name": name, "layer": layer, "text": o["text"],
                "point": [_r(c) for c in o["point"]]}

    def _l_group(self, o, name, layer, mat):
        return {"kind": "group", "name": name, "layer": layer, "material": mat,
                "children": [self.obj(c, layer, mat) for c in o["objects"]]}

    def _l_wall(self, o, name, layer, mat):
        kids = self.wall_pieces(name, o["path"], o["thickness"], o["height"], o.get("z0", 0),
                                o.get("openings", []), layer, mat)
        return {"kind": "group", "name": name, "layer": layer, "material": mat, "children": kids}

    def wall_pieces(self, name, path, t, H, z0, openings, layer, mat) -> list:
        n = len(path) - 1
        closed = _same(path[0], path[-1])
        kids: list = []
        cnt = 0
        for i in range(n):
            p0, p1 = path[i], path[i + 1]
            L = math.dist(p0, p1)
            ux, uy = (p1[0] - p0[0]) / L, (p1[1] - p0[1]) / L
            nx, ny = -uy, ux
            ext0 = t / 2 if (i > 0 or closed) else 0.0
            ext1 = t / 2 if (i < n - 1 or closed) else 0.0

            def piece(a, b, za, zb, label, material=mat, half=t / 2):
                nonlocal cnt
                cnt += 1
                fp = [[p0[0] + ux * a - nx * half, p0[1] + uy * a - ny * half],
                      [p0[0] + ux * b - nx * half, p0[1] + uy * b - ny * half],
                      [p0[0] + ux * b + nx * half, p0[1] + uy * b + ny * half],
                      [p0[0] + ux * a + nx * half, p0[1] + uy * a + ny * half]]
                kids.append(self.prism(f"{name}_{label}{cnt}", fp, za, zb - za, layer, material))

            seg_ops = sorted((op for op in openings if op.get("segment", 0) == i), key=lambda q: q["offset"])
            cursor = -ext0
            for op in seg_ops:
                o0, o1 = op["offset"], op["offset"] + op["width"]
                sill = op.get("sill", 0.0 if op["kind"] == "door" else 0.9)
                if o0 > cursor + EPS:
                    piece(cursor, o0, z0, z0 + H, "wall")
                if sill > EPS:
                    piece(o0, o1, z0, z0 + sill, "sill")
                if sill + op["height"] < H - EPS:
                    piece(o0, o1, z0 + sill + op["height"], z0 + H, "head")
                if op.get("glass"):
                    piece(o0, o1, z0 + sill, z0 + sill + op["height"], op["kind"] + "_glass",
                          material=op["glass"], half=0.01)
                cursor = o1
            if cursor < L + ext1 - EPS:
                piece(cursor, L + ext1, z0, z0 + H, "wall")
        return kids

    def _l_pool(self, o, name, layer, mat):
        x, y = o["origin"]
        lx, ly = o["size"]
        d, t = o["depth"], o.get("wall_thickness", 0.25)
        z0, fb = o.get("z0", 0), o.get("freeboard", 0.15)
        zb = z0 - d
        kids = [
            self.prism(name + "_floor", self.rect(x - t, y - t, x + lx + t, y + ly + t), zb - t, t, layer, mat),
            self.prism(name + "_wall_s", self.rect(x - t, y - t, x + lx + t, y), zb, d, layer, mat),
            self.prism(name + "_wall_n", self.rect(x - t, y + ly, x + lx + t, y + ly + t), zb, d, layer, mat),
            self.prism(name + "_wall_w", self.rect(x - t, y, x, y + ly), zb, d, layer, mat),
            self.prism(name + "_wall_e", self.rect(x + lx, y, x + lx + t, y + ly), zb, d, layer, mat),
            self.prism(name + "_water", self.rect(x, y, x + lx, y + ly), z0 - fb - 0.02, 0.02, layer,
                       o.get("water_material", mat)),
        ]
        return {"kind": "group", "name": name, "layer": layer, "material": mat, "children": kids}

    def _l_roof(self, o, name, layer, mat):
        z0 = o.get("z0", 0)
        if o["kind"] == "flat":
            kids = [self.prism(name + "_slab", o["footprint"], z0, o["thickness"], layer, mat)]
            pp = o.get("parapet")
            if pp:
                ring = _offset_inward(o["footprint"], pp["thickness"] / 2.0)
                ring.append(ring[0])
                kids.append({"kind": "group", "name": name + "_parapet", "layer": layer,
                             "material": pp.get("material", mat),
                             "children": self.wall_pieces(name + "_parapet", ring, pp["thickness"], pp["height"],
                                                          z0 + o["thickness"], [], layer, pp.get("material", mat))})
            return {"kind": "group", "name": name, "layer": layer, "material": mat, "children": kids}
        # gable: solid triangular prism as a mesh
        xs = [q[0] for q in o["footprint"]]
        ys = [q[1] for q in o["footprint"]]
        oh = o.get("overhang", 0.0)
        x0, x1, y0, y1 = min(xs) - oh, max(xs) + oh, min(ys) - oh, max(ys) + oh
        zr = z0 + o["ridge_height"]
        if o["ridge_dir"] == "x":
            V = [[x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0],
                 [x0, (y0 + y1) / 2, zr], [x1, (y0 + y1) / 2, zr]]
            F = [[0, 3, 2, 1], [0, 1, 5, 4], [2, 3, 4, 5], [3, 0, 4], [1, 2, 5]]
        else:
            V = [[x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0],
                 [(x0 + x1) / 2, y0, zr], [(x0 + x1) / 2, y1, zr]]
            F = _gable_y_faces()
        return {"kind": "mesh", "name": name, "layer": layer, "material": mat,
                "vertices": [[_r(a) for a in v_] for v_ in V], "faces": F}


def _gable_y_faces():
    # vertices: 0..3 base (x0y0, x1y0, x1y1, x0y1), 4 ridge at y0 side, 5 ridge at y1 side (x middle)
    # bottom (down): 0,3,2,1 ; west slope (-x): 0,4,5,3 ; east slope (+x): 1,2,5,4 ;
    # south gable end (-y): 0,1,4 ; north gable end (+y): 2,3,5
    return [[0, 3, 2, 1], [0, 4, 5, 3], [1, 2, 5, 4], [0, 1, 4], [2, 3, 5]]


def _bbox(nodes: list):
    mn, mx = [math.inf] * 3, [-math.inf] * 3

    def add(p):
        for k in range(3):
            mn[k], mx[k] = min(mn[k], p[k]), max(mx[k], p[k])

    def walk(ns):
        for n in ns:
            if n["kind"] == "group":
                walk(n["children"])
            elif n["kind"] == "prism":
                for x, y in n["footprint"]:
                    add([x, y, n["z0"]])
                    add([x, y, n["z0"] + n["height"]])
            elif n["kind"] == "mesh":
                for q in n["vertices"]:
                    add(q)
            elif n["kind"] == "text":
                add(n["point"])
    walk(nodes)
    return mn, mx


def lower(spec: dict) -> dict:
    """Validate then lower. Returns the lowered document (JSON-serialisable)."""
    validate(spec)
    low = _Lower(spec)
    nodes = [low.obj(o, None, None) for o in spec["objects"]]
    mn, mx = _bbox(nodes)
    nodes.append({"kind": "text", "name": "DRAFT_label", "layer": "CA_DRAFT", "text": MODEL_STAMP,
                  "point": [_r(mn[0]), _r(mn[1] - 2.0), 0.0]})
    scenes = [dict(s) for s in spec.get("scenes", [])]
    if not scenes:
        c = [(mn[k] + mx[k]) / 2 for k in range(3)]
        diag = max(math.dist(mn, mx), 5.0)
        scenes = [{"name": "ISO", "eye": [c[0] + 0.9 * diag, c[1] - 1.2 * diag, c[2] + 0.7 * diag],
                   "target": c}]
    for s in scenes:
        s["eye"] = [_r(c) for c in s["eye"]]
        s["target"] = [_r(c) for c in s["target"]]
    ex = {"png": True, "dae": True, "width": 1920, "height": 1080}
    ex.update(spec.get("export", {}))
    desc = (spec.get("description", "").strip() + "\n" if spec.get("description") else "") + MODEL_STAMP
    mats = {k: {"rgb": list(v["rgb"]), "alpha": float(v.get("alpha", 1.0))} for k, v in spec.get("materials", {}).items()}
    return {"format": LOWERED_FORMAT, "version": 1, "name": spec["name"], "description": desc,
            "stamp": MODEL_STAMP, "units": "m", "materials": mats, "nodes": nodes,
            "scenes": scenes, "export": ex}


def node_counts(lowered: dict) -> dict:
    """Counts the Ruby builder must reproduce: every node except text becomes one SketchUp Group."""
    c = {"group": 0, "prism": 0, "mesh": 0, "text": 0}

    def walk(ns):
        for n in ns:
            c[n["kind"]] += 1
            if n["kind"] == "group":
                walk(n["children"])
    walk(lowered["nodes"])
    c["sketchup_groups"] = c["group"] + c["prism"] + c["mesh"]
    c["layers"] = len({n for n in _layers(lowered["nodes"]) if n})
    c["materials"] = len(lowered["materials"])
    c["scenes"] = len(lowered["scenes"])
    return c


def _layers(ns):
    for n in ns:
        yield n.get("layer")
        if n["kind"] == "group":
            yield from _layers(n["children"])


def polygons(node: dict) -> list:
    """Outward-facing 3D polygons of a prism/mesh node (for preview/export)."""
    if node["kind"] == "mesh":
        V = node["vertices"]
        return [[V[i] for i in f] for f in node["faces"]]
    fp, z0, z1 = node["footprint"], node["z0"], node["z0"] + node["height"]
    n = len(fp)
    out = [[[x, y, z0] for x, y in fp[::-1]], [[x, y, z1] for x, y in fp]]
    for i in range(n):
        (xa, ya), (xb, yb) = fp[i], fp[(i + 1) % n]
        out.append([[xa, ya, z0], [xb, yb, z0], [xb, yb, z1], [xa, ya, z1]])
    return out


def leaves(lowered: dict):
    """Yield (path, node) for every prism/mesh/text node."""
    def walk(ns, pre):
        for n in ns:
            if n["kind"] == "group":
                yield from walk(n["children"], pre + [n["name"]])
            else:
                yield "/".join(pre + [n["name"]]), n
    yield from walk(lowered["nodes"], [])
