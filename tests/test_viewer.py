"""mep-viewer: self-contained HTML from a small building_model.json fixture + Blender --preview MP4."""
import json
import re

import pytest

from engine import render, viewer


def sample_building_model() -> dict:
    """2-storey fixture following docs/specs/building_model_schema.md (one unit, stair, shaft)."""
    lv = [{"id": "L1", "name": "Level 1", "elevation_m": 0.0, "height_m": 3.1},
          {"id": "L2", "name": "Level 2", "elevation_m": 3.1, "height_m": 3.1}]
    walls, spaces, segs, devs, fix = [], [], [], [], []
    for L in ("L1", "L2"):
        z = 0.0 if L == "L1" else 3.1
        for k, (a, b) in enumerate([([0, 0], [12, 0]), ([12, 0], [12, 8]), ([12, 8], [0, 8]), ([0, 8], [0, 0]),
                                    ([6, 0], [6, 8])]):
            walls.append({"id": f"{L}-W{k + 1}", "level": L, "start_m": a, "end_m": b, "thickness_mm": 200,
                          "height_m": 3.1, "fire_rating_h": 1 if k == 4 else 0})
        spaces.append({"id": f"{L}-U1-BED1", "level": L, "unit": "U1", "type": "bedroom",
                       "polygon_m": [[0, 0], [6, 0], [6, 4], [0, 4]], "area_m2": 24.0})
        fix.append({"id": f"{L}-U1-WC", "level": L, "space": f"{L}-U1-BATH", "type": "wc", "at_m": [8, 6],
                    "dfu": 4, "wsfu_cold": 2.5, "wsfu_hot": 0})
        devs += [{"id": f"{L}-U1-SD1", "level": L, "space": f"{L}-U1-BED1", "type": "smoke_detector",
                  "system": "fire_alarm", "at_m": [3, 2, z + 2.9], "props": {"coverage_m2": 20}},
                 {"id": f"{L}-U1-SP1", "level": L, "space": f"{L}-U1-BED1", "type": "sprinkler",
                  "system": "sprinkler", "at_m": [3, 2.5, z + 2.95]},
                 {"id": f"{L}-U1-RC1", "level": L, "type": "receptacle", "at_m": [1, 0.2]}]
        segs += [
            {"id": f"CW-R1-{L}", "system": "cold_water", "kind": "pipe", "role": "riser", "start_m": [10.5, 7.5, z],
             "end_m": [10.5, 7.5, z + 3.1], "size_mm": 50, "from": "RISER-CW", "to": f"CW-B1-{L}", "level": L},
            {"id": f"CW-B1-{L}", "system": "cold_water", "kind": "pipe", "role": "branch",
             "start_m": [10.5, 7.5, z + 2.6], "end_m": [8, 6, z + 2.6], "size_mm": 20,
             "from": f"CW-R1-{L}", "to": f"{L}-U1-WC", "level": L},
            {"id": f"DR-R1-{L}", "system": "drainage", "kind": "pipe", "role": "riser", "start_m": [10.8, 7.5, z],
             "end_m": [10.8, 7.5, z + 3.1], "size_mm": 100, "from": "RISER-DR", "to": "RISER-DR", "level": L},
            {"id": f"DR-B1-{L}", "system": "drainage", "kind": "pipe", "role": "branch", "start_m": [8, 6, z + 0.1],
             "end_m": [10.8, 7.5, z + 0.05], "size_mm": 100, "slope_pct": 2.0, "from": f"{L}-U1-WC",
             "to": f"DR-R1-{L}", "level": L},
            {"id": f"SA-M1-{L}", "system": "supply_air", "kind": "duct", "role": "main",
             "start_m": [1, 6, z + 2.7], "end_m": [11, 6, z + 2.7], "size_mm": [400, 250],
             "from": "AHU-1", "to": f"{L}-REG1", "level": L},
            {"id": f"SP-B1-{L}", "system": "sprinkler", "kind": "pipe", "role": "branch",
             "start_m": [3, 2.5, z + 2.9], "end_m": [10, 7, z + 2.9], "size_mm": 25,
             "from": f"{L}-U1-SP1", "to": "RISER-SP", "level": L},
            {"id": f"EL-T1-{L}", "system": "electrical", "kind": "cable_tray", "role": "main",
             "start_m": [1, 7, z + 2.8], "end_m": [11, 7, z + 2.8], "size_mm": 300,
             "from": "PANEL-1", "to": f"{L}-U1-RC1", "level": L},
            {"id": f"FA-C1-{L}", "system": "fire_alarm", "kind": "conduit", "role": "branch",
             "start_m": [3, 2, z + 2.9], "end_m": [11, 7.5, z + 2.9], "size_mm": 20,
             "from": f"{L}-U1-SD1", "to": "FACP", "level": L}]
    return {"stamp": "DRAFT — test fixture", "project": "TEST_viewer",
            "brief": {"use": "residential", "storeys": 2, "units_per_floor": 1, "code_family": "US",
                      "jurisdiction": "US_generic", "floor_to_floor_m": 3.1},
            "assumptions": ["Fixture model for tests only."], "required_inputs": [],
            "levels": lv, "spaces": spaces, "walls": walls,
            "doors": [{"id": "D1", "level": "L1", "wall": "L1-W1", "at_m": [2, 0], "width_mm": 900, "swing": "in",
                       "from_space": "OUT", "to_space": "L1-U1-BED1", "exit": True}],
            "windows": [{"id": "WI1", "level": "L1", "space": "L1-U1-BED1", "at_m": [0, 2], "width_mm": 1200,
                         "height_mm": 1200, "sill_mm": 900, "openable_area_m2": 0.6, "egress": True}],
            "cores": [{"id": "STAIR1", "type": "stair", "polygon_m": [[9, 0.5], [11.5, 0.5], [11.5, 4], [9, 4]],
                       "levels": ["L1", "L2"], "enclosure_rating_h": 2},
                      {"id": "SHAFT1", "type": "shaft", "polygon_m": [[10.2, 7.2], [11.2, 7.2], [11.2, 7.9], [10.2, 7.9]],
                       "levels": ["L1", "L2"], "enclosure_rating_h": 1}],
            "fixtures": fix, "devices": devs, "segments": segs, "connections": [], "counts": {}}


CHECKS = {"stamp": "DRAFT", "clashes": 1, "checks": [
    {"id": "SD-COV", "check": "Every bedroom has a smoke detector", "passed": True, "measured": 2, "limit": 2,
     "clause": "clause to be verified", "verified": False},
    {"id": "SPR-COV", "check": "Sprinkler coverage per head", "status": "PASS", "measured": 12.0, "limit": 18.6,
     "unit": "m²", "clause": "clause to be verified"},
    {"id": "TRAP-ARM", "check": "Trap arm length", "passed": False, "measured": 3.2, "limit": 1.8, "unit": "m",
     "clause": "clause to be verified", "fix": "Add a vent near the WC", "elements": ["DR-B1-L1"]}]}


def _write(tmp_path):
    mp = tmp_path / "building_model.json"
    mp.write_text(json.dumps(sample_building_model()))
    cp = tmp_path / "code_check.json"
    cp.write_text(json.dumps(CHECKS))
    return mp, cp


def test_scene_has_every_element_with_level_and_group():
    scene = viewer.build_scene(sample_building_model())
    ids = {e["id"] for e in scene["elements"]}
    m = sample_building_model()
    for key in ("walls", "fixtures", "devices", "segments"):
        assert all(x["id"] in ids for x in m[key]), key
    assert "SLAB-L1" in ids and "SLAB-ROOF" in ids and "STAIR1@L2" in ids
    cats = {c["key"]: c for c in scene["cats"]}
    assert cats["cold_water"]["total"] == 4 and cats["cold_water"]["colour"] == render.MEP_COLOURS["cold_water"]
    # structure is assembled first, systems afterwards
    assert scene["groups"][0]["cat"] == "structure"
    assert [g["g"] for g in scene["elements"]] == sorted(g["g"] for g in scene["elements"])


def test_html_self_contained_with_counter_toggles_checks_and_draft(tmp_path):
    mp, cp = _write(tmp_path)
    out = viewer.write_html(mp, tmp_path / "viewer", cp)
    page = out.read_text(encoding="utf-8")
    assert viewer.MODEL_STAMP in page and "DRAFT" in page
    assert 'id="counter"' in page and "/ <span id=\"grand-total\">" in page
    for sys_key in ("cold_water", "drainage", "supply_air", "sprinkler", "electrical", "fire_alarm", "structure"):
        assert f'class="sys-toggle" data-cat="{sys_key}"' in page
    assert "2/3 checks passed · 1 clashes" in page and "✓" in page and "✗" in page
    assert "Trap arm length" in page and "clause to be verified" in page
    assert f"three@{viewer.THREE_VERSION}" in page and "offline" in page.lower()
    for feature in ('id="assemble"', 'id="explode"', 'id="section"', 'id="props"'):
        assert feature in page
    data = re.search(r'<script type="application/json" id="model-data">(.*?)</script>', page, re.S).group(1)
    parsed = json.loads(data)
    assert len(parsed["elements"]) > 40 and parsed["checks"]["clashes"] == 1
    readme = (tmp_path / "viewer" / "viewer_readme.md").read_text()
    assert "## Assumptions" in readme and "DRAFT" in readme


def test_html_without_checks_and_translated(tmp_path):
    mp, _ = _write(tmp_path)
    page = viewer.write_html(mp, tmp_path / "v", None, lang="nl").read_text(encoding="utf-8")
    assert "Geen codecontrole geladen" in page and "Koud water" in page and viewer.MODEL_STAMP in page


@pytest.mark.skipif(not viewer.BLENDER.exists(), reason="Blender not installed")
def test_video_preview_mp4(tmp_path):
    mp, _ = _write(tmp_path)
    outs = viewer.render_video(mp, tmp_path / "video", fmt="landscape", preview=True, timeout_s=85)
    assert len(outs) == 1 and outs[0].suffix == ".mp4" and outs[0].stat().st_size > 1000
    assert "## Assumptions" in (tmp_path / "video" / "viewer_readme.md").read_text()
