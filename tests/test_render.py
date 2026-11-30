"""Render engine: IFC -> GLB export (fast) and one tiny Blender still (skipped without Blender)."""
import json

import pytest
import trimesh

from engine import bim, render
from test_bim import sample_hotel_floor


def _model(tmp_path):
    spec = {"project": "R", "blueprint": sample_hotel_floor(n_rooms_per_side=2), "systems": [
        {"system": "supply_air", "kind": "duct", "size_mm": [400, 250], "elevation_m": 2.7,
         "path_m": [[0, 8.4], [8, 8.4]]}]}
    bim.build_model(spec, tmp_path)
    return tmp_path / "model.ifc"


def test_export_glb_has_all_elements_and_stamp(tmp_path):
    glb = render.export_glb(_model(tmp_path), tmp_path / "r")
    scene = trimesh.load(glb)
    assert len(scene.geometry) >= 9  # walls + slab + duct
    meta = json.loads((tmp_path / "r" / "model_meta.json").read_text())
    assert "DRAFT" in meta["stamp"] and meta["assumptions"]


def test_palette_hex_conversion():
    assert render._hex_rgba("#EDE1CD")[:3] == pytest.approx([237 / 255, 225 / 255, 205 / 255])


@pytest.mark.skipif(not render.BLENDER.exists(), reason="Blender not installed")
def test_blender_still(tmp_path):
    pngs = render.render_stills({"ifc": str(_model(tmp_path)), "views": ["eye_3q"], "samples": 4,
                                 "resolution": [320, 180], "label": "t"}, tmp_path / "out")
    assert pngs[0].exists() and pngs[0].with_name("t_eye_3q_day_raw.png").exists()
    assert "Assumptions" in (tmp_path / "out" / "render_assumptions.md").read_text()
