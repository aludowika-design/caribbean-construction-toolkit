"""sketchup.py — "draw in SketchUp from code" bridge (DRAFT: concept geometry, not for construction).

  ca sketchup validate spec.json
  ca sketchup ruby     spec.json --out dir     write the Ruby run package (no SketchUp needed)
  ca sketchup preview  spec.json --out dir     PNG + OBJ + DAE WITHOUT SketchUp (matplotlib/trimesh)
  ca sketchup mock     spec.json --out dir     run builder.rb against a recording MOCK of the SketchUp API
  ca sketchup status                           find SketchUp.app (exit 3 if missing)
  ca sketchup run      spec.json --out dir [--timeout 600] [--keep-open]

Exit codes: 0 ok · 1 spec invalid / bad input · 3 SketchUp not installed · 4 timeout · 5 build reported failure.
Nothing here has been tested against a real SketchUp yet (see docs/sketchup-bridge.md).
"""
from __future__ import annotations

import argparse
import glob
import json
import math
import os
import plistlib
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine import sketchup_spec as S  # noqa: E402

RUBY_DIR = Path(__file__).resolve().parent / "sketchup_ruby"
PACKAGE_DIR = "ca_package"
DEFAULT_RUBY = "/usr/bin/ruby"
EXIT_INVALID, EXIT_NO_SKETCHUP, EXIT_TIMEOUT, EXIT_BUILD_FAILED = 1, 3, 4, 5


# ----------------------------------------------------------------------------- spec io
def load_spec(path: str | Path) -> dict:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise S.SpecError([f"cannot read spec {path}: {e}"])


def lowered_from(path: str | Path) -> dict:
    return S.lower(load_spec(path))


# ----------------------------------------------------------------------------- Ruby run package
def write_package(lowered: dict, out: Path, keep_open: bool = False) -> Path:
    """Write <out>/ca_package/{scene.json, builder.rb, startup.rb, run_config.json}; return startup.rb path."""
    out = Path(out).resolve()
    pkg = out / PACKAGE_DIR
    pkg.mkdir(parents=True, exist_ok=True)
    (pkg / "scene.json").write_text(json.dumps(lowered, indent=1), encoding="utf-8")
    for f in ("builder.rb", "startup.rb"):
        shutil.copyfile(RUBY_DIR / f, pkg / f)
    (pkg / "run_config.json").write_text(json.dumps(
        {"spec": str(pkg / "scene.json"), "out": str(out), "keep_open": bool(keep_open)}, indent=1))
    return pkg / "startup.rb"


# ----------------------------------------------------------------------------- SketchUp discovery
def _app_roots() -> list[str]:
    env = os.environ.get("CA_SKETCHUP_APP_DIRS")
    if env:
        return [p for p in env.split(os.pathsep) if p]
    return ["/Applications", str(Path.home() / "Applications")]


def _ver_key(p: str):
    import re
    nums = re.findall(r"\d+", p)
    return [int(n) for n in nums]


def find_sketchup() -> list[Path]:
    """All SketchUp.app bundles found, newest first. CA_SKETCHUP_APP (path to .app) wins if set."""
    forced = os.environ.get("CA_SKETCHUP_APP")
    if forced:
        return [Path(forced)] if Path(forced).is_dir() else []
    found: list[str] = []
    for root in _app_roots():
        found += glob.glob(f"{root}/SketchUp*/SketchUp.app") + glob.glob(f"{root}/SketchUp*.app")
    found = sorted(set(found), key=_ver_key, reverse=True)
    return [Path(p) for p in found]


def app_info(app: Path) -> dict:
    info = {"app": str(app), "version": None, "edition_hints": []}
    plist = app / "Contents" / "Info.plist"
    try:
        with open(plist, "rb") as fh:
            pl = plistlib.load(fh)
        info["version"] = pl.get("CFBundleShortVersionString") or pl.get("CFBundleVersion")
    except Exception as e:  # noqa: BLE001
        info["edition_hints"].append(f"could not read Info.plist: {e}")
    sib = app.parent
    if (sib / "LayOut.app").exists():
        info["edition_hints"].append("LayOut.app installed next to it: desktop Pro/Studio-style install")
    else:
        info["edition_hints"].append("no LayOut.app next to it: may be a limited edition")
    info["edition_hints"].append("licence tier is confirmed only by `is_pro` in done.json after the first run "
                                 "(Sketchup.is_pro?); the Free web version cannot run Ruby")
    return info


def cmd_status(a) -> int:
    apps = find_sketchup()
    if not apps:
        print("SketchUp is NOT installed (searched: " + ", ".join(_app_roots()) + ").\n"
              "Install SketchUp desktop (Pro/Studio, Ruby API) from sketchup.com, then run `ca sketchup status` again.\n"
              "Until then use `ca sketchup preview` (no SketchUp needed).")
        return EXIT_NO_SKETCHUP
    print(json.dumps(app_info(apps[0]), indent=1))
    if len(apps) > 1:
        print("other installs:", ", ".join(str(p) for p in apps[1:]))
    return 0


# ----------------------------------------------------------------------------- run
def launch_sketchup(app: Path, startup: Path) -> None:
    """macOS: SketchUp must be started with `open` (switches are read via NSUserDefaults), -n = new instance."""
    subprocess.run(["open", "-n", "-a", str(app), "--args", "-RubyStartup", str(startup)], check=True)


def run_sketchup(lowered: dict, out: Path, timeout: float = 600, keep_open: bool = False,
                 launcher=None, poll: float = 1.0, app: Path | None = None) -> tuple[int, dict]:
    apps = [app] if app else find_sketchup()
    if not apps:
        return EXIT_NO_SKETCHUP, {"error": "SketchUp is not installed (see `ca sketchup status`)"}
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    startup = write_package(lowered, out, keep_open)
    done = out / "done.json"
    if done.exists():
        done.unlink()
    (launcher or launch_sketchup)(apps[0], startup)
    t0 = time.time()
    while time.time() - t0 < timeout:
        if done.exists():
            try:
                res = json.loads(done.read_text(encoding="utf-8"))
            except ValueError:
                time.sleep(poll)
                continue
            res["_elapsed_s"] = round(time.time() - t0, 1)
            return (0 if res.get("status") in ("ok", "partial") else EXIT_BUILD_FAILED), res
        time.sleep(poll)
    return EXIT_TIMEOUT, {"error": f"no done.json after {timeout:g} s",
                          "hint": "SketchUp may be waiting on a welcome/licence dialog, or the window was not in focus "
                                  "(screen locked?). Fallback: in SketchUp open Window > Ruby Console and run: "
                                  f"load '{startup}'"}


def cmd_run(a) -> int:
    try:
        low = lowered_from(a.spec)
    except S.SpecError as e:
        print("INVALID SPEC\n" + str(e))
        return EXIT_INVALID
    code, res = run_sketchup(low, Path(a.out), a.timeout, a.keep_open)
    print(json.dumps(_short(res), indent=1))
    return code


def _short(res: dict) -> dict:
    keep = {k: res.get(k) for k in ("status", "name", "counts", "bbox_m", "files", "sketchup", "_elapsed_s",
                                    "error", "hint") if k in res}
    errs = res.get("errors") or []
    keep["errors"] = errs[:10] + ([f"... {len(errs) - 10} more (see done.json)"] if len(errs) > 10 else [])
    keep["warnings"] = (res.get("warnings") or [])[:10]
    return keep


# ----------------------------------------------------------------------------- mock
def run_mock(lowered: dict, out: Path, ruby: str | None = None, env_extra: dict | None = None) -> dict:
    ruby = ruby or (DEFAULT_RUBY if Path(DEFAULT_RUBY).exists() else shutil.which("ruby"))
    if not ruby:
        raise RuntimeError("no ruby interpreter found for the mock run")
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    startup = write_package(lowered, out)
    (out / "done.json").unlink(missing_ok=True)
    env = {**os.environ, **(env_extra or {})}
    p = subprocess.run([ruby, str(RUBY_DIR / "mock_sketchup.rb"), str(startup.parent / "scene.json"), str(out),
                        str(startup.parent / "builder.rb")], capture_output=True, text=True, env=env, timeout=120)
    if p.returncode != 0:
        raise RuntimeError(f"mock run failed: {p.stderr[-500:]}")
    return json.loads((out / "done.json").read_text(encoding="utf-8"))


def cmd_mock(a) -> int:
    try:
        low = lowered_from(a.spec)
    except S.SpecError as e:
        print("INVALID SPEC\n" + str(e))
        return EXIT_INVALID
    done = run_mock(low, Path(a.out))
    exp = S.node_counts(low)
    ok = (done["counts"].get("groups") == exp["sketchup_groups"] and done["counts"].get("texts") == exp["text"]
          and not done["errors"])
    print(json.dumps({"mock_status": done["status"], "built": done["counts"], "expected_groups": exp["sketchup_groups"],
                      "counts_match": ok, "errors": done["errors"][:5],
                      "note": "MOCK only: proves builder logic, not that real SketchUp accepts it"}, indent=1))
    return 0 if ok else EXIT_BUILD_FAILED


# ----------------------------------------------------------------------------- geometry for preview/export
def _newell(poly):
    nx = ny = nz = 0.0
    for i, p in enumerate(poly):
        q = poly[(i + 1) % len(poly)]
        nx += (p[1] - q[1]) * (p[2] + q[2])
        ny += (p[2] - q[2]) * (p[0] + q[0])
        nz += (p[0] - q[0]) * (p[1] + q[1])
    return nx, ny, nz


def _tri_area2(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _in_tri(p, a, b, c):
    return (_tri_area2(a, b, p) >= -1e-12 and _tri_area2(b, c, p) >= -1e-12 and _tri_area2(c, a, p) >= -1e-12)


def triangulate_polygon(poly) -> list[tuple[int, int, int]]:
    """Ear-clip a simple planar 3D polygon; triangles keep the polygon's own orientation (normal)."""
    n = len(poly)
    if n == 3:
        return [(0, 1, 2)]
    nrm = _newell(poly)
    ax = max(range(3), key=lambda i: abs(nrm[i]))
    u, v = {0: (1, 2), 1: (2, 0), 2: (0, 1)}[ax]          # cyclic axes: + normal component <=> CCW
    p2 = [(q[u], q[v]) for q in poly]
    flip = nrm[ax] < 0
    idx = list(range(n))[::-1] if flip else list(range(n))
    tris: list[tuple[int, int, int]] = []
    guard = 0
    while len(idx) > 3 and guard < 10 * n * n:
        guard += 1
        for k in range(len(idx)):
            i0, i1, i2 = idx[k - 1], idx[k], idx[(k + 1) % len(idx)]
            a, b, c = p2[i0], p2[i1], p2[i2]
            if _tri_area2(a, b, c) <= 1e-12:
                continue
            if any(j not in (i0, i1, i2) and _in_tri(p2[j], a, b, c) for j in idx):
                continue
            tris.append((i0, i1, i2))
            idx.pop(k)
            break
        else:  # degenerate polygon: drop a collinear vertex or fan
            idx.pop(0) if len(idx) > 3 else None
    if len(idx) == 3:
        tris.append((idx[0], idx[1], idx[2]))
    return [(a, c, b) for a, b, c in tris] if flip else tris


def _mat_rgba(lowered: dict, name: str | None):
    if name and name in lowered["materials"]:
        m = lowered["materials"][name]
        return [c / 255 for c in m["rgb"]] + [m["alpha"]]
    return [0.78, 0.78, 0.78, 1.0]


def scene_meshes(lowered: dict) -> list[dict]:
    """[{name, material, rgba, vertices(list), triangles(list)}] for every prism/mesh leaf."""
    out = []
    for path, n in S.leaves(lowered):
        if n["kind"] == "text":
            continue
        V: list = []
        T: list = []
        for poly in S.polygons(n):
            base = len(V)
            V += [list(p) for p in poly]
            T += [(base + a, base + b, base + c) for a, b, c in triangulate_polygon(poly)]
        out.append({"name": path, "material": n.get("material"), "rgba": _mat_rgba(lowered, n.get("material")),
                    "vertices": V, "triangles": T})
    return out


def write_dae(lowered: dict, path: Path, meshes: list[dict] | None = None) -> Path:
    """Minimal COLLADA 1.4.1 writer (trimesh cannot export DAE). Z_UP, metres, one geometry per object."""
    meshes = meshes if meshes is not None else scene_meshes(lowered)
    ns = "http://www.collada.org/2005/11/COLLADASchema"
    ET.register_namespace("", ns)
    q = lambda t: f"{{{ns}}}{t}"  # noqa: E731
    root = ET.Element(q("COLLADA"), version="1.4.1")
    asset = ET.SubElement(root, q("asset"))
    ET.SubElement(asset, q("unit"), name="meter", meter="1")
    ET.SubElement(asset, q("up_axis")).text = "Z_UP"
    ET.SubElement(asset, q("subject")).text = S.MODEL_STAMP
    mats = {}
    for m in meshes:
        mats.setdefault(tuple(round(c, 4) for c in m["rgba"]), f"mat{len(mats)}")
    lfx, lmat, lgeo = (ET.SubElement(root, q(t)) for t in ("library_effects", "library_materials", "library_geometries"))
    for rgba, mid in mats.items():
        fx = ET.SubElement(lfx, q("effect"), id=mid + "-fx")
        tech = ET.SubElement(ET.SubElement(fx, q("profile_COMMON")), q("technique"), sid="common")
        ph = ET.SubElement(tech, q("lambert"))
        ET.SubElement(ET.SubElement(ph, q("diffuse")), q("color")).text = " ".join(f"{c:g}" for c in rgba)
        m_ = ET.SubElement(lmat, q("material"), id=mid, name=mid)
        ET.SubElement(m_, q("instance_effect"), url=f"#{mid}-fx")
    scene = ET.SubElement(ET.SubElement(root, q("library_visual_scenes")), q("visual_scene"), id="scene")
    for i, m in enumerate(meshes):
        gid = f"g{i}"
        geo = ET.SubElement(lgeo, q("geometry"), id=gid, name=m["name"])
        mesh = ET.SubElement(geo, q("mesh"))
        src = ET.SubElement(mesh, q("source"), id=gid + "-pos")
        flat = [c for v in m["vertices"] for c in v]
        ET.SubElement(src, q("float_array"), id=gid + "-arr", count=str(len(flat))).text = " ".join(f"{c:.6g}" for c in flat)
        acc = ET.SubElement(ET.SubElement(src, q("technique_common")), q("accessor"),
                            source=f"#{gid}-arr", count=str(len(m["vertices"])), stride="3")
        for pn in "XYZ":
            ET.SubElement(acc, q("param"), name=pn, type="float")
        vtx = ET.SubElement(mesh, q("vertices"), id=gid + "-vtx")
        ET.SubElement(vtx, q("input"), semantic="POSITION", source=f"#{gid}-pos")
        mid = mats[tuple(round(c, 4) for c in m["rgba"])]
        tri = ET.SubElement(mesh, q("triangles"), material=mid, count=str(len(m["triangles"])))
        ET.SubElement(tri, q("input"), semantic="VERTEX", source=f"#{gid}-vtx", offset="0")
        ET.SubElement(tri, q("p")).text = " ".join(str(k) for t in m["triangles"] for k in t)
        node = ET.SubElement(scene, q("node"), id=f"n{i}", name=m["name"])
        ig = ET.SubElement(node, q("instance_geometry"), url=f"#{gid}")
        bm = ET.SubElement(ET.SubElement(ig, q("bind_material")), q("technique_common"))
        ET.SubElement(bm, q("instance_material"), symbol=mid, target=f"#{mid}")
    sc = ET.SubElement(root, q("scene"))
    ET.SubElement(sc, q("instance_visual_scene"), url="#scene")
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)
    return path


def preview(lowered: dict, out: Path) -> dict:
    """Render PNG (iso + plan) and export OBJ + DAE without SketchUp."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection
    import trimesh

    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    name = lowered["name"]
    meshes = scene_meshes(lowered)
    light = np.array([0.4, -0.6, 0.7])
    light /= np.linalg.norm(light)
    polys, cols = [], []
    for path, n in S.leaves(lowered):
        if n["kind"] == "text":
            continue
        rgba = _mat_rgba(lowered, n.get("material"))
        for poly in S.polygons(n):
            nx, ny, nz = _newell(poly)
            ln = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
            shade = 0.55 + 0.45 * max(0.0, float(np.dot([nx / ln, ny / ln, nz / ln], light)))
            polys.append(poly)
            cols.append([min(1, rgba[0] * shade), min(1, rgba[1] * shade), min(1, rgba[2] * shade), rgba[3]])
    allp = np.array([p for poly in polys for p in poly])
    mn, mx = allp.min(axis=0), allp.max(axis=0)
    span = np.maximum(mx - mn, 1e-6)
    fig = plt.figure(figsize=(15, 7.5), dpi=110)
    for k, (title, elev, azim) in enumerate((("Isometric (from south-east)", 24, -52), ("Plan (top view)", 90, -90))):
        ax = fig.add_subplot(1, 2, k + 1, projection="3d")
        ax.add_collection3d(Poly3DCollection(polys, facecolors=cols, edgecolors=(0.25, 0.25, 0.25, 0.5), linewidths=0.2))
        ax.set_xlim(mn[0], mx[0]); ax.set_ylim(mn[1], mx[1]); ax.set_zlim(mn[2], mx[2])
        ax.set_box_aspect(tuple(span))
        ax.view_init(elev=elev, azim=azim)
        ax.set_title(title, fontsize=10)
        ax.set_xlabel("x east (m)"); ax.set_ylabel("y north (m)")
        if k == 1:
            ax.set_zticks([])
    fig.suptitle(f"{name} — {S.MODEL_STAMP}", fontsize=12, color="#aa0000")
    fig.text(0.5, 0.01, "Preview rendered in Python (not SketchUp). Metres; x east, y north, z up.", ha="center", fontsize=8)
    png = out / f"{name}_preview.png"
    fig.savefig(png)
    plt.close(fig)

    tm = {}
    for m in meshes:
        t = trimesh.Trimesh(vertices=np.array(m["vertices"]), faces=np.array(m["triangles"]), process=True)
        t.visual.face_colors = [int(c * 255) for c in m["rgba"]]
        tm[m["name"]] = t
    obj = out / f"{name}.obj"
    trimesh.Scene(tm).export(str(obj), file_type="obj")
    dae = write_dae(lowered, out / f"{name}.dae", meshes)
    return {"png": str(png), "obj": str(obj), "dae": str(dae), "objects": len(meshes),
            "triangles": sum(len(m["triangles"]) for m in meshes),
            "bbox_m": [round(float(v), 3) for v in (*mn, *mx)]}


def cmd_preview(a) -> int:
    try:
        low = lowered_from(a.spec)
    except S.SpecError as e:
        print("INVALID SPEC\n" + str(e))
        return EXIT_INVALID
    print(json.dumps(preview(low, Path(a.out)), indent=1))
    return 0


def cmd_validate(a) -> int:
    try:
        spec = load_spec(a.spec)
        info = S.validate(spec)
        low = S.lower(spec)
    except S.SpecError as e:
        print("INVALID SPEC\n" + str(e))
        return EXIT_INVALID
    print(json.dumps({"valid": True, **info, "lowered": S.node_counts(low), "stamp": S.MODEL_STAMP}))
    return 0


def cmd_ruby(a) -> int:
    try:
        low = lowered_from(a.spec)
    except S.SpecError as e:
        print("INVALID SPEC\n" + str(e))
        return EXIT_INVALID
    startup = write_package(low, Path(a.out))
    print(f"package: {startup.parent}\nstart manually:\n  open -n -a \"/Applications/SketchUp <year>/SketchUp.app\" "
          f"--args -RubyStartup \"{startup}\"\nor in SketchUp Ruby Console:  load '{startup}'")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="ca sketchup", description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="command", required=True)
    for c in ("validate", "ruby", "preview", "mock", "run"):
        sp = sub.add_parser(c)
        sp.add_argument("spec")
        if c != "validate":
            sp.add_argument("--out", required=True)
        if c == "run":
            sp.add_argument("--timeout", type=float, default=600)
            sp.add_argument("--keep-open", action="store_true", help="do not quit SketchUp afterwards")
    sub.add_parser("status")
    a = p.parse_args(argv)
    return {"validate": cmd_validate, "ruby": cmd_ruby, "preview": cmd_preview, "mock": cmd_mock,
            "run": cmd_run, "status": cmd_status}[a.command](a)


if __name__ == "__main__":
    raise SystemExit(main())
