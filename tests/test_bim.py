"""Tests for engine/bim.py. Expected values are hand-checked geometry (unverified, no textbook)."""
import json
import subprocess
import sys
from pathlib import Path

import ifcopenshell
import ifcopenshell.util.element as ue

from engine import bim
from engine.blueprint import sample_hotel_floor
from engine.common import DRAFT_STAMP

ROOT = Path(__file__).resolve().parents[1]


def test_route_l_shaped_duct_box_extents():
    # Hand check (unverified): 600x300 duct, centre 2.8 m; path (0,0)->(10,5) -> corner at (10,0)
    els, req = bim.route_system({"system": "SA", "kind": "duct", "size_mm": [600, 300],
                                 "elevation_m": 2.8, "path_m": [[0, 0], [10, 5]]})
    assert req == [] and len(els) == 2
    assert els[0]["min_m"] == [0, -0.3, 2.65] and els[0]["max_m"] == [10, 0.3, 2.95]
    assert els[1]["min_m"] == [9.7, 0, 2.65] and els[1]["max_m"] == [10.3, 5, 2.95]


def test_parallel_pipe_runs_spacing():
    # Hand check (unverified): 3 runs at 0.3 m spacing about y=2 -> centres 1.7, 2.0, 2.3
    els, _ = bim.route_system({"system": "CW", "kind": "pipe", "size_mm": 50, "elevation_m": 2.5,
                               "path_m": [[0, 2], [6, 2]], "parallel_runs": 3, "spacing_m": 0.3})
    centres = sorted(round((e["min_m"][1] + e["max_m"][1]) / 2, 3) for e in els)
    assert centres == [1.7, 2.0, 2.3]


def test_sprinkler_grid_count():
    # Hand check (unverified): 9 m x 6 m area at 3 m spacing -> 3 x 2 = 6 heads
    els, _ = bim.route_system({"system": "SPK", "kind": "sprinkler", "area_m": [[0, 0], [9, 6]],
                               "spacing_m": 3.0, "elevation_m": 3.0})
    assert len(els) == 6 and all(e["ifc_class"] == "IfcFlowTerminal" for e in els)


def test_missing_inputs_reported():
    els, req = bim.route_system({"system": "X", "kind": "pipe", "path_m": [[0, 0], [1, 0]],
                                 "parallel_runs": 2})
    assert els == []
    assert any("elevation_m" in r for r in req)
    assert any("size_mm" in r for r in req)
    assert any("spacing_m" in r for r in req)
    _, req2 = bim.route_system({"system": "Y", "kind": "chute"})
    assert req2


def test_build_ifc_full(tmp_path):
    bp = sample_hotel_floor(n_rooms_per_side=2)
    bp["columns"] = [{"id": "C1", "at_m": [0, 0], "size_mm": [300], "level": "Level 1",
                      "height_m": 3.2, "source_sheet": "A-101", "confidence": "high"}]
    bp["beams"] = [{"id": "B1", "start_m": [0, 0], "end_m": [8, 0], "size_mm": [300, 500],
                    "level": "Level 1", "source_sheet": "A-101", "confidence": "high"}]
    spec = {"project": "T", "blueprint": bp, "systems": [
        {"system": "SA-1", "kind": "duct", "size_mm": [400, 250], "elevation_m": 2.7,
         "path_m": [[0, 8.4], [8, 8.4]]},
        {"system": "CW-1", "kind": "pipe", "size_mm": 32, "elevation_m": 2.4,
         "path_m": [[0, 8.0], [8, 8.0]]},
        {"system": "EL-1", "kind": "cable_tray", "size_mm": [300, 100], "elevation_m": 2.2,
         "path_m": [[0, 9.0], [8, 9.0]]},
        {"system": "SPK-1", "kind": "sprinkler", "area_m": [[0, 0], [8, 7.5]],
         "spacing_m": 3.0, "elevation_m": 3.0}]}
    s = bim.build_model(spec, tmp_path)
    assert s["required_inputs"] == []
    f = ifcopenshell.open(str(tmp_path / "model.ifc"))
    assert f.schema == "IFC4"
    for cls in ("IfcSite", "IfcBuilding", "IfcBuildingStorey", "IfcWall", "IfcSlab", "IfcColumn",
                "IfcBeam", "IfcDuctSegment", "IfcPipeSegment", "IfcCableCarrierSegment",
                "IfcFlowTerminal"):
        assert f.by_type(cls), cls
    assert len(f.by_type("IfcDistributionSystem")) == 4
    pj = ue.get_psets(f.by_type("IfcProject")[0])["Toolkit_Draft"]
    assert pj["Stamp"] == DRAFT_STAMP and "Assumptions" in pj
    duct = f.by_type("IfcDuctSegment")[0]
    ps = ue.get_psets(duct)["Toolkit_MEP"]
    assert ps["system"] == "SA-1" and ps["elevation"] == 2.7 and json.loads(ps["size_mm"]) == [400, 250]
    # beam soffit = 3.2 - 0.5 = 2.7 m (hand check)
    beam = [e for e in json.loads((tmp_path / "elements.json").read_text())["elements"]
            if e["id"] == "B1"][0]
    assert beam["min_m"][2] == 2.7 and beam["max_m"][2] == 3.2


def test_cli_build(tmp_path):
    spec = {"systems": [{"system": "SA", "kind": "duct", "size_mm": [300, 200], "elevation_m": 2.6,
                         "path_m": [[0, 0], [5, 0]]}]}
    p = tmp_path / "in.json"
    p.write_text(json.dumps(spec))
    subprocess.run([sys.executable, str(ROOT / "engine/bim.py"), "build", "--input", str(p),
                    "--out", str(tmp_path / "o")], check=True, cwd="/")
    assert (tmp_path / "o/model.ifc").exists() and (tmp_path / "o/elements.json").exists()
