"""paver_pattern.py: a generic concrete block paver generator for Blender concept scenes: charcoal block, about 210 x 105 x 60 mm, about 45 per m2 (exact size: confirm with your supplier).

One shared module for every Blender scene of a project, so the paver is the same everywhere. It builds:
  - the MATERIAL (paver_paver_black): a reference photo: a charcoal dark grey face mix, a little warm (R > G > B, never blue, never pure
    black), a rough open sandy top with small pores, light sand specks and a rare rust speck, a per stone tone (a few percent, some a little
    browner or lighter), sand dust settled in the chamfer and on the edges, slight tyre wear (darker and a little smoother) where cars drive;
    the light grey cast body below the 10 mm face mix shows on the sawn sides of cut stones only; a scene gain calibrates the albedo to the
    scene's exposure (the stone must READ the same dark charcoal grey in every scene, measured on the sunlit stone tops);
  - the LAYING: every stone its own piece of geometry with a rounded 4.5 mm chamfer (2 segments, smooth shaded, crisp top and sides), the
    pattern in the plane (herringbone 90 degrees or stretcher bond, any origin and angle), a soldier course along chosen edges (edge
    restraint in the paver itself), stones cut against the paved outline (sawn edges: no chamfer), per stone 1 mm height and about 0.3
    degree tilt and turn offsets, every stone on the surface it replaces (slopes and falls kept);
  - the JOINT SAND: 2.5 mm joints filled with a light grey beige sand to 4 mm under the top, a little dust and grime;
  - WEEDS: a few tiny tufts and rosettes only in shaded joints next to beds (subtle, never neglected);
  - KERB: a simple flush or raised concrete edge strip (for scenes that want a separate restraint).
The stone attributes the material reads: paver_rand, paver_rand2 (per stone tone), paver_wear (tyre wear 0..1), paver_cut (1 on cut stones),
paver_depth (metres below the stone top) and paver_uv (local stone coordinates in metres, centred).

Use (inside Blender):
    import sys; sys.path.insert(0, "<this folder>"); import paver_pattern as pb
    tris = pb.tris_from_objects([ob1, ob2])                        # or pb.tris_from_polygon(poly2d, z)
    res = pb.lay("front_paver_pattern", collection, tris, pattern="herringbone90", angle_deg=0.0, origin=(0, 0), gain=0.55,
                 wear_tracks=[((x0, y0), (x1, y1), 0.14)], weed_near=points, weed_count=12, shade_test=fn)
    for ob in (ob1, ob2): ob.hide_render = True                   # the old surface becomes the joint sand of res["sand"]
Concept visualisation only.
"""
import math

import bmesh
import bpy
import numpy as np
from mathutils import Vector
from mathutils.geometry import tessellate_polygon
from mathutils.kdtree import KDTree

# ------------------------------------------------------------------ the stone (rectangular 6 cm block, black)
JOINT = 0.006                      # a 6 mm light sand joint that reads at eye level (was 2.5 mm)
MODULE = 30.0 / (4 * 71)           # 105.6 mm laying module (stone + joint): 1 / (2 MODULE^2) = 44.8 per m2 (45 per m2 typical), and the
#                                    villas repeat every 30.00 m = 71 herringbone periods (142 stretcher lengths): no seam between plots
WIDTH = MODULE - JOINT             # 103.1 (105 nominal)
LENGTH = 2 * WIDTH + JOINT         # 208.8 (210 nominal): L + j = 2 (W + j), so the 90 degree herringbone closes
HEIGHT = 0.060                     # 6 cm (only the top MODEL_DEPTH is modelled, the rest lies in the bedding)
CHAMFER = 0.0045                   # the small rounded chamfer on the top edges (photo)
FACE_MIX = 0.010                   # the coloured face layer; below it the light grey cast body
MODEL_DEPTH = 0.024
SAND_DROP = 0.004                  # the joint sand 4 mm under the stone top
PER_M2 = 1.0 / ((LENGTH + JOINT) * (WIDTH + JOINT))      # about 44 (typical 45 per m2)

# the colour of the face mix (linear, gain 1): a reference photo, top median about sRGB 97 / 91 / 84 in a white studio
BASE = (0.100, 0.0885, 0.0730)
SPECK = (0.36, 0.345, 0.315)       # light sand and quartz specks
RUST = (0.24, 0.125, 0.06)         # a rare rust brown speck (iron oxide)
DUST = (0.40, 0.365, 0.30)         # the sand dust from the joints
BODY = (0.30, 0.29, 0.27)          # the light grey cast body below the face mix
SAND = (0.50, 0.465, 0.39)         # the joint sand (light beige grey)
GRIME = (0.16, 0.145, 0.12)        # dark grime in the joints


# ------------------------------------------------------------------ small node helpers
def _sock(nt, v, target):
    if isinstance(v, bpy.types.NodeSocket):
        nt.links.new(v, target)
    elif isinstance(v, (tuple, list)):
        target.default_value = tuple(v) + ((1.0,) if len(v) == 3 and len(target.default_value) == 4 else ())
    else:
        target.default_value = v


def _math(nt, op, a, b=None, c=None, clamp=False):
    n = nt.nodes.new("ShaderNodeMath")
    n.operation = op
    n.use_clamp = clamp
    for i, v in enumerate((a, b, c)):
        if v is not None:
            _sock(nt, v, n.inputs[i])
    return n.outputs[0]


def _vmath(nt, op, a, b=None, scale=None):
    n = nt.nodes.new("ShaderNodeVectorMath")
    n.operation = op
    _sock(nt, a, n.inputs[0])
    if b is not None:
        _sock(nt, b, n.inputs[1])
    if scale is not None:
        _sock(nt, scale, n.inputs["Scale"])
    return n.outputs["Vector"] if op not in ("LENGTH", "DOT_PRODUCT", "DISTANCE") else n.outputs["Value"]


def _mix(nt, fac, a, b, blend="MIX"):
    n = nt.nodes.new("ShaderNodeMix")
    n.data_type = "RGBA"
    n.blend_type = blend
    _sock(nt, fac, n.inputs["Factor"])
    _sock(nt, a, n.inputs[6])
    _sock(nt, b, n.inputs[7])
    return n.outputs[2]


def _mixf(nt, fac, a, b):
    n = nt.nodes.new("ShaderNodeMix")
    n.data_type = "FLOAT"
    _sock(nt, fac, n.inputs["Factor"])
    _sock(nt, a, n.inputs[2])
    _sock(nt, b, n.inputs[3])
    return n.outputs[0]


def _scale(nt, col, s):
    if isinstance(s, bpy.types.NodeSocket):
        return _mix(nt, 1.0, col, _comb(nt, s, s, s), "MULTIPLY")
    return _mix(nt, 1.0, col, (s, s, s), "MULTIPLY")


def _comb(nt, r, g, b):
    n = nt.nodes.new("ShaderNodeCombineColor")
    for i, v in enumerate((r, g, b)):
        _sock(nt, v, n.inputs[i])
    return n.outputs[0]


def _maprange(nt, v, f0, f1, t0, t1, smooth=False, clamp=True):
    n = nt.nodes.new("ShaderNodeMapRange")
    n.interpolation_type = "SMOOTHSTEP" if smooth else "LINEAR"
    n.clamp = clamp
    _sock(nt, v, n.inputs["Value"])
    for k, x in (("From Min", f0), ("From Max", f1), ("To Min", t0), ("To Max", t1)):
        _sock(nt, x, n.inputs[k])
    return n.outputs["Result"]


def _attr(nt, name, out="Fac"):
    n = nt.nodes.new("ShaderNodeAttribute")
    n.attribute_type = "GEOMETRY"
    n.attribute_name = name
    return n.outputs[out]


def _noise(nt, vec, scale, detail=4.0, rough=0.55):
    n = nt.nodes.new("ShaderNodeTexNoise")
    _sock(nt, vec, n.inputs["Vector"])
    n.inputs["Scale"].default_value = scale
    n.inputs["Detail"].default_value = detail
    n.inputs["Roughness"].default_value = rough
    return n.outputs["Fac"]


def _voronoi(nt, vec, scale, rand=1.0, feature="F1"):
    n = nt.nodes.new("ShaderNodeTexVoronoi")
    n.feature = feature
    _sock(nt, vec, n.inputs["Vector"])
    n.inputs["Scale"].default_value = scale
    n.inputs["Randomness"].default_value = rand
    if feature == "DISTANCE_TO_EDGE":
        return n.outputs["Distance"], None
    sp = nt.nodes.new("ShaderNodeSeparateColor")
    nt.links.new(n.outputs["Color"], sp.inputs["Color"])
    return n.outputs["Distance"], sp.outputs


def _warp(nt, vec, scale, amp):
    """The position pushed about by a noise (irregular, angular grain and pore outlines instead of round cells)."""
    n = nt.nodes.new("ShaderNodeTexNoise")
    _sock(nt, vec, n.inputs["Vector"])
    n.inputs["Scale"].default_value = scale
    n.inputs["Detail"].default_value = 2.0
    off = _vmath(nt, "SUBTRACT", n.outputs["Color"], (0.5, 0.5, 0.5))
    return _vmath(nt, "ADD", vec, _vmath(nt, "SCALE", off, None, amp))


def _bump(nt, height, strength, dist, normal=None):
    b = nt.nodes.new("ShaderNodeBump")
    b.inputs["Strength"].default_value = strength
    b.inputs["Distance"].default_value = dist
    _sock(nt, height, b.inputs["Height"])
    if normal is not None:
        nt.links.new(normal, b.inputs["Normal"])
    return b.outputs["Normal"]


def _new_mat(name):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    b = nt.nodes.new("ShaderNodeBsdfPrincipled")
    nt.links.new(b.outputs["BSDF"], out.inputs["Surface"])
    return m, nt, b, out


# ------------------------------------------------------------------ materials
def materials(gain=1.0, suffix=""):
    """The stone, the joint sand and the weed materials (created once per gain; reused by every lay() call of the scene)."""
    names = {"stone": f"paver_paver_black{suffix}", "sand": f"paver_joint_sand{suffix}", "weed": f"paver_joint_weed{suffix}"}
    if all(n in bpy.data.materials for n in names.values()):
        return {k: bpy.data.materials[n] for k, n in names.items()}
    g = float(gain)
    hl, hw = LENGTH / 2, WIDTH / 2

    # ---- the stone
    m, nt, b, out = _new_mat(names["stone"])
    geo = nt.nodes.new("ShaderNodeNewGeometry")
    P = geo.outputs["Position"]
    r1, r2 = _attr(nt, "paver_rand"), _attr(nt, "paver_rand2")
    wear, cut, depth = _attr(nt, "paver_wear"), _attr(nt, "paver_cut"), _attr(nt, "paver_depth")
    uv = _attr(nt, "paver_uv", "Vector")
    sx = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(uv, sx.inputs[0])
    # the distance to the nearest edge of the (uncut) stone
    eu = _math(nt, "SUBTRACT", hl, _math(nt, "ABSOLUTE", sx.outputs["X"]))
    ev = _math(nt, "SUBTRACT", hw, _math(nt, "ABSOLUTE", sx.outputs["Y"]))
    edge = _math(nt, "MAXIMUM", _math(nt, "MINIMUM", eu, ev), 0.0)
    # per stone: up to 10 % in tone, about one in seven a little browner, one in fifteen a little lighter (weathered)
    k = _maprange(nt, r1, 0.0, 1.0, 0.90, 1.10)
    # the face mix: a soft cloudy mottle within and across the stones (the pressed concrete is never one flat grey)
    m1 = _maprange(nt, _noise(nt, P, 7.0, 3.0, 0.5), 0.30, 0.70, 0.92, 1.08, True)
    m2 = _maprange(nt, _noise(nt, P, 48.0, 4.0, 0.6), 0.30, 0.70, 0.95, 1.05, True)
    col = _scale(nt, BASE, _math(nt, "MULTIPLY", _math(nt, "MULTIPLY", k, m1), m2))
    brown = _maprange(nt, r2, 0.83, 0.86, 0.0, 1.0)
    col = _mix(nt, brown, col, _mix(nt, 1.0, col, (1.07, 1.0, 0.90), "MULTIPLY"))
    light = _maprange(nt, r2, 0.085, 0.06, 0.0, 1.0)
    col = _mix(nt, light, col, _scale(nt, col, 1.10))
    # the open sandy face: a dense mosaic of sand grains (about 1.9 mm, every grain its own grey), finer sand over it (like coarse
    # sandpaper), about one fine grain in twenty a light quartz or limestone speck, a rare one rust brown; the outlines pushed about
    # by a noise, so nothing reads as round beads or a crackle
    Pw = _warp(nt, P, 900.0, 0.0011)
    gc_ = _voronoi(nt, Pw, 520.0)[1]
    col = _scale(nt, col, _maprange(nt, gc_["Blue"], 0.0, 1.0, 0.45, 1.60))
    Pf = _warp(nt, _vmath(nt, "ADD", P, (1.1, 7.3, 0.0)), 2200.0, 0.0005)
    fc = _voronoi(nt, Pf, 1500.0)[1]
    col = _scale(nt, col, _maprange(nt, fc["Red"], 0.0, 1.0, 0.55, 1.45))
    col = _scale(nt, col, _maprange(nt, _noise(nt, P, 3500.0, 2.0, 0.5), 0.3, 0.7, 0.75, 1.25))
    sp_m = _maprange(nt, fc["Green"], 0.925, 0.935, 0.0, 1.0)
    sp_c = _mix(nt, _maprange(nt, fc["Red"], 0.90, 0.92, 0.0, 1.0), SPECK, RUST)
    sp_c = _scale(nt, sp_c, _maprange(nt, fc["Blue"], 0.0, 1.0, 0.45, 0.85))
    col = _mix(nt, sp_m, col, sp_c)
    # the open texture: small dark irregular pores of about 0.3 to 1.2 mm, densely spread (the photo)
    pd, pc = _voronoi(nt, _warp(nt, _vmath(nt, "ADD", P, (3.7, 1.3, 0.0)), 1500.0, 0.0009), 600.0)
    pore = _math(nt, "MULTIPLY", _maprange(nt, pc["Red"], 0.30, 0.34, 0.0, 1.0), _maprange(nt, pd, 0.34, 0.18, 0.0, 1.0))
    col = _mix(nt, _math(nt, "MULTIPLY", pore, 0.85), col, (0.0, 0.0, 0.0))
    # sand dust: a little in the chamfer and on the first millimetres of the top, a faint film on the face (more on some stones)
    e_d = _maprange(nt, edge, 0.0, CHAMFER + 0.0015, 1.0, 0.0, True)
    dn = _maprange(nt, _noise(nt, P, 2.2, 3.0, 0.5), 0.40, 0.75, 0.0, 0.14, True)
    dust = _math(nt, "ADD", _math(nt, "MULTIPLY", e_d, 0.34), _math(nt, "MULTIPLY", dn, _maprange(nt, r2, 0.0, 1.0, 0.5, 1.5)), clamp=True)
    dust = _math(nt, "MULTIPLY", dust, _maprange(nt, _noise(nt, P, 160.0, 2.0, 0.5), 0.35, 0.65, 0.3, 1.0))
    col = _mix(nt, dust, col, DUST)
    # tyre wear: a little darker (rubber) and smoother
    col = _mix(nt, _math(nt, "MULTIPLY", wear, 0.16), col, (0.0, 0.0, 0.0))
    # the cast body below the face mix (seen on the sawn sides of cut stones only)
    body = _maprange(nt, depth, FACE_MIX - 0.0005, FACE_MIX + 0.0005, 0.0, 1.0)
    bcol = _scale(nt, BODY, _maprange(nt, _noise(nt, P, 300.0, 2.0, 0.5), 0.3, 0.7, 0.85, 1.1))
    col = _mix(nt, body, col, bcol)
    col = _scale(nt, col, g)
    nt.links.new(col, b.inputs["Base Color"])
    rough = _math(nt, "ADD", 0.91, _math(nt, "MULTIPLY", pore, 0.06))
    rough = _math(nt, "SUBTRACT", rough, _math(nt, "MULTIPLY", sp_m, 0.20))
    rough = _math(nt, "SUBTRACT", rough, _math(nt, "MULTIPLY", wear, 0.12), clamp=True)
    nt.links.new(rough, b.inputs["Roughness"])
    b.inputs["Specular IOR Level"].default_value = 0.40
    # the relief: every grain a small facet of its own height, the fine sand over it, the pores sunk, a slight undulation of the
    # pressed face; cut stones round their uncut edges in the shading
    h = _maprange(nt, gc_["Green"], 0.0, 1.0, 0.35, 1.0)
    h = _math(nt, "ADD", h, _math(nt, "MULTIPLY", fc["Blue"], 0.25))
    h = _math(nt, "ADD", h, _math(nt, "MULTIPLY", _noise(nt, P, 2600.0, 2.0, 0.5), 0.20))
    h = _math(nt, "SUBTRACT", h, _math(nt, "MULTIPLY", pore, 1.5))
    nb = _bump(nt, h, 1.0, 0.0020)
    nb = _bump(nt, _noise(nt, P, 38.0, 3.0, 0.5), 0.35, 0.0008, nb)
    hc = _math(nt, "MULTIPLY", _maprange(nt, edge, 0.0, CHAMFER, 0.0, 1.0, True), cut)
    hc = _math(nt, "ADD", hc, _math(nt, "SUBTRACT", 1.0, cut))
    nb = _bump(nt, hc, 1.0, 0.003, nb)
    nt.links.new(nb, b.inputs["Normal"])
    m["paver"] = "Rectangular 6 cm block, black"
    m["gain"] = g

    # ---- the joint sand
    ms, nt, b, out = _new_mat(names["sand"])
    geo = nt.nodes.new("ShaderNodeNewGeometry")
    P = geo.outputs["Position"]
    gr = _maprange(nt, _noise(nt, P, 3.0, 3.0, 0.55), 0.35, 0.70, 0.0, 1.0, True)
    col = _mix(nt, _math(nt, "MULTIPLY", gr, 0.55), SAND, GRIME)
    sd, sc_ = _voronoi(nt, P, 1400.0)
    col = _scale(nt, col, _maprange(nt, sc_["Red"], 0.0, 1.0, 0.75, 1.20))
    col = _scale(nt, col, g)
    nt.links.new(col, b.inputs["Base Color"])
    b.inputs["Roughness"].default_value = 0.95
    b.inputs["Specular IOR Level"].default_value = 0.3
    nt.links.new(_bump(nt, _maprange(nt, sd, 0.0, 0.5, 1.0, 0.0), 0.6, 0.0008), b.inputs["Normal"])

    # ---- the weeds (a few tiny tufts and rosettes in shaded joints)
    mw, nt, b, out = _new_mat(names["weed"])
    wr = _attr(nt, "weed_rand")
    c0 = _mix(nt, wr, (0.022, 0.060, 0.010), (0.060, 0.095, 0.018))
    c0 = _mix(nt, _maprange(nt, wr, 0.88, 0.97, 0.0, 1.0), c0, (0.11, 0.10, 0.045))     # a few dry tips
    nt.links.new(c0, b.inputs["Base Color"])
    b.inputs["Roughness"].default_value = 0.80
    b.inputs["Specular IOR Level"].default_value = 0.35
    tr = nt.nodes.new("ShaderNodeBsdfTranslucent")
    nt.links.new(c0, tr.inputs["Color"])
    mx = nt.nodes.new("ShaderNodeMixShader")
    mx.inputs["Fac"].default_value = 0.3
    nt.links.new(b.outputs["BSDF"], mx.inputs[1])
    nt.links.new(tr.outputs["BSDF"], mx.inputs[2])
    nt.links.new(mx.outputs["Shader"], out.inputs["Surface"])
    return {"stone": m, "sand": ms, "weed": mw}


# ------------------------------------------------------------------ the paved outline as triangles
def tris_from_objects(objs, min_nz=0.5):
    """The upward faces of the given mesh objects (world coordinates) as an (n, 3, 3) array of triangles."""
    out = []
    for ob in objs:
        me = ob.data
        me.calc_loop_triangles()
        nv = len(me.vertices)
        co = np.empty(nv * 3, np.float64)
        me.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3)
        mw = np.array(ob.matrix_world, np.float64)
        co = np.einsum("ij,kj->ik", co, mw[:3, :3]) + mw[:3, 3]
        nt = len(me.loop_triangles)
        tv = np.empty(nt * 3, np.int64)
        me.loop_triangles.foreach_get("vertices", tv)
        t = co[tv.reshape(-1, 3)]
        n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        ln = np.linalg.norm(n, axis=1)
        ok = ln > 1e-12
        nz = np.zeros(len(t))
        nz[ok] = n[ok, 2] / ln[ok]
        out.append(t[nz > min_nz])
    return np.concatenate(out) if out else np.zeros((0, 3, 3))


def tris_from_polygon(poly, z=0.0, holes=()):
    """A 2D polygon (list of (x, y), with optional holes) at height z (a number or a function z(x, y)) as triangles."""
    loops = [[Vector((x, y, 0.0)) for x, y in poly]] + [[Vector((x, y, 0.0)) for x, y in h] for h in holes]
    pts = [p for lp in loops for p in lp]
    zf = z if callable(z) else (lambda x, y, _z=float(z): _z)
    out = []
    for a, b_, c in tessellate_polygon(loops):
        tri = [(pts[i].x, pts[i].y, zf(pts[i].x, pts[i].y)) for i in (a, b_, c)]
        out.append(tri)
    t = np.array(out, np.float64).reshape(-1, 3, 3)
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    flip = n[:, 2] < 0
    t[flip] = t[flip][:, ::-1]
    return t


# ------------------------------------------------------------------ 2D polygon tools (convex clipping)
def _area(p):
    if len(p) < 3:
        return 0.0
    a = 0.0
    for i in range(len(p)):
        x0, y0 = p[i]
        x1, y1 = p[(i + 1) % len(p)]
        a += x0 * y1 - x1 * y0
    return 0.5 * a


def _halfplane(poly, a, b, keep_left=True):
    """Keep the part of a convex polygon on the left (or right) of the directed line a -> b."""
    if not poly:
        return []
    ax, ay = a
    dx, dy = b[0] - ax, b[1] - ay
    sgn = 1.0 if keep_left else -1.0
    out = []
    n = len(poly)
    for i in range(n):
        p, q = poly[i], poly[(i + 1) % n]
        sp = sgn * (dx * (p[1] - ay) - dy * (p[0] - ax))
        sq = sgn * (dx * (q[1] - ay) - dy * (q[0] - ax))
        if sp >= 0:
            out.append(p)
        if (sp >= 0) != (sq >= 0):
            t = sp / (sp - sq)
            out.append((p[0] + t * (q[0] - p[0]), p[1] + t * (q[1] - p[1])))
    return out


def _clip(poly, clip):
    """Intersection of a convex polygon with a convex CCW polygon."""
    for i in range(len(clip)):
        poly = _halfplane(poly, clip[i], clip[(i + 1) % len(clip)], True)
        if len(poly) < 3:
            return []
    return poly


def _subtract(poly, q):
    """poly minus the convex CCW polygon q, as convex pieces."""
    pieces, rest = [], poly
    for i in range(len(q)):
        a, b = q[i], q[(i + 1) % len(q)]
        o = _halfplane(rest, a, b, False)
        if len(o) >= 3 and _area(o) > 1e-9:
            pieces.append(o)
        rest = _halfplane(rest, a, b, True)
        if len(rest) < 3:
            break
    return pieces


def _ccw(p):
    return p if _area(p) >= 0 else p[::-1]


def _rect(cx, cy, ang, hl, hw):
    c, s = math.cos(ang), math.sin(ang)
    return [(cx + c * u - s * v, cy + s * u + c * v) for u, v in ((-hl, -hw), (hl, -hw), (hl, hw), (-hl, hw))]


class _Region:
    """The paved outline as triangles with a 2D grid hash (clipping and point tests)."""

    def __init__(self, tris, cell=0.5):
        self.t = np.asarray(tris, np.float64)
        self.cell = cell
        self.t2 = [_ccw([(float(v[0]), float(v[1])) for v in tri]) for tri in self.t]
        n = np.cross(self.t[:, 1] - self.t[:, 0], self.t[:, 2] - self.t[:, 0])
        self.n = n
        self.grid = {}
        mn, mx = self.t[:, :, :2].min(1), self.t[:, :, :2].max(1)
        for i in range(len(self.t)):
            for gx in range(int(math.floor(mn[i, 0] / cell)), int(math.floor(mx[i, 0] / cell)) + 1):
                for gy in range(int(math.floor(mn[i, 1] / cell)), int(math.floor(mx[i, 1] / cell)) + 1):
                    self.grid.setdefault((gx, gy), []).append(i)
        self.bounds = (float(mn[:, 0].min()), float(mn[:, 1].min()), float(mx[:, 0].max()), float(mx[:, 1].max())) if len(self.t) else (0, 0, 0, 0)
        self.area = float(sum(abs(_area(p)) for p in self.t2))

    def cand(self, pts):
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        c = self.cell
        s = set()
        for gx in range(int(math.floor(min(xs) / c)), int(math.floor(max(xs) / c)) + 1):
            for gy in range(int(math.floor(min(ys) / c)), int(math.floor(max(ys) / c)) + 1):
                s.update(self.grid.get((gx, gy), ()))
        return s

    def z(self, i, x, y):
        a, n = self.t[i, 0], self.n[i]
        return a[2] - (n[0] * (x - a[0]) + n[1] * (y - a[1])) / n[2]

    def plane(self, i):
        """z = z0 + gx (x - x0) + gy (y - y0) at the first vertex."""
        a, n = self.t[i, 0], self.n[i]
        return a[0], a[1], a[2], -n[0] / n[2], -n[1] / n[2]

    def inside(self, x, y):
        for i in self.cand([(x, y)]):
            p = self.t2[i]
            if all((p[(j + 1) % 3][0] - p[j][0]) * (y - p[j][1]) - (p[(j + 1) % 3][1] - p[j][1]) * (x - p[j][0]) >= -1e-12 for j in range(3)):
                return i
        return None

    def clip(self, rect):
        """Pieces of a convex CCW rectangle inside the region: list of (triangle index, convex polygon)."""
        out = []
        for i in self.cand(rect):
            p = _clip(self.t2[i], rect)
            if len(p) >= 3 and _area(p) > 1e-10:
                out.append((i, p))
        return out


# ------------------------------------------------------------------ patterns (cells in the pattern frame, metres)
def _cells(pattern, x0, y0, x1, y1):
    """Stone centres (u, v) and turns (0 or pi/2) of a pattern covering the box [x0, x1] x [y0, y1] of the pattern frame."""
    a = WIDTH + JOINT
    out = []
    if pattern == "herringbone90":
        # 90 degree herringbone of 2a x a cells: horizontal stone at (k - 2m, k + 2m) size (2, 1), vertical at (k - 2m, k - 3 + 2m)
        # size (1, 2), in units of a (square and parallel to the pattern axis)
        X0, Y0, X1, Y1 = x0 / a, y0 / a, x1 / a, y1 / a
        k0, k1 = int(math.floor((X0 + Y0) / 2)) - 4, int(math.ceil((X1 + Y1) / 2)) + 4
        m0, m1 = int(math.floor((Y0 - X1) / 4)) - 2, int(math.ceil((Y1 - X0) / 4)) + 2
        K, M = np.meshgrid(np.arange(k0, k1 + 1), np.arange(m0, m1 + 1))
        K, M = K.ravel(), M.ravel()
        hx, hy = K - 2 * M + 1.0, K + 2 * M + 0.5
        vx, vy = K - 2 * M + 0.5, K - 3 + 2 * M + 1.0
        for cx, cy, t in ((hx, hy, 0.0), (vx, vy, math.pi / 2)):
            ok = (cx > X0 - 1.5) & (cx < X1 + 1.5) & (cy > Y0 - 1.5) & (cy < Y1 + 1.5)
            out += [(float(u) * a, float(v) * a, t) for u, v in zip(cx[ok], cy[ok])]
    elif pattern == "stretcher":
        pl = LENGTH + JOINT
        r0, r1 = int(math.floor(y0 / a)) - 1, int(math.ceil(y1 / a)) + 1
        for r in range(r0, r1 + 1):
            off = 0.5 * pl * (r % 2)
            c0, c1 = int(math.floor((x0 - off) / pl)) - 1, int(math.ceil((x1 - off) / pl)) + 1
            out += [((c + 0.5) * pl + off, (r + 0.5) * a, 0.0) for c in range(c0, c1 + 1)]
    else:
        raise ValueError(f"pattern {pattern!r}: herringbone90 or stretcher")
    return out


# ------------------------------------------------------------------ the builder
def _hash01(keys, salt):
    """A uniform 0..1 per row of integer keys (splitmix64), reproducible on every machine."""
    M = np.uint64(0xFFFFFFFFFFFFFFFF)
    h = np.full(len(keys[0]), np.uint64((0x9E3779B97F4A7C15 + salt * 0x632BE59BD9B4E019) & 0xFFFFFFFFFFFFFFFF), np.uint64)
    with np.errstate(over="ignore"):
        for k in keys:
            h = (h ^ (np.asarray(k, np.int64).astype(np.uint64) + np.uint64(0x9E3779B97F4A7C15))) & M
            h = ((h ^ (h >> np.uint64(30))) * np.uint64(0xBF58476D1CE4E5B9)) & M
            h = ((h ^ (h >> np.uint64(27))) * np.uint64(0x94D049BB133111EB)) & M
            h = h ^ (h >> np.uint64(31))
    return (h >> np.uint64(11)).astype(np.float64) / float(1 << 53)


def lay(name, coll, tris, pattern="herringbone90", angle_deg=0.0, origin=(0.0, 0.0), seed=19, gain=1.0, suffix="",
        borders=(), wear_tracks=(), weed_near=(), weed_dist=0.22, weed_count=0, shade_test=None, min_piece=0.00015,
        sand=True, repeat_x=None, log=print):
    """Lay block stones over the triangles `tris` (the paved outline and its levels).
    pattern: 'herringbone90' or 'stretcher', the pattern axis at angle_deg (world, ccw from +x) through origin.
    borders: straight edges ((x0, y0), (x1, y1)) that get a soldier course (the paver as its own edge restraint).
    wear_tracks: ((x0, y0), (x1, y1), half width) wheel lines: tyre wear on the stones along them.
    weed_near: points (x, y[, z]) of bed edges; weed_count tiny weeds in joints within weed_dist of them where shade_test(x, y, z).
    Returns {"stones": object, "sand": object or None, "weeds": object or None, "full": n, "cut": n, "area": m2}."""
    rng = np.random.default_rng(seed)
    mats = materials(gain, suffix)
    R = _Region(tris)
    hl, hw = LENGTH / 2, WIDTH / 2
    rect_area = LENGTH * WIDTH
    th = math.radians(angle_deg)
    ct, st = math.cos(th), math.sin(th)
    ox, oy = origin

    # ---- the soldier courses along the chosen edges (first), then the field pattern clipped against them
    stones = []                  # (cx, cy, ang, pieces [(tri, poly)], full)
    strips = []
    for seg in borders:
        (ax, ay), (bx, by) = seg
        L = math.hypot(bx - ax, by - ay)
        if L < 0.05:
            continue
        dx, dy = (bx - ax) / L, (by - ay) / L
        nx, ny = -dy, dx                                               # left normal
        mx, my = (ax + bx) / 2, (ay + by) / 2
        if R.inside(mx + nx * 0.05, my + ny * 0.05) is None:
            nx, ny = -nx, -ny
        D = LENGTH + JOINT
        quad = _ccw([(ax, ay), (bx, by), (bx + nx * D, by + ny * D), (ax + nx * D, ay + ny * D)])
        p = WIDTH + JOINT
        n = int(math.ceil(L / p))
        s0 = (L - n * p) / 2
        ang = math.atan2(ny, nx)
        for i in range(n):
            s = s0 + (i + 0.5) * p
            cx, cy = ax + dx * s + nx * D / 2, ay + dy * s + ny * D / 2
            rect = _rect(cx, cy, ang, hl, hw)
            pieces = []
            for ti, pc in R.clip(rect):
                pc = _clip(pc, quad)
                if len(pc) < 3:
                    continue
                parts = [pc]
                for q in strips:
                    parts = [r for pp in parts for r in _subtract(pp, q)]
                pieces += [(ti, pp) for pp in parts if len(pp) >= 3 and _area(pp) > 1e-10]
            stones.append((cx, cy, ang, pieces))
        strips.append(quad)
    x0, y0, x1, y1 = R.bounds
    corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    loc = [((x - ox) * ct + (y - oy) * st, -(x - ox) * st + (y - oy) * ct) for x, y in corners]
    lu, lv = [p[0] for p in loc], [p[1] for p in loc]
    for u, v, t in _cells(pattern, min(lu) - 0.3, min(lv) - 0.3, max(lu) + 0.3, max(lv) + 0.3):
        cx, cy = ox + u * ct - v * st, oy + u * st + v * ct
        ang = th + t
        rect = _rect(cx, cy, ang, hl, hw)
        pieces = R.clip(rect)
        if not pieces:
            continue
        if strips:
            out = []
            for ti, pc in pieces:
                parts = [pc]
                for q in strips:
                    parts = [r for pp in parts for r in _subtract(pp, q)]
                out += [(ti, pp) for pp in parts if len(pp) >= 3 and _area(pp) > 1e-10]
            pieces = out
        stones.append((cx, cy, ang, pieces))

    # ---- classify: full stones (the whole rectangle inside) and cut stones
    FULL, CUT = [], []
    for cx, cy, ang, pieces in stones:
        a = sum(_area(p) for _, p in pieces)
        if a >= 0.998 * rect_area:
            ti = R.inside(cx, cy)
            if ti is None:
                ti = max(pieces, key=lambda tp: _area(tp[1]))[0]
            FULL.append((cx, cy, ang, ti))
        elif a >= min_piece:
            ti = R.inside(cx, cy)
            if ti is None:
                ti = max(pieces, key=lambda tp: _area(tp[1]))[0]
            CUT.append((cx, cy, ang, ti, pieces))
    nF, nC = len(FULL), len(CUT)
    if nF + nC == 0:
        log("paver_pattern:", name, "no stones (empty outline)")
        return {"stones": None, "sand": None, "weeds": None, "full": 0, "cut": 0, "area": 0.0}

    # ---- per stone variation: hashed from the stone's place in the pattern (with repeat_x the same stone in every repeated plot,
    # so a stone cut by a plot line closes with its other half in the next plot)
    def per_stone(cx, cy, ang):
        cx, cy, ang = np.asarray(cx, np.float64), np.asarray(cy, np.float64), np.asarray(ang, np.float64)
        kx = np.mod(cx - ox, repeat_x) if repeat_x else cx
        keys = (np.round(kx * 1000.0), np.round(cy * 1000.0), np.round(np.mod(ang, math.pi) * 1000.0))
        h = [_hash01(keys, seed * 16 + s) for s in range(10)]
        return {"r1": h[0], "r2": h[1], "dz": (h[2] + h[3] - 1.0) * 0.0010, "tx": (h[4] + h[5] - 1.0) * 0.0040,
                "ty": (h[6] + h[7] - 1.0) * 0.0040, "turn": (h[8] + h[9] - 1.0) * 0.0052}
    VF = per_stone([s_[0] for s_ in FULL], [s_[1] for s_ in FULL], [s_[2] for s_ in FULL])
    VC = per_stone([s_[0] for s_ in CUT], [s_[1] for s_ in CUT], [s_[2] for s_ in CUT])

    def wear_at(xs, ys):
        w = np.zeros(len(xs))
        for (ax_, ay_), (bx_, by_), hw_ in wear_tracks:
            dx_, dy_ = bx_ - ax_, by_ - ay_
            L2 = dx_ * dx_ + dy_ * dy_ or 1e-9
            t = np.clip(((xs - ax_) * dx_ + (ys - ay_) * dy_) / L2, 0.0, 1.0)
            d = np.hypot(xs - (ax_ + t * dx_), ys - (ay_ + t * dy_))
            w = np.maximum(w, np.exp(-(d / hw_) ** 2))
        return w

    # ---- full stones, vectorised: 4 rings (top, chamfer mid, chamfer foot, side foot) of 4 corners
    r = CHAMFER
    ring_in = np.array([r, 0.2929 * r, 0.0, 0.0])
    ring_dz = np.array([0.0, -0.2929 * r, -r, -MODEL_DEPTH])
    sg = np.array([(-1, -1), (1, -1), (1, 1), (-1, 1)], np.float64)
    U = sg[None, :, 0] * (hl - ring_in[:, None])          # (4 rings, 4 corners)
    V = sg[None, :, 1] * (hw - ring_in[:, None])
    Zr = np.repeat(ring_dz[:, None], 4, 1)
    U, V, Zr = U.ravel(), V.ravel(), Zr.ravel()            # 16 local vertices
    F = np.array(FULL, dtype=np.float64).reshape(-1, 4)
    cxF, cyF, angF, tiF = F[:, 0], F[:, 1], F[:, 2] + VF["turn"], F[:, 3].astype(int)
    ca, sa = np.cos(angF)[:, None], np.sin(angF)[:, None]
    X = cxF[:, None] + ca * U[None] - sa * V[None]
    Y = cyF[:, None] + sa * U[None] + ca * V[None]
    pl = np.array([R.plane(i) for i in tiF]).reshape(-1, 5)
    zc = pl[:, 2] + pl[:, 3] * (cxF - pl[:, 0]) + pl[:, 4] * (cyF - pl[:, 1])
    Z = (zc + VF["dz"])[:, None] + (pl[:, 3] + VF["tx"])[:, None] * (X - cxF[:, None]) + (pl[:, 4] + VF["ty"])[:, None] * (Y - cyF[:, None]) \
        + Zr[None]
    vertsF = np.stack([X, Y, Z], -1).reshape(-1, 3)
    loc_f = []
    loc_f.append((0, 1, 2, 3))                             # top
    for i in range(3):
        for c in range(4):
            a0, a1 = i * 4 + c, i * 4 + (c + 1) % 4
            loc_f.append((a0, a0 + 4, a1 + 4, a1))
    loc_f = np.array(loc_f, np.int64)                      # 13 quads
    facesF = (np.arange(nF)[:, None, None] * 16 + loc_f[None]).reshape(-1, 4)
    uvF = np.tile(np.stack([U, V], -1), (nF, 1))
    depF = np.tile(-Zr, nF)
    ringF = np.tile(np.repeat(np.arange(4), 4), nF)
    cornF = np.tile(np.tile(np.arange(4), 4), nF)
    wF = wear_at(cxF, cyF)

    # ---- cut stones: each piece a flat prism (sawn edges), the top on the stone's plane
    vC, fC, uvC, depC, fid = [], [], [], [], []
    base = len(vertsF)
    for j, (cx, cy, ang, ti, pieces) in enumerate(CUT):
        x0_, y0_, z0_, gx, gy = R.plane(ti)
        zc_ = z0_ + gx * (cx - x0_) + gy * (cy - y0_) + VC["dz"][j]
        gx += VC["tx"][j]
        gy += VC["ty"][j]
        c, s = math.cos(ang), math.sin(ang)
        for _, poly in pieces:
            poly = _ccw(poly)
            n = len(poly)
            i0 = base + len(vC)
            for k_, (x, y) in enumerate(poly):
                z = zc_ + gx * (x - cx) + gy * (y - cy)
                u, v = c * (x - cx) + s * (y - cy), -s * (x - cx) + c * (y - cy)
                vC.append((x, y, z))
                uvC.append((u, v))
                depC.append(0.0)
            for k_, (x, y) in enumerate(poly):
                z = zc_ + gx * (x - cx) + gy * (y - cy) - MODEL_DEPTH
                u, v = c * (x - cx) + s * (y - cy), -s * (x - cx) + c * (y - cy)
                vC.append((x, y, z))
                uvC.append((u, v))
                depC.append(MODEL_DEPTH)
            fC.append(tuple(range(i0, i0 + n)))
            fid.append(j)
            for k_ in range(n):
                a0, a1 = i0 + k_, i0 + (k_ + 1) % n
                fC.append((a0, a0 + n, a1 + n, a1))
                fid.append(j)
    cxC = np.array([s_[0] for s_ in CUT]) if CUT else np.zeros(0)
    cyC = np.array([s_[1] for s_ in CUT]) if CUT else np.zeros(0)
    wC = wear_at(cxC, cyC)

    # ---- one mesh
    verts = np.concatenate([vertsF, np.array(vC, np.float64).reshape(-1, 3)])
    me = bpy.data.meshes.new(name)
    faces = [tuple(f) for f in facesF.tolist()] + fC
    me.from_pydata(verts.tolist(), [], faces)
    me.update()
    nfF = len(facesF)
    fid = np.array(fid, np.int64)

    def fattr(nm, valsF, valsC):
        a = me.attributes.new(nm, "FLOAT", "FACE")
        v = np.concatenate([np.repeat(valsF, 13), valsC[fid] if len(fid) else np.zeros(0)]).astype(np.float32)
        a.data.foreach_set("value", v)
    fattr("paver_rand", VF["r1"], VC["r1"])
    fattr("paver_rand2", VF["r2"], VC["r2"])
    fattr("paver_wear", wF, wC)
    fattr("paver_cut", np.zeros(nF), np.ones(nC))
    a = me.attributes.new("paver_depth", "FLOAT", "POINT")
    a.data.foreach_set("value", np.concatenate([depF, np.array(depC)]).astype(np.float32))
    a = me.attributes.new("paver_uv", "FLOAT2", "POINT")
    a.data.foreach_set("vector", np.concatenate([uvF, np.array(uvC).reshape(-1, 2)]).astype(np.float32).ravel())
    # smooth chamfers, crisp top and sides: full stones smooth with sharp ring edges and corners; cut stones flat
    sm = np.zeros(len(me.polygons), bool)
    sm[:nfF] = True
    me.polygons.foreach_set("use_smooth", sm)
    ne = len(me.edges)
    ev = np.empty(ne * 2, np.int64)
    me.edges.foreach_get("vertices", ev)
    ev = ev.reshape(-1, 2)
    nvF = len(vertsF)
    ring = np.concatenate([ringF, np.full(len(vC), -1)])
    corn = np.concatenate([cornF, np.full(len(vC), -1)])
    r0, r1_ = ring[ev[:, 0]], ring[ev[:, 1]]
    full_e = (ev[:, 0] < nvF) & (ev[:, 1] < nvF)
    sharp = ~full_e | ((r0 == r1_) & (r0 != 1)) | (((r0 == 2) & (r1_ == 3)) | ((r0 == 3) & (r1_ == 2))) & (corn[ev[:, 0]] == corn[ev[:, 1]])
    sa_ = me.attributes.get("sharp_edge") or me.attributes.new("sharp_edge", "BOOLEAN", "EDGE")
    sa_.data.foreach_set("value", sharp)
    me.materials.append(mats["stone"])
    ob = bpy.data.objects.new(name, me)
    coll.objects.link(ob)
    ob["paver"] = "Rectangular 6 cm block, black"

    # ---- the joint sand: the outline 4 mm under the stone tops
    sand_ob = None
    if sand:
        ts = R.t.copy()
        ts[:, :, 2] -= SAND_DROP
        ms = bpy.data.meshes.new(name + "_joint_sand")
        ms.from_pydata(ts.reshape(-1, 3).tolist(), [], [(3 * i, 3 * i + 1, 3 * i + 2) for i in range(len(ts))])
        ms.update()
        bm = bmesh.new()
        bm.from_mesh(ms)
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
        bm.to_mesh(ms)
        bm.free()
        ms.materials.append(mats["sand"])
        sand_ob = bpy.data.objects.new(name + "_joint_sand", ms)
        coll.objects.link(sand_ob)

    # ---- weeds: joints next to the beds, in shade only, a few
    weeds_ob = None
    if weed_count and len(weed_near):
        kd = KDTree(len(weed_near))
        for i, p in enumerate(weed_near):
            kd.insert((p[0], p[1], 0.0), i)
        kd.balance()
        cand = []
        for j in range(nF):
            c, s = math.cos(angF[j]), math.sin(angF[j])
            for side in range(4):                        # a point in each of the four joints round the stone
                if side < 2:
                    u, v = (1 if side == 0 else -1) * (hl + JOINT / 2), rng.uniform(-0.6, 0.6) * hw
                else:
                    u, v = rng.uniform(-0.6, 0.6) * hl, (1 if side == 2 else -1) * (hw + JOINT / 2)
                x, y = cxF[j] + c * u - s * v, cyF[j] + s * u + c * v
                if kd.find((x, y, 0.0))[2] < weed_dist and R.inside(x, y) is not None:
                    cand.append((x, y, zc[j] - SAND_DROP))
        rng.shuffle(cand)
        picked = []
        for x, y, z in cand:
            if len(picked) >= weed_count:
                break
            if any((x - px) ** 2 + (y - py) ** 2 < 0.35 ** 2 for px, py, _ in picked):
                continue
            if shade_test is not None and not shade_test(x, y, z):
                continue
            picked.append((x, y, z))
        if picked:
            wv, wf, wr = [], [], []
            for x, y, z in picked:
                rr = rng.random()
                kind = rng.random()
                if kind < 0.65:                                   # a small grass tuft
                    for _ in range(rng.integers(4, 9)):
                        h = rng.uniform(0.014, 0.042)
                        az = rng.uniform(0, 2 * math.pi)
                        lean = rng.uniform(0.15, 0.75)
                        w = rng.uniform(0.0012, 0.0022)
                        bx_, by_ = x + rng.uniform(-0.001, 0.001), y + rng.uniform(-0.001, 0.001)
                        dxl, dyl = math.cos(az), math.sin(az)
                        px_, py_ = -dyl, dxl
                        i0 = len(wv)
                        mid = (bx_ + dxl * h * lean * 0.4, by_ + dyl * h * lean * 0.4, z + h * 0.55)
                        tip = (bx_ + dxl * h * lean, by_ + dyl * h * lean, z + h * (1.0 - 0.35 * lean))
                        wv += [(bx_ - px_ * w, by_ - py_ * w, z - 0.002), (bx_ + px_ * w, by_ + py_ * w, z - 0.002),
                               (mid[0] - px_ * w * 0.7, mid[1] - py_ * w * 0.7, mid[2]), (mid[0] + px_ * w * 0.7, mid[1] + py_ * w * 0.7, mid[2]), tip]
                        wf += [(i0, i0 + 1, i0 + 3, i0 + 2), (i0 + 2, i0 + 3, i0 + 4)]
                        wr += [rr + rng.uniform(-0.1, 0.1)] * 2
                else:                                             # a tiny rosette (purslane, spurge) creeping over the joint
                    nl = int(rng.integers(6, 10))
                    a0 = rng.uniform(0, 2 * math.pi)
                    for q in range(nl):
                        az = a0 + q * 2 * math.pi / nl + rng.uniform(-0.3, 0.3)
                        ln = rng.uniform(0.005, 0.010)
                        wd = ln * 0.30
                        dxl, dyl = math.cos(az), math.sin(az)
                        px_, py_ = -dyl, dxl
                        i0 = len(wv)
                        zz = z + 0.0035
                        wv += [(x, y, z - 0.001), (x + dxl * ln * 0.5 - px_ * wd, y + dyl * ln * 0.5 - py_ * wd, zz + 0.0015),
                               (x + dxl * ln, y + dyl * ln, zz + 0.0005), (x + dxl * ln * 0.5 + px_ * wd, y + dyl * ln * 0.5 + py_ * wd, zz + 0.0015)]
                        wf += [(i0, i0 + 1, i0 + 2, i0 + 3)]
                        wr += [min(0.8, rr)]
            mw = bpy.data.meshes.new(name + "_weeds")
            mw.from_pydata(wv, [], wf)
            mw.update()
            a = mw.attributes.new("weed_rand", "FLOAT", "FACE")
            a.data.foreach_set("value", np.clip(np.array(wr, np.float32), 0.0, 1.0))
            mw.polygons.foreach_set("use_smooth", np.ones(len(mw.polygons), bool))
            mw.materials.append(mats["weed"])
            weeds_ob = bpy.data.objects.new(name + "_weeds", mw)
            coll.objects.link(weeds_ob)
            log(f"paver_pattern: {name}: {len(picked)} tiny weeds in shaded joints next to the beds (of {len(cand)} candidate joints)")

    area = R.area
    log(f"paver_pattern: {name}: {pattern} at {angle_deg:.1f} deg, {nF} full + {nC} cut stones on {area:.1f} m2 "
        f"({(nF + nC) / max(area, 1e-9):.1f} per m2; typical 45), {len(borders)} soldier edges, {len(wear_tracks)} wear tracks")
    tops = [_rect(c_[0], c_[1], c_[2], hl, hw) for c_ in FULL] + [p_ for c_ in CUT for _, p_ in c_[4]]      # for checks (2D outlines)
    return {"stones": ob, "sand": sand_ob, "weeds": weeds_ob, "full": nF, "cut": nC, "area": area, "materials": mats, "tops": tops}


def kerb(name, coll, segments, width=0.10, top=0.0, depth=0.20, mat=None, inward=None):
    """A simple concrete edge strip (flush or raised) along straight segments ((x0, y0), (x1, y1)); `top` a number or z(x, y);
    the strip lies on the LEFT of each segment unless inward is given as -1."""
    zf = top if callable(top) else (lambda x, y, _t=float(top): _t)
    vs, fs = [], []
    for (ax, ay), (bx, by) in segments:
        L = math.hypot(bx - ax, by - ay)
        if L < 1e-4:
            continue
        nx, ny = -(by - ay) / L * (inward or 1), (bx - ax) / L * (inward or 1)
        q = [(ax, ay), (bx, by), (bx + nx * width, by + ny * width), (ax + nx * width, ay + ny * width)]
        q = _ccw(q)
        i0 = len(vs)
        vs += [(x, y, zf(x, y)) for x, y in q] + [(x, y, zf(x, y) - depth) for x, y in q]
        fs.append((i0, i0 + 1, i0 + 2, i0 + 3))
        for k in range(4):
            a0, a1 = i0 + k, i0 + (k + 1) % 4
            fs.append((a0, a0 + 4, a1 + 4, a1))
    me = bpy.data.meshes.new(name)
    me.from_pydata(vs, [], fs)
    me.update()
    if mat is not None:
        me.materials.append(mat)
    ob = bpy.data.objects.new(name, me)
    coll.objects.link(ob)
    return ob
