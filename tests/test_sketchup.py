"""SketchUp bridge: spec validation, Ruby syntax + mock execution, preview files, status exit code.

NOTHING here runs real SketchUp (it is not installed). The mock proves the builder's logic and call counts only.
"""
import copy
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import trimesh

from engine import sketchup, sketchup_spec as S

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "tests" / "fixtures" / "sketchup_demo_villa.json"
RUBY = "/usr/bin/ruby" if Path("/usr/bin/ruby").exists() else shutil.which("ruby")
needs_ruby = pytest.mark.skipif(not RUBY, reason="no ruby interpreter")


def demo():
    return json.loads(DEMO.read_text())


def tiny(objects, **kw):
    d = {"spec_version": 1, "name": "t", "objects": objects, "materials": {"m": {"rgb": [1, 2, 3]}}}
    d.update(kw)
    return d


# ----------------------------------------------------------------------------- validation
def test_demo_spec_is_valid_and_marked_demo():
    spec = demo()
    info = S.validate(spec)
    assert info["objects"] == 16 and "DEMO" in spec["description"]
    assert "DRAFT" in S.lower(spec)["description"]


def test_demo_dimensions_match_brief():
    low = S.lower(demo())
    slab = next(n for p, n in S.leaves(low) if n["name"] == "ground_slab")
    mn, mx = S._bbox([slab])
    assert (mx[0] - mn[0], mx[1] - mn[1]) == pytest.approx((17.0, 21.75))
    pool = next(n for p, n in S.leaves(low) if n["name"] == "pool_water")
    xs = [p[0] for p in pool["footprint"]]
    ys = [p[1] for p in pool["footprint"]]
    assert (max(xs) - min(xs), max(ys) - min(ys)) == pytest.approx((7.9, 2.3))   # internal pool size
    carport = next(n for p, n in S.leaves(low) if n["name"] == "carport_pad")
    assert max(q[0] for q in carport["footprint"]) - min(q[0] for q in carport["footprint"]) == pytest.approx(6)
    # ceiling height 3.00 clear: first-floor slab soffit z=3.0 above ground-floor walls starting at 0
    w = next(n for p, n in S.leaves(low) if n["name"].startswith("ground_floor_walls_wall"))
    assert w["z0"] == 0 and w["height"] == 3.0


@pytest.mark.parametrize("mutate, needle", [
    (lambda s: s.update(extra=1), "unknown key"),
    (lambda s: s.update(spec_version=2), "spec_version"),
    (lambda s: s.update(name="bad name!"), "name"),
    (lambda s: s["objects"][0].update(height=float("nan")), "finite"),
    (lambda s: s["objects"][0].update(height=-1), "> 0"),
    (lambda s: s["objects"][0].update(z0=5000), "outside allowed range"),
    (lambda s: s["objects"][0].update(bogus=1), "unknown key"),
    (lambda s: s["objects"][0].update(material="nope"), "not defined"),
    (lambda s: s["objects"][0].update(footprint=[[0, 0], [1, 1]]), "3.."),
    (lambda s: s["objects"][0].update(footprint=[[0, 0], [2, 2], [2, 0], [0, 2]]), "self-intersection"),
    (lambda s: s["objects"][0].update(footprint=[[0, 0], [1, 0], [2, 0]]), "zero area"),
    (lambda s: s["objects"].append({"type": "teleporter"}), "must be one of"),
    (lambda s: s.update(scenes=[{"name": "a", "eye": [1, 1, 1], "target": [1, 1, 1]}]), "differ"),
    (lambda s: s.update(units="ft"), "metres"),
])
def test_bad_specs_rejected(mutate, needle):
    spec = tiny([{"type": "extrude", "footprint": [[0, 0], [4, 0], [4, 3], [0, 3]], "height": 3, "material": "m"}])
    mutate(spec)
    with pytest.raises(S.SpecError) as e:
        S.validate(spec)
    assert needle in str(e.value)


def test_bad_json_values_rejected():
    for bad in (True, "3", None, float("inf")):
        spec = tiny([{"type": "box", "origin": [0, 0, 0], "size": [1, 1, bad]}])
        with pytest.raises(S.SpecError):
            S.validate(spec)


def test_wall_opening_must_fit():
    wall = {"type": "wall", "path": [[0, 0], [5, 0]], "thickness": 0.2, "height": 3,
            "openings": [{"kind": "window", "offset": 4.5, "width": 1.0, "height": 1.0}]}
    with pytest.raises(S.SpecError, match="longer than segment"):
        S.validate(tiny([wall]))
    wall["openings"] = [{"kind": "window", "offset": 1, "width": 1.0, "height": 2.5, "sill": 0.9}]
    with pytest.raises(S.SpecError, match="exceeds wall height"):
        S.validate(tiny([wall]))
    wall["openings"] = [{"kind": "door", "offset": 1, "width": 1.0, "height": 2.1},
                        {"kind": "door", "offset": 1.5, "width": 1.0, "height": 2.1}]
    with pytest.raises(S.SpecError, match="overlaps"):
        S.validate(tiny([wall]))


def test_roof_variants_and_nesting_limit():
    rect = [[0, 0], [10, 0], [10, 6], [0, 6]]
    S.validate(tiny([{"type": "roof", "kind": "gable", "footprint": rect, "ridge_height": 2, "ridge_dir": "x"}]))
    with pytest.raises(S.SpecError, match="axis-aligned"):
        S.validate(tiny([{"type": "roof", "kind": "gable", "footprint": [[0, 0], [10, 1], [10, 6], [0, 6]],
                          "ridge_height": 2, "ridge_dir": "x"}]))
    deep = {"type": "text", "text": "x", "point": [0, 0, 0]}
    for _ in range(10):
        deep = {"type": "group", "objects": [deep]}
    with pytest.raises(S.SpecError, match="nested deeper"):
        S.validate(tiny([deep]))


# ----------------------------------------------------------------------------- lowering geometry
def test_wall_with_opening_pieces_cover_correct_volume():
    wall = {"type": "wall", "path": [[0, 0], [6, 0]], "thickness": 0.2, "height": 3,
            "openings": [{"kind": "window", "offset": 2, "width": 1.5, "height": 1.2, "sill": 0.9}]}
    low = S.lower(tiny([wall]))
    vol = 0.0
    for p, n in S.leaves(low):
        if n["kind"] == "prism" and p.startswith("wall/"):
            xs = [q[0] for q in n["footprint"]]
            ys = [q[1] for q in n["footprint"]]
            vol += (max(xs) - min(xs)) * (max(ys) - min(ys)) * n["height"]
    assert vol == pytest.approx(6 * 0.2 * 3 - 1.5 * 0.2 * 1.2)


@pytest.mark.parametrize("ridge_dir", ["x", "y"])
def test_gable_mesh_is_closed_with_outward_normals(ridge_dir):
    spec = tiny([{"type": "roof", "kind": "gable", "footprint": [[0, 0], [10, 0], [10, 6], [0, 6]],
                  "ridge_height": 2, "ridge_dir": ridge_dir, "z0": 3}])
    node = next(n for p, n in S.leaves(S.lower(spec)) if n["kind"] == "mesh")
    m = sketchup_tri(node)
    assert m.is_watertight and m.is_winding_consistent
    assert m.volume == pytest.approx(0.5 * (6 if ridge_dir == "x" else 10) * 2 * (10 if ridge_dir == "x" else 6))


def sketchup_tri(node):
    V, T = [], []
    for poly in S.polygons(node):
        base = len(V)
        V += poly
        T += [(base + a, base + b, base + c) for a, b, c in sketchup.triangulate_polygon(poly)]
    return trimesh.Trimesh(V, T, process=True)


def test_prisms_are_closed_solids_even_for_concave_footprints():
    L = [[0, 0], [6, 0], [6, 2], [2, 2], [2, 5], [0, 5]]
    low = S.lower(tiny([{"type": "extrude", "footprint": L, "height": 2}]))
    node = next(n for p, n in S.leaves(low) if n["kind"] == "prism")
    m = sketchup_tri(node)
    assert m.is_watertight and m.volume == pytest.approx((6 * 2 + 2 * 3) * 2)


def test_flat_roof_parapet_and_pool_present():
    low = S.lower(demo())
    names = [p for p, n in S.leaves(low)]
    assert any("flat_roof_parapet" in n for n in names) and any("pool_water" in n for n in names)
    assert any(n["kind"] == "text" and "DRAFT" in n["text"] for p, n in S.leaves(low))


# ----------------------------------------------------------------------------- Ruby: syntax + mock
@needs_ruby
@pytest.mark.parametrize("f", ["builder.rb", "startup.rb", "mock_sketchup.rb"])
def test_ruby_syntax(f):
    r = subprocess.run([RUBY, "-c", str(sketchup.RUBY_DIR / f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_builder_has_no_dangerous_calls():
    src = (sketchup.RUBY_DIR / "builder.rb").read_text()
    code = "\n".join(l.split("#")[0] for l in src.splitlines())
    for bad in (r"\beval\b", r"instance_eval", r"class_eval", r"\bsystem\b", r"`", r"\bexec\b", r"Net::", r"open-uri",
                r"\bsocket\b", r"Open3", r"\bFile\.delete\b", r"\bFileUtils\.rm", r"\bKernel\.open\b", r"\bIO\.popen\b"):
        assert not re.search(bad, code), bad


@needs_ruby
def test_mock_execution_counts_for_demo(tmp_path):
    low = S.lower(demo())
    done = sketchup.run_mock(low, tmp_path / "o")
    exp = S.node_counts(low)
    assert done["status"] == "ok" and done["errors"] == []
    c = done["counts"]
    assert c["groups"] == exp["sketchup_groups"] == 69
    assert c["prisms"] == exp["prism"] and c["texts"] == exp["text"]
    assert c["materials"] == exp["materials"] and c["layers"] == exp["layers"] and c["scenes"] == 2
    assert done["bbox_m"] == pytest.approx([0.0, -6.25, -1.75, 25.0, 21.75, 7.1], abs=1e-3)
    calls = json.loads((tmp_path / "o" / "mock_calls.json").read_text())
    assert calls["quit_called"] is True and calls["model.save"] == 1
    for ext in ("skp", "png", "dae"):
        assert (tmp_path / "o" / f"demo_villa.{ext}").exists()
    assert "DRAFT" in done["stamp"]


@needs_ruby
def test_mock_error_isolation_one_object_fails_model_continues(tmp_path):
    low = S.lower(demo())
    done = sketchup.run_mock(low, tmp_path / "o", env_extra={"CA_MOCK_FAIL_NAME": "post_2"})
    assert done["status"] == "partial"
    assert [e["object"] for e in done["errors"]] == ["post_2"]
    assert done["counts"]["prisms"] == S.node_counts(low)["prism"] - 1
    assert (tmp_path / "o" / "demo_villa.skp").exists()


@needs_ruby
def test_mock_pushpull_direction_is_corrected(tmp_path):
    low = S.lower(tiny([{"type": "extrude", "footprint": [[0, 0], [4, 0], [4, 3], [0, 3]], "z0": 1, "height": 3}]))
    done = sketchup.run_mock(low, tmp_path / "o", env_extra={"CA_MOCK_FLIP_PUSHPULL": "1"})
    assert done["bbox_m"][2] == pytest.approx(1.0) and done["bbox_m"][5] == pytest.approx(4.0)
    assert any("pushpull direction corrected" in w for w in done["warnings"])


@needs_ruby
def test_builder_rejects_unlowered_spec_and_still_writes_done_json(tmp_path):
    bad = tmp_path / "raw.json"
    bad.write_text(json.dumps(demo()))
    out = tmp_path / "o"
    r = subprocess.run([RUBY, str(sketchup.RUBY_DIR / "mock_sketchup.rb"), str(bad), str(out)],
                       capture_output=True, text=True)
    assert r.returncode == 0
    done = json.loads((out / "done.json").read_text())
    assert done["status"] == "failed"
    assert "ca sketchup ruby" in done["errors"][0]["error"]


def test_ruby_package_written(tmp_path):
    startup = sketchup.write_package(S.lower(demo()), tmp_path)
    pkg = startup.parent
    for f in ("scene.json", "builder.rb", "startup.rb", "run_config.json"):
        assert (pkg / f).exists()
    cfg = json.loads((pkg / "run_config.json").read_text())
    assert cfg["out"] == str(tmp_path.resolve()) and cfg["spec"].endswith("scene.json")


# ----------------------------------------------------------------------------- preview
def test_preview_png_obj_dae_created(tmp_path):
    res = sketchup.preview(S.lower(demo()), tmp_path)
    png = Path(res["png"])
    assert png.exists() and png.read_bytes()[:4] == b"\x89PNG" and png.stat().st_size > 20_000
    scene = trimesh.load(res["obj"])
    assert len(scene.geometry) >= 10 if hasattr(scene, "geometry") else True
    import xml.etree.ElementTree as ET
    root = ET.parse(res["dae"]).getroot()
    ns = {"c": "http://www.collada.org/2005/11/COLLADASchema"}
    assert len(root.findall(".//c:geometry", ns)) == res["objects"] == 61
    assert root.find(".//c:up_axis", ns).text == "Z_UP"
    assert res["bbox_m"][3] == pytest.approx(25.0)


# ----------------------------------------------------------------------------- status / run / cli
def test_status_exit_3_when_sketchup_absent(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("CA_SKETCHUP_APP_DIRS", str(tmp_path))
    monkeypatch.delenv("CA_SKETCHUP_APP", raising=False)
    assert sketchup.main(["status"]) == 3
    assert "NOT installed" in capsys.readouterr().out


def test_status_finds_fake_install_and_reads_version(tmp_path, monkeypatch, capsys):
    import plistlib
    app = tmp_path / "SketchUp 2099" / "SketchUp.app" / "Contents"
    app.mkdir(parents=True)
    (app / "Info.plist").write_bytes(plistlib.dumps({"CFBundleShortVersionString": "99.0.1"}))
    (tmp_path / "SketchUp 2099" / "LayOut.app").mkdir()
    monkeypatch.setenv("CA_SKETCHUP_APP_DIRS", str(tmp_path))
    assert sketchup.main(["status"]) == 0
    out = capsys.readouterr().out
    assert "99.0.1" in out and "LayOut" in out


def test_run_exit_3_without_sketchup(tmp_path, monkeypatch):
    monkeypatch.setenv("CA_SKETCHUP_APP_DIRS", str(tmp_path / "none"))
    assert sketchup.main(["run", str(DEMO), "--out", str(tmp_path / "o")]) == 3


@needs_ruby
def test_run_polls_done_json_with_fake_launcher(tmp_path):
    """Full run() path: package -> 'launch' (here: ruby+mock instead of SketchUp) -> poll done.json."""
    low = S.lower(demo())
    out = tmp_path / "o"

    def fake_launch(app, startup):
        cfg = json.loads((startup.parent / "run_config.json").read_text())
        subprocess.run([RUBY, str(sketchup.RUBY_DIR / "mock_sketchup.rb"), cfg["spec"], cfg["out"],
                        str(startup.parent / "builder.rb")], check=True, capture_output=True)

    code, res = sketchup.run_sketchup(low, out, timeout=20, launcher=fake_launch, poll=0.1, app=Path("/fake/SketchUp.app"))
    assert code == 0 and res["status"] == "ok" and res["counts"]["groups"] == 69


def test_run_timeout(tmp_path):
    code, res = sketchup.run_sketchup(S.lower(demo()), tmp_path / "o", timeout=0.3, launcher=lambda a, s: None,
                                      poll=0.1, app=Path("/fake/SketchUp.app"))
    assert code == 4 and "Ruby Console" in res["hint"]


def test_launch_command_uses_open_with_rubystartup(monkeypatch):
    seen = {}
    monkeypatch.setattr(subprocess, "run", lambda cmd, **k: seen.setdefault("cmd", cmd))
    sketchup.launch_sketchup(Path("/Applications/SketchUp 2026/SketchUp.app"), Path("/x/startup.rb"))
    assert seen["cmd"] == ["open", "-n", "-a", "/Applications/SketchUp 2026/SketchUp.app", "--args",
                           "-RubyStartup", "/x/startup.rb"]


def test_cli_validate_invalid_exit_1(tmp_path, capsys):
    bad = tmp_path / "bad.json"
    d = demo()
    d["objects"][0]["bogus"] = 1
    bad.write_text(json.dumps(d))
    assert sketchup.main(["validate", str(bad)]) == 1
    assert "unknown key" in capsys.readouterr().out
    assert sketchup.main(["validate", str(DEMO)]) == 0


def test_ca_launcher_routes_sketchup():
    assert "sketchup)" in (ROOT / "bin" / "ca").read_text()
