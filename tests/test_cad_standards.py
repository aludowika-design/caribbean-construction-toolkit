"""Tests for data/cad_standards.csv, engine/cad_standards.py and engine/drawing_foundation.py.
Standards values are 'typical value - confirm' (office conventions); the tests check structure, not code compliance.
DRAFT - must be reviewed and sealed by a licensed professional engineer before construction."""
import json

import ezdxf
import openpyxl
import pytest

from engine import cad_standards as cs
from engine import drawing_foundation as df

PARAMS = {
    "project": {"name": "TEST", "title": "FOUNDATION PLAN", "drawing_no": "T-1", "sheet": "A3", "scale": 100},
    "grid": {"x_mm": [0, 4000, 8000], "y_mm": [0, 5000], "x_labels": ["1", "2", "3"], "y_labels": ["A", "B"]},
    "footing_types": {"F1": {"L_mm": 1850, "B_mm": 1850, "h_mm": 500, "reinf": "H16@200 B.W."}},
    "footings": [{"mark": "F1", "at": f"{y}{x}"} for y in "AB" for x in "123"],
    "column_mm": [300, 300], "grade_beam_width_mm": 250, "notes": ["n"], "assumptions": ["a"],
}


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    d = tmp_path_factory.mktemp("cad")
    doc, info = df.build_plan(PARAMS)
    dxf = d / "plan.dxf"
    doc.saveas(dxf)
    return dxf, d


def test_csv_loads_and_prefixes_valid():
    std = cs.load()
    assert cs.validate(std) == []
    assert {cs.layer_prefix(n) for n in std.layers} == cs.VALID_PREFIXES
    for n in ("S-FOOT", "S-GRID", "S-COLS", "A-WALL", "A-ANNO-DIMS", "X-TITLE", "X-DRAFT"):
        assert n in std.layers
    assert std.text_styles and std.dim_styles and {"A1", "A3"} <= set(std.sheets)
    assert std.flagged()  # typical values are flagged


def test_bad_prefix_is_caught():
    std = cs.load()
    std.layers["Z-BAD"] = {**std.layers["S-FOOT"], "discipline": "Z"}
    assert any("Z-BAD" in p for p in cs.validate(std))


def test_document_has_layers_blocks_styles(built):
    dxf, _ = built
    doc = ezdxf.readfile(dxf)
    std = cs.load()
    assert {l.dxf.name for l in doc.layers} - cs.SKIP_LAYERS == std.layer_names()
    for b in ("TITLEBLOCK_A1", "TITLEBLOCK_A3", "FOOTING_PAD", "GRID_BUBBLE"):
        assert b in doc.blocks
    assert set(std.dim_styles) <= {d.dxf.name for d in doc.dimstyles}
    assert cs.audit_dxf(dxf)["layers_in_csv"]


def test_seal_box_empty_except_label(built):
    doc = ezdxf.readfile(built[0])
    ents = [e for e in doc.blocks.get("TITLEBLOCK_A3") if e.dxf.layer == cs.SEAL_LAYER]
    texts = [e.dxf.text for e in ents if e.dxftype() in ("TEXT", "MTEXT")]
    assert texts == [cs.SEAL_LABEL]
    assert sorted(e.dxftype() for e in ents) == ["LWPOLYLINE", "TEXT"]
    assert cs.audit_dxf(built[0])["seal_box_empty"]


def test_draft_stamp_and_titleblock_attribs(built):
    doc = ezdxf.readfile(built[0])
    msp = doc.modelspace()
    assert any(e.dxf.layer == cs.DRAFT_LAYER and cs.DRAFT_STAMP in e.dxf.text for e in msp.query("TEXT"))
    tb = next(e for e in msp.query("INSERT") if e.dxf.name.startswith("TITLEBLOCK_"))
    tags = {a.dxf.tag for a in tb.attribs}
    assert set(cs.TITLE_ATTRIBS) <= tags


def test_verify_and_schedule_rows(built):
    dxf, d = built
    res = df.verify(dxf, PARAMS)
    assert res["PASS"] and res["footing_refs"] == 6 and res["dimensions"] == 2 + 1 + 1 + 1
    out = d / "sched.xlsx"
    sched = df.write_schedule(dxf, PARAMS, out)
    assert sched["rows"] == len(PARAMS["footings"])
    wb = openpyxl.load_workbook(out)
    assert set(wb.sheetnames) == {"Footing schedule", "Footing list", "Assumptions"}
    assert wb["Footing schedule"]["A1"].value.startswith("DRAFT")
    qty = wb["Footing schedule"]["E4"].value
    assert qty == len(PARAMS["footings"])
    assert wb["Footing list"].max_row - 3 == len(PARAMS["footings"])


def test_legacy_dxf_not_overwritten():
    with pytest.raises(SystemExit):
        df._paths("DEMO_villa", None, "foundation_plan")
