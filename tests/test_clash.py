"""Tests for engine/clash.py with a planted-clash model and a clean model.
Expected gaps are hand-checked box arithmetic (unverified, no textbook)."""
import json
import subprocess
import sys
from pathlib import Path

from engine import bim, clash

ROOT = Path(__file__).resolve().parents[1]


def E(eid, kind, mn, mx, system=None):
    cls = {"structure": "IfcBeam", "duct": "IfcDuctSegment", "pipe": "IfcPipeSegment",
           "cable_tray": "IfcCableCarrierSegment", "sprinkler": "IfcFlowTerminal"}[kind]
    return {"id": eid, "ifc_class": cls, "kind": kind, "system": system or eid,
            "size_mm": None, "min_m": mn, "max_m": mx}


def planted_model():
    """Six isolated clusters 20 m apart in x: 3 hard + 3 clearance clashes."""
    return [
        # H1 duct crosses beam (hard)
        E("BEAM1", "structure", [0, 4.85, 2.6], [10, 5.15, 3.0]),
        E("D1", "duct", [2.7, 0, 2.65], [3.3, 9, 2.95]),
        # H2 pipe crosses duct (hard)
        E("P1", "pipe", [20, 1.95, 2.45], [30, 2.05, 2.55]),
        E("D2", "duct", [24.7, 0, 2.35], [25.3, 4, 2.65]),
        # H3 cable tray overlaps pipe (hard)
        E("T1", "cable_tray", [40, 0, 2.0], [50, 0.3, 2.1]),
        E("P2", "pipe", [44, 0.1, 2.05], [44.1, 3, 2.15]),
        # CL1 pipe 40 mm below tray (req 150)
        E("T2", "cable_tray", [60, 0, 2.5], [70, 0.3, 2.6]),
        E("P3", "pipe", [60, 0.1, 2.36], [70, 0.2, 2.46]),
        # CL2 duct 30 mm below beam (req 50)
        E("BEAM2", "structure", [80, 0, 2.7], [90, 0.3, 3.1]),
        E("D3", "duct", [80, -0.1, 2.37], [90, 0.4, 2.67]),
        # CL3 pipe-pipe 10 mm side gap (req 25)
        E("P4", "pipe", [100, 0, 2.5], [110, 0.1, 2.6], "CW"),
        E("P5", "pipe", [100, 0.11, 2.5], [110, 0.21, 2.6], "HW"),
    ]


EXPECTED = {("BEAM1", "D1"): "hard", ("P1", "D2"): "hard", ("T1", "P2"): "hard",
            ("T2", "P3"): "clearance", ("BEAM2", "D3"): "clearance", ("P4", "P5"): "clearance"}


def test_all_planted_clashes_found():
    res = clash.detect_clashes(planted_model())
    found = {(c["a"], c["b"]): c["type"] for c in res["clashes"]}
    assert found == EXPECTED
    assert res["n_hard"] == 3 and res["n_clearance"] == 3 and res["verdict"] == "FAIL"


def test_clearance_gaps_and_suggestions():
    res = {(c["a"], c["b"]): c for c in clash.detect_clashes(planted_model())["clashes"]}
    c1 = res[("T2", "P3")]
    assert abs(c1["gap_mm"] - 40.0) < 1e-6 and c1["required_clearance_mm"] == 150
    # hand check: lower P3 by 150 - 40 = 110 mm
    assert c1["suggestion"]["move_element"] == "P3"
    assert c1["suggestion"]["action"] == "lower" and abs(c1["suggestion"]["by_mm"] - 110) < 0.2
    c2 = res[("BEAM2", "D3")]
    assert abs(c2["gap_mm"] - 30.0) < 1e-6
    assert c2["suggestion"] == {"move_element": "D3", "action": "lower", "by_mm": 20.0}
    c3 = res[("P4", "P5")]
    assert abs(c3["gap_mm"] - 10.0) < 1e-6 and abs(c3["suggestion"]["by_mm"] - 15.0) < 0.2


def test_hard_clash_exact_volume():
    # hand check: D1 x BEAM1 overlap 0.6 x 0.3 x 0.30 = 0.054 m3
    els = planted_model()
    assert abs(clash.exact_hard_clash(els[0], els[1]) - 0.054) < 1e-9


def test_clean_model_from_bim_routes():
    specs = [
        {"system": "SA", "kind": "duct", "size_mm": [600, 300], "elevation_m": 2.8,
         "path_m": [[0, 0], [10, 0]]},
        {"system": "CW", "kind": "pipe", "size_mm": 50, "elevation_m": 2.3,
         "path_m": [[0, 1], [10, 1]], "parallel_runs": 2, "spacing_m": 0.3},
        {"system": "EL", "kind": "cable_tray", "size_mm": [300, 100], "elevation_m": 2.0,
         "path_m": [[0, 3], [10, 3]]}]
    els = []
    for s in specs:
        els += bim.route_system(s)[0]
    res = clash.detect_clashes(els)
    assert res["clashes"] == [] and res["verdict"] == "PASS"


def test_routed_crossing_is_hard():
    a = bim.route_system({"system": "SA", "kind": "duct", "size_mm": [600, 300], "elevation_m": 2.8,
                          "path_m": [[0, 0], [10, 0]]})[0]
    b = bim.route_system({"system": "CW", "kind": "pipe", "size_mm": 100, "elevation_m": 2.8,
                          "path_m": [[5, -3], [5, 3]]})[0]
    res = clash.detect_clashes(a + b)
    assert res["n_hard"] == 1


def test_missing_clearance_rule_is_required_input():
    els = [E("S1", "sprinkler", [0, 0, 2.9], [0.05, 0.05, 2.95]),
           E("P9", "pipe", [0, 0.06, 2.9], [5, 0.16, 3.0])]
    res = clash.detect_clashes(els)
    assert res["required_inputs"] and res["verdict"] == "CHECK"


def test_cli_outputs(tmp_path):
    p = tmp_path / "elements.json"
    p.write_text(json.dumps({"elements": planted_model()}))
    subprocess.run([sys.executable, str(ROOT / "engine/clash.py"), "detect", "--input", str(p),
                    "--out", str(tmp_path / "o")], check=True, cwd="/")
    o = tmp_path / "o"
    for f in ("clashes.json", "clashes.csv", "coordination_report.pdf", "snapshots/C001.png"):
        assert (o / f).exists(), f
    assert "DRAFT" in (o / "clashes.csv").read_text()
    assert json.loads((o / "clashes.json").read_text())["assumptions"]
