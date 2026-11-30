"""Tests for engine/fived.py (5D data: alignment, cash flow, update, developer view).

DRAFT — must be reviewed and sealed by a licensed professional engineer before construction.
"""
import datetime as dt
import hashlib
import json
import shutil
from pathlib import Path

import pytest

from engine import fived

REQUIRED_TOP = ["stamp", "project", "generated", "currency", "assumptions", "judgement_log", "sources", "baseline",
                "current", "elements", "developer", "exceptions"]
REQUIRED_ACT = ["id", "wbs", "name", "trade", "start", "finish", "duration_d", "preds", "float_d", "critical", "level"]
REQUIRED_LINE = ["id", "element", "trade", "budget_usd", "activities", "sheets", "levels"]
REQUIRED_EL = ["id", "kind", "trade", "level", "box", "mesh", "material", "colour", "activity", "cost_line", "source",
               "remove_activity"]
KINDS = {"slab", "column", "beam", "wall", "core", "facade", "window", "roof", "foundation", "stair", "mep", "temp",
         "site"}
UPDATE = "It's now 30 June 2027. The roof steel arrived three weeks late and its price went up 10%."


def _hashes(root: Path) -> dict:
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file() and "5d" not in p.relative_to(root).parts}


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    proj = tmp_path_factory.mktemp("fived") / "DEMO_5D_test"
    fived.sample(proj, mep=False, run=False, quiet=True)
    before = _hashes(proj)
    data = fived.build(proj, quiet=True)
    after = _hashes(proj)
    base_copy = json.loads(json.dumps(data["baseline"]))
    upd = fived.update(proj, UPDATE, quiet=True)
    return {"proj": proj, "before": before, "after": after, "data": data, "baseline": base_copy, "upd": upd}


def test_cashflow_reconciles_to_cost_plan_total(demo):
    b = demo["baseline"]
    cf = b["cashflow"]
    assert abs(sum(r["spend_usd"] for r in cf) - b["total_usd"]) < 0.01
    assert cf[-1]["cum_usd"] == pytest.approx(b["total_usd"], abs=0.005)
    assert b["total_usd"] == pytest.approx(sum(c["budget_usd"] for c in b["cost_lines"]), abs=0.01)
    lines, _ = fived.read_cost_plan(demo["proj"] / "07_cost" / "DEMO_cost_plan.xlsx")
    assert b["total_usd"] == pytest.approx(sum(ln["budget_usd"] for ln in lines), abs=0.01)
    for c in b["cost_lines"]:
        assert sum(lk["share"] for lk in c["activities"]) == pytest.approx(1.0, abs=1e-9)


def test_month_end_cum_equals_sum_of_spend_and_spend_rule(demo):
    b = demo["baseline"]
    dates = fived._parse_dates(b["activities"])
    run = 0.0
    for r in b["cashflow"]:
        run += r["spend_usd"]
        assert r["cum_usd"] == pytest.approx(run, abs=0.011)
        y, m = int(r["month"][:4]), int(r["month"][5:7])
        assert fived.spend_at(b["cost_lines"], dates, fived.month_end(y, m)) == pytest.approx(r["cum_usd"], abs=0.01)


def test_every_element_linked_or_site_context(demo):
    d = demo["data"]
    acts = {a["id"] for a in d["baseline"]["activities"]}
    lines = {c["id"] for c in d["baseline"]["cost_lines"]}
    assert d["elements"]
    for e in d["elements"]:
        assert e["kind"] in KINDS
        if e.get("context"):
            assert e["trade"] == "site" and e["activity"] is None
            continue
        assert e["activity"] in acts, e["id"]
        assert e["cost_line"] in lines, e["id"]
        if e["kind"] == "temp":
            assert e["remove_activity"] in acts, e["id"]
    kinds = {e["kind"] for e in d["elements"]}
    assert {"foundation", "column", "slab", "core", "facade", "window", "roof", "temp", "site"} <= kinds
    ids = [e["id"] for e in d["elements"]]
    assert len(ids) == len(set(ids))


def test_inputs_untouched_by_build(demo):
    assert demo["before"] == demo["after"]
    assert any(k.startswith("07_cost") for k in demo["before"])
    out = demo["proj"] / "5d"
    for f in ("01-alignment.xlsx", "02-cash-flow.xlsx", "5d_data.json"):
        assert (out / f).exists()


def test_exceptions_and_outputs_carry_draft_and_assumptions(demo):
    from openpyxl import load_workbook
    d = demo["data"]
    types = {x["type"] for x in d["exceptions"]}
    assert {"priced_not_programmed", "programmed_not_priced", "drawn_not_in_either"} <= types
    for x in d["exceptions"]:
        assert x["proposed_mapping"] and x["value_usd"] >= 0
    for f in ("01-alignment.xlsx", "02-cash-flow.xlsx", "current-cost-plan.xlsx", "current-programme.xlsx",
              "current-cash-flow.xlsx"):
        wb = load_workbook(demo["proj"] / "5d" / f)
        assert "Assumptions" in wb.sheetnames
        for ws in wb.worksheets:
            assert ws["A1"].value == fived.DRAFT_STAMP
    wb = load_workbook(demo["proj"] / "5d" / "01-alignment.xlsx")
    assert "Exceptions" in wb.sheetnames
    wb = load_workbook(demo["proj"] / "5d" / "02-cash-flow.xlsx")
    assert "Judgement log" in wb.sheetnames and "Payments" in wb.sheetnames


def test_update_roof_steel_late_moves_completion_and_adds_price_plus_prelims(demo):
    b, cur = demo["baseline"], demo["upd"]["current"]
    assert cur["data_date"] == "2027-06-30"
    assert dt.date.fromisoformat(cur["completion"]) > dt.date.fromisoformat(b["completion"])
    shift = fived.wd_index(dt.date.fromisoformat(b["completion"]), dt.date.fromisoformat(cur["completion"]))
    assert shift == 15
    steel = next(c for c in b["cost_lines"] if c["category"] == "roof_steel")
    price = steel["budget_usd"] * 0.10
    bl = {c["id"]: c for c in b["cost_lines"]}
    time_rel = sum(c["budget_usd"] - bl[c["id"]]["budget_usd"] for c in cur["cost_lines"] if c["time_related"])
    prelims = next(c for c in cur["cost_lines"] if c["category"] == "prelims_time")
    base_pre = bl[prelims["id"]]
    hammock_wd = next(a for a in b["activities"] if a["id"] == base_pre["activities"][0]["id"])["duration_d"]
    assert prelims["budget_usd"] - base_pre["budget_usd"] == pytest.approx(base_pre["budget_usd"] / hammock_wd * 15,
                                                                            abs=0.01)
    assert time_rel > 0
    assert cur["total_usd"] - b["total_usd"] == pytest.approx(price + time_rel, abs=0.02)
    assert abs(sum(r["spend_usd"] for r in cur["cashflow"]) - cur["total_usd"]) < 0.01
    from openpyxl import load_workbook
    ws = load_workbook(demo["proj"] / "5d" / "current-cost-plan.xlsx")["Current cost plan"]
    assert str(ws["N5"].value).startswith("=") and str(ws["F5"].value).startswith("=")


def test_developer_irr_and_block(demo):
    assert fived.irr([-100, 110]) == pytest.approx(0.10, abs=1e-9)
    assert fived.irr([-100, 0, 121]) == pytest.approx(0.10, abs=1e-9)
    assert fived.irr([100, 50]) is None
    dev = fived.developer(demo["proj"], fived.DEMO_DEV, quiet=True)
    for k in ("land_usd", "hard_usd", "soft_usd", "finance_usd", "contingency_usd", "tdc_usd", "cost_to_complete_usd",
              "draws", "income", "profit_usd", "margin_pct", "irr_pct", "label"):
        assert k in dev
    assert dev["label"] == fived.DEV_LABEL
    assert dev["tdc_usd"] == pytest.approx(dev["land_usd"] + dev["hard_usd"] + dev["soft_usd"] + dev["finance_usd"]
                                           + dev["contingency_usd"], abs=0.05)
    assert dev["xcg"]["tdc"] == pytest.approx(dev["tdc_usd"] * fived.fx_rate(), abs=0.05)
    assert dev["cost_to_complete_usd"] < dev["tdc_usd"]


def test_json_validates_against_required_keys(demo):
    d = json.loads((demo["proj"] / "5d" / "5d_data.json").read_text())
    for k in REQUIRED_TOP:
        assert k in d
    assert d["stamp"] == fived.DRAFT_STAMP and d["currency"]["rate"] == fived.fx_rate()
    for blk in (d["baseline"], d["current"]):
        for k in ("activities", "cost_lines", "cashflow", "completion", "total_usd"):
            assert k in blk
        for a in blk["activities"]:
            assert all(k in a for k in REQUIRED_ACT), a["id"]
        for c in blk["cost_lines"]:
            assert all(k in c for k in REQUIRED_LINE), c["id"]
        for r in blk["cashflow"]:
            assert set(r) >= {"month", "spend_usd", "cum_usd"}
    for e in d["elements"][:500]:
        assert all(k in e for k in REQUIRED_EL)
        assert len(e["box"]["min"]) == 3 and all(a <= b for a, b in zip(e["box"]["min"], e["box"]["max"]))
    for j in d["judgement_log"]:
        assert {"id", "topic", "decision", "source"} <= set(j)
    for s in d["sources"]:
        assert s["kind"] in ("drawing", "cost_plan", "programme", "ifc", "site_plan")
    for x in d["exceptions"]:
        assert x["type"] in ("priced_not_programmed", "programmed_not_priced", "drawn_not_in_either")


def test_drafts_missing_programme_and_says_so(demo, tmp_path, capsys):
    p = tmp_path / "NOPROG"
    shutil.copytree(demo["proj"], p, ignore=shutil.ignore_patterns("5d", "08_schedule"))
    (p / "08_schedule").mkdir()
    d = fived.build(p)
    out = capsys.readouterr().out
    assert "no programme found" in out and "DRAFTED" in out
    assert (p / "5d" / "drafts" / "draft-programme.xlsx").exists()
    assert any("DRAFTED" in a for a in d["assumptions"])
    assert abs(sum(r["spend_usd"] for r in d["baseline"]["cashflow"]) - d["baseline"]["total_usd"]) < 0.01


def test_update_text_parser_and_mspdi(tmp_path):
    ev, _ = fived.parse_update_text(UPDATE, "t")
    kinds = {e["type"]: e for e in ev}
    assert kinds["data_date"]["date"] == "2027-06-30"
    assert kinds["delay"]["wd"] == 15 and "roof steel" in kinds["delay"]["what"].lower()
    assert kinds["price"]["pct"] == 10 and "roof steel" in kinds["price"]["what"].lower()
    xml = tmp_path / "p.xml"
    xml.write_text(
        '<?xml version="1.0"?><Project xmlns="http://schemas.microsoft.com/project"><StartDate>2027-01-04T08:00:00'
        '</StartDate><MinutesPerDay>480</MinutesPerDay><Tasks>'
        '<Task><UID>0</UID><Name>Proj</Name><Summary>1</Summary></Task>'
        '<Task><UID>1</UID><Name>Excavation</Name><Duration>PT80H0M0S</Duration></Task>'
        '<Task><UID>2</UID><Name>Foundations</Name><Duration>PT40H0M0S</Duration>'
        '<PredecessorLink><PredecessorUID>1</PredecessorUID><Type>1</Type></PredecessorLink></Task>'
        '</Tasks></Project>')
    acts, start, _ = fived.read_mspdi(xml)
    assert start == dt.date(2027, 1, 4) and [a["duration_d"] for a in acts] == [10, 5]
    run = fived.run_cpm(acts, start)
    assert run["completion"] == dt.date(2027, 1, 22)


def test_dutch_xcg_cost_plan_reads_base_column_in_usd(tmp_path):
    """Dutch cost plan (Omschrijving / Totaal laag-basis-hoog, bedragen in XCG) -> base column, USD."""
    import openpyxl
    from engine import fived
    from engine.common import fx_rate
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = "Raming"
    ws.append(["Raming directe kosten"]); ws.append(["Project X - bedragen in XCG - CONCEPT"]); ws.append([])
    ws.append(["Nr", "STABU-groep", "Omschrijving", "Hoeveelheid", "Eenheid", "Prijscode", "Prijs laag",
               "Prijs basis", "Prijs hoog", "Totaal laag", "Totaal basis", "Totaal hoog"])
    ws.append([1, "05 Bouwplaats", "Steiger", 900, "m2", "R05.01", 30, 45, 75, 27000, 40500, 67500])
    f = tmp_path / "Kostenraming.xlsx"; wb.save(f)
    assert fived._sniff_table(f) == "cost_plan"
    lines, notes = fived.read_cost_plan(f)
    assert len(lines) == 1
    assert abs(lines[0]["budget_usd"] - 40500 / fx_rate()) < 0.01
    assert any("XCG" in n for n in notes)


# ------------------------------------------------------------------ real-project robustness (units, frames, GLB)
def _dxf_plan(path, insunits, frame_mm, outline_mm, frame_layer="0", outline_layer="A-GEVEL"):
    import ezdxf
    doc = ezdxf.new()
    doc.header["$INSUNITS"] = insunits
    msp = doc.modelspace()
    fw, fh = frame_mm
    msp.add_lwpolyline([(0, 0), (fw, 0), (fw, fh), (0, fh)], close=True, dxfattribs={"layer": frame_layer})
    msp.add_lwpolyline([(1000, 1000), (fw - 1000, 1000), (fw - 1000, fh - 1000), (1000, fh - 1000)], close=True,
                       dxfattribs={"layer": frame_layer})       # inner border of the sheet
    ox, oy, w, h = outline_mm
    msp.add_lwpolyline([(ox, oy), (ox + w, oy), (ox + w, oy + h), (ox, oy + h)], close=True,
                       dxfattribs={"layer": outline_layer})
    msp.add_lwpolyline([(ox + 2000, oy + 2000), (ox + 6000, oy + 2000), (ox + 6000, oy + 5000), (ox + 2000, oy + 5000)],
                       close=True, dxfattribs={"layer": "A-KAMER"})   # a room, smaller than the outline
    doc.saveas(path)
    return path


def test_dxf_mm_units_and_a1_frame_at_1_100_excluded(tmp_path):
    # A1 sheet (841 x 594 mm) drawn at 1:100 in mm = 84,100 x 59,400 units; building 30 x 15 m inside it
    p = _dxf_plan(tmp_path / "A-101_plan_L1.dxf", 4, (84100, 59400), (20000, 20000, 30000, 15000))
    r = fived.dxf_outline(p)
    assert r["units"] == "mm" and r["scale_to_m"] == 0.001
    assert any("A1 @ 1:100" in f for f in r["frames_excluded"])
    x0, y0, x1, y1 = r["outline"]
    assert (x1 - x0, y1 - y0) == pytest.approx((30.0, 15.0), abs=1e-6) and x0 == pytest.approx(20.0)
    levels, els, notes = fived.elements_from_dxf([p], [])
    assert len(els) == 1 and els[0]["level"] == "L1"
    dx = els[0]["max"][0] - els[0]["min"][0]
    dy = els[0]["max"][1] - els[0]["min"][1]
    assert (dx, dy) == pytest.approx((30.0, 15.0), abs=1e-3)
    assert not any(n.startswith("REQUIRED INPUT") for n in notes)
    # frame on a 'kader' layer is excluded by layer name even when it is not a standard sheet size
    p2 = _dxf_plan(tmp_path / "plan_L2.dxf", 4, (70000, 50000), (5000, 5000, 30000, 15000), frame_layer="T-KADER",
                   outline_layer="0")
    r2 = fived.dxf_outline(p2)
    assert (r2["outline"][2] - r2["outline"][0]) == pytest.approx(30.0)
    # mm coordinates labelled as metres -> fails the sanity limit, nothing invented, required input recorded
    p3 = _dxf_plan(tmp_path / "plan_L3.dxf", 6, (84100, 59400), (20000, 20000, 30000, 15000))
    _, els3, notes3 = fived.elements_from_dxf([p3], [])
    assert els3 == [] and any(n.startswith("REQUIRED INPUT") and "sanity" in n for n in notes3)


def _yup_glb(path):
    """Y-up glTF: a 6 km ground plane, 2 storeys (slabs at 0 / 3.2 m, roof slab 6.4 m), 4 facade walls,
    windows, a palm and a context neighbour."""
    import trimesh

    def box(ext, ctr_zup):   # extents/centre given Z-up (x, y, z) -> placed in Y-up (x, z, -y)
        b = trimesh.creation.box(extents=[ext[0], ext[2], ext[1]])
        b.apply_translation([ctr_zup[0], ctr_zup[2], -ctr_zup[1]])
        return b
    sc = trimesh.Scene()
    sc.add_geometry(box((6000, 6000, 0.02), (0, 0, -0.01)), node_name="terrain_plane", geom_name="terrain_plane")
    sc.add_geometry(trimesh.util.concatenate([box((20, 10, 0.3), (10, 5, -0.15)), box((20, 10, 0.3), (10, 5, 3.05))]),
                    node_name="bld_concrete_slabs", geom_name="bld_concrete_slabs")
    sc.add_geometry(box((20, 10, 0.3), (10, 5, 6.25)), node_name="bld_concrete_roofslab", geom_name="roofslab")
    walls = [box((20, 0.2, 6.1), (10, 0.1, 3.05)), box((20, 0.2, 6.1), (10, 9.9, 3.05)),
             box((0.2, 10, 6.1), (0.1, 5, 3.05)), box((0.2, 10, 6.1), (19.9, 5, 3.05))]
    sc.add_geometry(trimesh.util.concatenate(walls), node_name="bld_facade", geom_name="bld_facade")
    wins = [box((1.5, 0.05, 1.5), (3 + 4 * k, -0.05, 1.0 + 3.2 * j)) for k in range(4) for j in range(2)]
    sc.add_geometry(trimesh.util.concatenate(wins), node_name="bld_glass", geom_name="bld_glass")
    sc.add_geometry(box((0.4, 0.4, 6), (-5, -5, 3)), node_name="palm_trunk", geom_name="palm_trunk")
    sc.add_geometry(box((5, 5, 0.6), (-5, -5, 6.2)), node_name="palm_fronds", geom_name="palm_fronds")
    sc.add_geometry(box((12, 12, 9), (40, 5, 4.5)), node_name="ctx_neighbour", geom_name="ctx_neighbour")
    sc.export(str(path))
    return path


def test_glb_yup_ground_dropped_levels_and_quantities(tmp_path):
    p = _yup_glb(tmp_path / "massing.glb")
    levels, raw, notes, q = fived.elements_from_mesh(p)
    assert any("terrain_plane" in n for n in notes if n.startswith("Ground/terrain"))
    assert all(max(e["max"][0] - e["min"][0], e["max"][1] - e["min"][1]) < 500 for e in raw)
    assert [lv["id"] for lv in levels] == ["L0", "L1"]
    assert [lv["elevation_m"] for lv in levels] == pytest.approx([0.0, 3.2], abs=0.01)
    slabs = sorted((e for e in raw if e["kind"] == "slab"), key=lambda e: e["min"][2])
    assert [e["level"] for e in slabs] == ["L0", "L1"]
    roof = [e for e in raw if e["kind"] == "roof"]                # 'roofslab' node -> roof, top of the L1 band
    assert len(roof) == 1 and roof[0]["level"] == "L1" and roof[0]["max"][2] == pytest.approx(6.4, abs=0.01)
    assert slabs[0]["max"][2] == pytest.approx(0.0, abs=0.01) and slabs[1]["max"][2] == pytest.approx(3.2, abs=0.01)
    # Y-up -> Z-up: the building spans y 0..10 (not -10..0) and is 6.4 m tall
    bld = [e for e in raw if e["kind"] in ("slab", "facade", "roof")]
    assert min(e["min"][1] for e in bld) == pytest.approx(0.0, abs=0.01)
    assert max(e["max"][2] for e in bld) == pytest.approx(6.4, abs=0.01)
    assert 5 <= len(raw) <= 40
    kinds = {e["kind"] for e in raw}
    assert {"slab", "facade", "window", "site"} <= kinds
    assert sum(1 for e in raw if e.get("context")) == 1
    assert sum(1 for e in raw if e["material"] == "tree") == 1    # trunk + fronds merged into one tree
    assert q["gfa_m2"] == pytest.approx(400.0, rel=0.06)            # 2 storeys x 20 x 10 m
    assert q["ground_slab"] == pytest.approx(200.0, rel=0.06)
    assert q["windows"] == pytest.approx(8 * 1.5 * 1.5, rel=0.02)
    assert q["facade"] == pytest.approx(60 * 6.1 - 18, rel=0.08)  # perimeter x wall height less windows
    # levels from a concept model are used when given
    hint = [{"id": "P0", "elevation_m": 0.0}, {"id": "L1", "elevation_m": 3.2}]
    lv2, raw2, _, _ = fived.elements_from_mesh(p, hint)
    assert {e["level"] for e in raw2 if e["kind"] == "slab"} == {"P0", "L1"}


def test_glb_project_build_site_context_bounded(tmp_path):
    proj = tmp_path / "GLBPROJ"
    (proj / "02_design" / "massing" / "assets").mkdir(parents=True)
    _yup_glb(proj / "02_design" / "massing" / "model.glb")
    _yup_glb(proj / "02_design" / "massing" / "assets" / "chair.glb")      # asset library: ignored
    (proj / "project.yaml").write_text("name: GLBPROJ\n")
    inp = fived.discover(proj)
    assert [p.name for p in inp["mesh"]] == ["model.glb"]
    d = fived.build(proj, quiet=True)
    els = d["elements"]
    assert len(els) < 1000
    site = [e for e in els if e["kind"] == "site" and e.get("context")]
    assert 0 < len(site) <= fived.MAX_SITE_ELEMENTS
    bld = [e for e in els if e["kind"] not in ("site", "temp")]
    x0, y0 = min(e["box"]["min"][0] for e in bld), min(e["box"]["min"][1] for e in bld)
    x1, y1 = max(e["box"]["max"][0] for e in bld), max(e["box"]["max"][1] for e in bld)
    m = fived.SITE_MARGIN_M + 1e-6
    for e in site:
        assert e["box"]["min"][0] >= x0 - m - 40 and e["box"]["max"][0] <= x1 + m + 40   # centre rule for blocks
    assert d["baseline"]["total_usd"] > 0
    gfa = next(a for a in d["assumptions"] if a.startswith("Cost check"))
    assert "USD/m2" in gfa
    # generated context around an absurd plot stays bounded to the building + 60 m
    gen = fived.site_context((0.0, 0.0, 3000.0, 2000.0))
    kept = fived.bound_site(gen, (-60.0, -60.0, 80.0, 70.0))
    assert len(kept) <= fived.MAX_SITE_ELEMENTS
    for e in kept:
        cx = (e["box"]["min"][0] + e["box"]["max"][0]) / 2
        cy = (e["box"]["min"][1] + e["box"]["max"][1]) / 2
        assert -60.0 <= cx <= 80.0 and -60.0 <= cy <= 70.0


def test_programme_cost_element_column_maps_explicitly():
    from engine import fived
    import datetime as dt
    lines = [{"id": "1", "element": "1 Substructure", "budget_usd": 100.0},
             {"id": "2", "element": "2 Frame", "budget_usd": 200.0}]
    d0 = dt.date(2027, 1, 4)
    acts = [{"id": "A1", "name": "Excavate", "duration_d": 5, "cost_element": "1", "start": d0, "finish": d0},
            {"id": "A2", "name": "Frame L1", "duration_d": 10, "cost_element": "2", "start": d0, "finish": d0},
            {"id": "A3", "name": "Frame L2", "duration_d": 10, "cost_element": "2.0", "start": d0, "finish": d0}]
    m = fived._explicit_cost_links(lines, acts)
    assert [a["id"] for a in m["1"]] == ["A1"] and [a["id"] for a in m["2"]] == ["A2", "A3"]


def test_glb_multi_building_site_footprint_not_rejected(tmp_path):
    """A site model with several buildings far apart (bbox ~ 62,000 m2) is a valid site, not a wrong-scale model."""
    import trimesh
    sc = trimesh.Scene()
    for i, (x, y) in enumerate([(0, 0), (240, 255)]):
        sc.add_geometry(trimesh.creation.box(extents=[20, 0.3, 10], transform=trimesh.transformations.translation_matrix([x, -0.15, -y])),
                        node_name=f"B{i}_slab", geom_name=f"B{i}_slab")
        sc.add_geometry(trimesh.creation.box(extents=[20, 6, 0.2], transform=trimesh.transformations.translation_matrix([x, 3, -y])),
                        node_name=f"B{i}_wall", geom_name=f"B{i}_wall")
    p = tmp_path / "site.glb"
    sc.export(str(p))
    levels, raw, notes, q = fived.elements_from_mesh(p)
    assert raw and not any(n.startswith("REQUIRED INPUT") and "sanity" in n for n in notes)


def test_build_uses_programme_cost_element_and_element_map(tmp_path):
    """build() must keep the programme 'Cost element' column (explicit mapping) and the ElementMap sheet (3D node -> activity + cost line)."""
    from openpyxl import Workbook
    proj = tmp_path / "EMAPPROJ"
    inp = proj / "5d_inputs"
    inp.mkdir(parents=True)
    (proj / "project.yaml").write_text("name: EMAPPROJ\n")
    _yup_glb(inp / "model.glb")
    wb = Workbook()
    ws = wb.active
    ws.title = "Cost plan"
    ws.append(["Cost plan, bedragen in XCG"])
    ws.append(["Ref", "Description", "Trade", "Amount (XCG)"])
    ws.append(["L-FRAME", "Concrete frame lump", "structure", 179000])
    ws.append(["L-FACADE", "Facade lump", "facade", 358000])
    wb.save(inp / "cost_plan.xlsx")
    wb = Workbook()
    ws = wb.active
    ws.title = "Programme"
    ws.append(["Project start", "2027-01-04"])
    ws.append(["ID", "Activity", "Duration", "Predecessors", "Start", "Cost element"])
    ws.append(["P1", "Zzz pour", 10, None, "2027-01-04", "L-FRAME"])
    ws.append(["P2", "Zzz cladding", 10, "P1", None, "L-FACADE"])
    em = wb.create_sheet("ElementMap")
    em.append(["Node pattern", "Activity ID", "Cost line Ref"])
    em.append(["bld_facade", "P2", "L-FACADE"])
    em.append(["bld_concrete*", "P1", "L-FRAME"])
    wb.save(inp / "programme.xlsx")
    d = fived.build(proj, quiet=True)
    assert {c["id"]: c["mapping"] for c in d["baseline"]["cost_lines"]} == {"L-FRAME": "explicit", "L-FACADE": "explicit"}
    assert {a["id"] for a in d["baseline"]["activities"]} == {"P1", "P2"}
    fac = [e for e in d["elements"] if e["id"].startswith("G-bld-facade")]
    slabs = [e for e in d["elements"] if e["id"].startswith("G-bld-concrete")]
    assert fac and all(e["activity"] == "P2" and e["cost_line"] == "L-FACADE" for e in fac)
    assert slabs and all(e["activity"] == "P1" and e["cost_line"] == "L-FRAME" for e in slabs)
