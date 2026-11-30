import math
import json
import pytest
from engine import quantities as q


def test_bar_mass_table_values():
    # Standard rebar mass table (0.00617 d^2): H12 = 0.888 kg/m, H16 = 1.579 kg/m
    assert q.bar_mass_kg_per_m(12) == pytest.approx(0.888, abs=1e-3)
    assert q.bar_mass_kg_per_m(16) == pytest.approx(1.579, abs=1e-3)


def test_shape_codes_hand_check():
    # unverified: hand-check of BS 8666 simple-shape formulas
    assert q.cut_length_mm("00", 12, 3000) == 3000
    assert q.cut_length_mm("11", 12, 500, 300) == pytest.approx(500 + 300 - 12 - 12)
    assert q.cut_length_mm("21", 10, 300, 1000, 300) == pytest.approx(1600 - 20 - 20)
    with pytest.raises(ValueError):
        q.cut_length_mm("99", 12, 1)


def test_bbs_totals_and_xlsx(tmp_path):
    # unverified hand-check: 10 x H12 straight 6 m = 60 m x 0.888 = 53.3 kg
    res = q.bar_bending_schedule([{"mark": "01", "member": "B1", "d_mm": 12, "shape_code": "00",
                                   "A_mm": 6000, "n_members": 2, "n_bars": 5}])
    assert res.outputs["total_mass_kg"] == pytest.approx(53.3, abs=0.05)
    p = q.write_bbs_xlsx(res, tmp_path / "bbs.xlsx")
    from openpyxl import load_workbook
    wb = load_workbook(p)
    assert "Assumptions" in wb.sheetnames and wb["BBS"]["A1"].value == q.DRAFT_STAMP


def test_takeoff_slab_and_beam():
    # unverified hand-check: slab 5x4x0.2 = 4 m3, soffit 20 m2; beam 5x0.3x0.5 = 0.75 m3, fw 5x1.3 = 6.5 m2
    res = q.takeoff([
        {"id": "S1", "kind": "slab", "L_m": 5, "B_m": 4, "H_m": 0.2, "rebar_kg_per_m3": 100},
        {"id": "B1", "kind": "beam", "L_m": 5, "B_m": 0.3, "H_m": 0.5, "rebar_kg_per_m3": 150},
        {"id": "W1", "kind": "blockwork", "L_m": 10, "H_m": 3, "openings_m2": 2},
        {"id": "E1", "kind": "excavation", "L_m": 2, "B_m": 2, "D_m": 1, "bulking": 0.25}])
    o = res.outputs
    assert o["concrete_m3"] == pytest.approx(4.75)
    assert o["formwork_m2"] == pytest.approx(26.5)
    assert o["rebar_kg"] == pytest.approx(512.5)
    assert o["blockwork_m2"] == pytest.approx(28)
    assert o["excavation_m3"] == pytest.approx(5)
    assert not res.required_inputs


def test_takeoff_missing_inputs_flagged(tmp_path):
    res = q.takeoff([{"id": "C1", "kind": "column", "L_m": 0.3, "B_m": 0.3, "H_m": 3},
                     {"id": "E1", "kind": "excavation", "L_m": 1, "B_m": 1, "D_m": 1}])
    assert res.verdict == "CHECK" and len(res.required_inputs) == 2
    rows = q.takeoff_to_boq_rows(res.outputs)
    p = q.write_boq_xlsx(rows, tmp_path / "b.xlsx", res.assumptions)
    assert q.read_boq_xlsx(p)[0]["code"] == "CON-C30"


def _make_ifc(path):
    import ifcopenshell
    import ifcopenshell.guid as g
    f = ifcopenshell.file(schema="IFC4")
    wall = f.create_entity("IfcWall", GlobalId=g.new(), Name="W1")
    wall2 = f.create_entity("IfcWall", GlobalId=g.new(), Name="W2")
    qs = f.create_entity("IfcElementQuantity", GlobalId=g.new(), Name="Qto_WallBaseQuantities",
                         Quantities=[f.create_entity("IfcQuantityVolume", Name="NetVolume", VolumeValue=2.5),
                                     f.create_entity("IfcQuantityLength", Name="Length", LengthValue=10.0)])
    f.create_entity("IfcRelDefinesByProperties", GlobalId=g.new(), RelatedObjects=[wall],
                    RelatingPropertyDefinition=qs)
    f.create_entity("IfcPipeSegment", GlobalId=g.new(), Name="P1")
    f.write(str(path))
    return path


def test_ifc_quantities(tmp_path):
    p = _make_ifc(tmp_path / "m.ifc")
    res = q.ifc_quantities(p)
    g = res.outputs["groups"]
    assert g["IfcWall"]["count"] == 2 and g["IfcWall"]["volume_m3"] == pytest.approx(2.5)
    assert any("without quantity" in r for r in res.required_inputs)
    rows = q.ifc_boq_rows(g)
    assert {r["unit"] for r in rows} == {"m3", "nr"}


def test_ifc_missing_file(tmp_path):
    assert q.ifc_quantities(tmp_path / "none.ifc").required_inputs


def test_cli_bbs(tmp_path):
    inp = tmp_path / "in.json"
    inp.write_text(json.dumps({"bars": [{"mark": "1", "member": "S", "d_mm": 10, "shape_code": "00",
                                         "A_mm": 1000}]}))
    q.main(["bbs", "--input", str(inp), "--out", str(tmp_path / "o")])
    assert (tmp_path / "o" / "bbs.xlsx").exists()


def test_ground_slab_and_rebar_from_bbs(tmp_path):
    # unverified hand-check: ground slab 10x8x0.15 = 12 m3, edge forms 2(10+8)x0.15 = 5.4 m2, area 80 m2
    bbs = q.bar_bending_schedule([
        {"mark": "01", "member": "GS1", "d_mm": 12, "shape_code": "00", "A_mm": 6000, "n_bars": 10},
        {"mark": "02", "member": "B1", "d_mm": 16, "shape_code": "00", "A_mm": 4000, "n_bars": 4}])
    path = q.write_bbs_xlsx(bbs, tmp_path / "bbs.xlsx")
    m_gs = 0.00617 * 144 * 6 * 10
    assert q.bbs_mass_kg(path, ["GS1"]) == pytest.approx(round(m_gs, 2), abs=0.01)
    res = q.takeoff([{"id": "GS1", "kind": "slab_on_grade", "L_m": 10, "B_m": 8, "H_m": 0.15,
                      "rebar_bbs": str(path), "bbs_members": ["GS1"]}])
    o = res.outputs
    assert o["concrete_m3"] == pytest.approx(12) and o["formwork_m2"] == pytest.approx(5.4)
    assert o["ground_slab_m2"] == pytest.approx(80) and o["rebar_kg"] == pytest.approx(m_gs, abs=0.01)
    assert not res.required_inputs and res.verdict == "INFO"
    res2 = q.takeoff([{"id": "GS1", "kind": "ground_slab", "L_m": 10, "B_m": 8, "H_m": 0.15}],
                     rebar_bbs=str(path))
    assert res2.outputs["rebar_kg"] == pytest.approx(bbs.outputs["total_mass_kg"], abs=0.01)
    assert not res2.required_inputs
    assert any(r["code"] == "GSL-DPM" for r in q.takeoff_to_boq_rows(o))


def test_closed_link_shape_51_geometry():
    # geometric hand-check: H10 link 300x500 outside, r = 20, hooks 2 x 100 mm, 135-deg end bends
    # straight = 2(300+500) - 8(20+10) = 1360; arcs = 540/360 x 2 pi x 25 = 235.62; + 200
    L = q.cut_length_mm("51", 10, 300, 500, r_mm=20, hook_mm=100)
    assert L == pytest.approx(1360 + 1.5 * 2 * math.pi * 25 + 200)
    with pytest.raises(ValueError):
        q.cut_length_mm("51", 10, 300, 500)
    res = q.bar_bending_schedule([{"mark": "L1", "member": "C1", "d_mm": 10, "shape_code": "51",
                                   "A_mm": 300, "B_mm": 500}])
    assert any("hook_mm" in r for r in res.required_inputs)


def test_bbs_min_clear_spacing_check():
    # typical rule max(d, agg + 5, 20): H25 at 45 c/c -> clear 20 < max(25, 25, 20) = 25 -> FAIL
    res = q.bar_bending_schedule([
        {"mark": "A", "member": "B1", "d_mm": 25, "shape_code": "00", "A_mm": 3000, "spacing_mm": 45},
        {"mark": "B", "member": "B1", "d_mm": 12, "shape_code": "00", "A_mm": 3000, "clear_spacing_mm": 50}],
        agg_mm=20)
    a, b = res.checks
    assert a.demand == 25 and a.capacity == 20 and a.verdict == "FAIL"
    assert b.verdict == "PASS" and "clause to be verified" in a.clause
    r2 = q.bar_bending_schedule([{"mark": "A", "member": "B1", "d_mm": 25, "shape_code": "00",
                                  "A_mm": 3000, "spacing_mm": 80}])
    assert any("agg_mm" in x for x in r2.required_inputs)
