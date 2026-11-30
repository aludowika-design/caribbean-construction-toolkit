import json
import subprocess
import sys
from pathlib import Path
import pytest
from engine.frame import analyze

ROOT = Path(__file__).resolve().parents[1]
MAT = {"steel": {"E_MPa": 210000, "G_MPa": 81000, "nu": 0.3}}
SEC = {"S": {"A_mm2": 5380, "Iy_mm4": 6.04e6, "Iz_mm4": 83.56e6, "J_mm4": 2.01e5}}


def beam_spec():
    return {"plane": "XY", "nodes": {"A": [0, 0, 0], "B": [6, 0, 0]}, "materials": MAT, "sections": SEC,
            "members": [{"name": "M1", "i": "A", "j": "B", "material": "steel", "section": "S"}],
            "supports": {"A": "pinned", "B": "roller_y"},
            "member_loads": [{"member": "M1", "dir": "Fy", "w_kN_per_m": -10, "case": "D"}],
            "combos": {"SLS": {"D": 1.0}}}


def test_simply_supported_udl():
    # Textbook closed form (any statics text): M = wL^2/8 = 45 kNm, R = wL/2 = 30 kN
    r, _ = analyze(beam_spec())
    assert r.outputs["members"][0]["Mz_absmax_kNm"] == pytest.approx(45, rel=1e-3)
    assert sum(x["FY_kN"] for x in r.outputs["reactions"]) == pytest.approx(60, rel=1e-3)


def test_cantilever_column_drift():
    # Closed form: tip deflection P h^3 / (3EI), base moment P h; P=10 kN, h=3 m
    spec = {"plane": "XY", "nodes": {"A": [0, 0, 0], "B": [0, 3, 0]}, "materials": MAT, "sections": SEC,
            "members": [{"name": "C1", "i": "A", "j": "B", "material": "steel", "section": "S"}],
            "supports": {"A": "fixed"}, "node_loads": [{"node": "B", "dir": "FX", "P_kN": 10, "case": "W"}],
            "combos": {"W1": {"W": 1.0}}, "drift_nodes": {"B": 3.0}, "drift_limit_ratio": 1 / 300}
    r, _ = analyze(spec)
    d_mm = 10 * 3 ** 3 / (3 * 210e6 * 83.56e-6) * 1000
    assert r.outputs["drifts"][0]["DX_mm"] == pytest.approx(d_mm, rel=1e-3)
    assert r.outputs["members"][0]["Mz_absmax_kNm"] == pytest.approx(30, rel=1e-3)


def test_missing_inputs():
    r, m = analyze({"nodes": {}})
    assert m is None and "members" in r.required_inputs


def test_cli_outputs(tmp_path):
    inp = tmp_path / "in.json"
    inp.write_text(json.dumps(beam_spec()))
    subprocess.run([sys.executable, str(ROOT / "engine/frame.py"), "analyze", "--input", str(inp),
                    "--out", str(tmp_path)], check=True, cwd="/")
    assert (tmp_path / "frame.png").exists() and (tmp_path / "frame_members.csv").exists()
    assert "DRAFT" in (tmp_path / "frame_analysis.md").read_text()


def _portal_spec():
    # 2D cantilever column with ULS and SLS combos; plane XY restrains DZ at all nodes
    return {"plane": "XY", "nodes": {"A": [0, 0, 0], "B": [0, 3, 0]}, "materials": MAT, "sections": SEC,
            "members": [{"name": "C1", "i": "A", "j": "B", "material": "steel", "section": "S"}],
            "supports": {"A": "fixed"}, "node_loads": [{"node": "B", "dir": "FX", "P_kN": 10, "case": "W"}],
            "combos": {"1.2D+1.0W": {"W": 1.0}, "SLS drift 0.6W": {"W": 0.6}, "W service": {"W": 0.7}},
            "drift_nodes": {"B": 3.0}, "drift_limit_ratio": 1 / 300}


def test_drift_limit_only_on_sls_combos_and_reactions_at_supports():
    r, _ = analyze(_portal_spec())
    drift_checks = [c.name for c in r.checks if c.name.startswith("Drift")]
    assert drift_checks == ["Drift B SLS drift 0.6W"]
    assert len(r.outputs["drifts"]) == 3                       # all reported, one checked
    assert {x["node"] for x in r.outputs["reactions"]} == {"A"}  # not the free node B
    spec = _portal_spec()
    spec["sls_combos"] = ["W service"]
    r2, _ = analyze(spec)
    assert len([c for c in r2.checks if c.name.startswith("Drift")]) == 2
    spec = _portal_spec()
    spec["combos"] = {"1.2D+1.0W": {"W": 1.0}}
    r3, _ = analyze(spec)
    assert not r3.checks and any(x.startswith("sls_combos") for x in r3.required_inputs)


def test_cli_name_prefixes_outputs(tmp_path):
    inp = tmp_path / "in.json"
    inp.write_text(json.dumps(beam_spec()))
    subprocess.run([sys.executable, str(ROOT / "engine/frame.py"), "analyze", "--input", str(inp),
                    "--out", str(tmp_path), "--name", "frame_g2"], check=True, cwd="/")
    assert (tmp_path / "frame_g2.json").exists() and (tmp_path / "frame_g2.png").exists()
    assert (tmp_path / "frame_g2_members.csv").exists() and not (tmp_path / "frame.png").exists()
