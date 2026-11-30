"""Tests for engine/blueprint.py. Worked examples are hand-checked geometry (unverified, no textbook)."""
import json
import subprocess
import sys
from pathlib import Path

from engine import blueprint as bpm
from engine.common import DRAFT_STAMP

ROOT = Path(__file__).resolve().parents[1]


def test_sample_hotel_floor_valid_and_geometry():
    # Hand check (unverified): 6 rooms x 4.0 m = 24.0 m long; 2 x 7.5 + 1.8 = 16.8 m deep
    bp = bpm.sample_hotel_floor()
    rep = bpm.validate_blueprint(bp)
    assert rep["valid"], rep["errors"]
    assert len(bp["rooms"]) == 12
    assert bp["dimensions"][0]["value_m"] == 24.0
    assert bp["walls"][1]["end_m"] == [24.0, 16.8]
    # doors were extracted with medium confidence -> flagged uncertain
    assert len(rep["uncertain_items"]) == 12
    assert rep["stamp"] == DRAFT_STAMP


def test_sample_custom_room_count():
    # Hand check (unverified): 4 rooms/side -> 5 grids, 3 partitions/side -> 4 ext + 2 corr + 6 = 12 walls
    bp = bpm.sample_hotel_floor(n_rooms_per_side=4)
    assert len(bp["grids"]) == 5
    assert len(bp["walls"]) == 12


def test_validator_catches_errors():
    bp = bpm.sample_hotel_floor()
    del bp["walls"][0]["source_sheet"]
    bp["walls"][1]["confidence"] = "maybe"
    bp["openings"][0]["wall_id"] = "NOPE"
    bp["walls"][2]["level"] = "Level 9"
    del bp["assumptions"]
    rep = bpm.validate_blueprint(bp)
    assert not rep["valid"]
    text = " ".join(rep["errors"])
    for frag in ("source_sheet", "confidence must be", "NOPE", "Level 9", "assumptions"):
        assert frag in text


def test_uncertain_free_text_and_low():
    bp = bpm.sample_hotel_floor()
    bp["uncertain"] = ["grid 3 dimension illegible"]
    bp["walls"][0]["confidence"] = "low"
    rep = bpm.validate_blueprint(bp)
    assert "grid 3 dimension illegible" in rep["uncertain_items"]
    assert any("confidence low" in u for u in rep["uncertain_items"])


def test_plan_png_and_rasterise(tmp_path):
    import fitz
    bp = bpm.sample_hotel_floor()
    png = bpm.plan_png(bp, tmp_path / "plan.png")
    assert png.stat().st_size > 1000
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), "Sheet A-101")
    doc.save(str(tmp_path / "s.pdf"))
    out = bpm.rasterise_pdf(tmp_path / "s.pdf", tmp_path / "r", dpi=72)
    assert len(out) == 1 and out[0].exists()


def test_cli_sample_and_validate(tmp_path):
    py = sys.executable
    subprocess.run([py, str(ROOT / "engine/blueprint.py"), "sample", "--out", str(tmp_path)],
                   check=True, cwd="/")
    bpj = tmp_path / "sample_blueprint.json"
    assert (tmp_path / "sample_plan.png").exists()
    r = subprocess.run([py, str(ROOT / "engine/blueprint.py"), "validate", "--input", str(bpj),
                        "--out", str(tmp_path)], cwd="/")
    assert r.returncode == 0
    rep = json.loads((tmp_path / "blueprint_validation.json").read_text())
    assert rep["assumptions"] and rep["stamp"] == DRAFT_STAMP
