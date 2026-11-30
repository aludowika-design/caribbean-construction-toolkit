"""Tests for engine/route_mep.py on the generated 5-storey sample (4 x 2-bed/1-bath per floor).

Checks are geometric/topological properties of the routed model (no textbook values involved).
DRAFT — must be reviewed and sealed by a licensed professional engineer before construction.
"""
import json
import math
import time
from collections import defaultdict
from pathlib import Path

import pytest

from engine import route_mep
from engine.common import DRAFT_STAMP


@pytest.fixture(scope="module")
def routed(tmp_path_factory):
    base = tmp_path_factory.mktemp("route_mep")
    t0 = time.time()
    res = route_mep.sample_plans(base / "plans")
    model = route_mep.route(Path(res["brief"]), base / "05_bim", progress=False)
    return {"base": base, "out": base / "05_bim", "model": model, "seconds": time.time() - t0}


def test_runs_fast_and_covers_all_levels(routed):
    m = routed["model"]
    assert routed["seconds"] < 180  # generous: CPU may be shared with Blender renders
    assert [lv["id"] for lv in m["levels"]] == ["L1", "L2", "L3", "L4", "L5"]
    units = {(s["level"], s["unit"]) for s in m["spaces"] if s.get("unit")}
    assert len(units) == 20
    for lid in ("L1", "L5"):
        systems = {s["system"] for s in m["segments"] if s["level"] == lid}
        assert set(route_mep.SYSTEMS) <= systems | {"standpipe"}


def test_sample_plans_written_with_draft(routed):
    plans = routed["base"] / "plans"
    for k in range(1, 6):
        bp = json.loads((plans / f"L{k}_blueprint.json").read_text())
        assert bp["stamp"] == DRAFT_STAMP and bp["assumptions"]
        assert (plans / f"L{k}_plan.png").stat().st_size > 1000
        area = sum((r[1] - r[0]) * (r[3] - r[2]) for r in
                   [route_mep.rect_of(x["polygon_m"]) for x in bp["rooms"]])
        assert 340 <= area <= 380          # ~360 m2 per floor (rooms + cores tile the floor)


def test_risers_align_inside_cores(routed):
    m = routed["model"]
    groups = defaultdict(list)
    for s in m["segments"]:
        if s["role"] == "riser":
            groups[s["props"]["riser"]].append(s)
    assert len(groups) >= 4 * 4 + 2          # CW, DR, V, EL per shaft + FA + standpipe
    cores = [c for c in m["cores"] if c["type"] in ("shaft", "stair")]
    for key, segs in groups.items():
        x0, y0 = segs[0]["start_m"][:2]
        for s in segs:
            for p in (s["start_m"], s["end_m"]):
                assert abs(p[0] - x0) <= 0.01 and abs(p[1] - y0) <= 0.01, key
        assert any(route_mep.in_rect((x0, y0), route_mep.rect_of(c["polygon_m"])) for c in cores), key
        if not key.startswith(("CW", "EL", "FA")):     # band-to-band risers stop at the top-level tap
            assert {s["level"] for s in segs} == {lv["id"] for lv in m["levels"]}, key


def test_every_fixture_connected_supply_drain_vent(routed):
    m = routed["model"]
    seg = {s["id"]: s for s in m["segments"]}
    conn = {c["fixture"]: c for c in m["connections"]}
    for f in m["fixtures"]:
        c = conn[f["id"]]
        if f["type"] == "dryer":                       # no water: exhaust duct to the exterior instead
            assert seg[c["exhaust"]]["system"] == "exhaust" and seg[c["exhaust"]]["from"] == f["id"]
            continue
        assert c["supply"], f["id"]
        assert all(seg[x]["system"] in ("cold_water", "hot_water") and seg[x]["to"] == f["id"] for x in c["supply"])
        assert seg[c["drain"]]["system"] == "drainage" and seg[c["drain"]]["from"] == f["id"]
        if f["type"] in route_mep.VENTED:
            assert seg[c["vent"]]["system"] == "vent", f["id"]


def test_references_resolve(routed):
    m = routed["model"]
    ids = {x["id"] for k in ("segments", "devices", "fixtures") for x in m[k]}
    assert len(ids) == len(m["segments"]) + len(m["devices"]) + len(m["fixtures"])
    for s in m["segments"]:
        for k in ("from", "to"):
            v = s.get(k)
            assert v is None or v in ids or v.startswith(("SEWER", "EXTERIOR", "WATER")), (s["id"], k, v)
    assert m["summary"]["open_references"] == 0


def test_bedrooms_have_smoke_detector_and_sprinkler_coverage(routed):
    m = routed["model"]
    S = route_mep.mep.HAZARD["US"]["LH"][3]
    beds = [s for s in m["spaces"] if s["type"] == "bedroom"]
    assert len(beds) == 40
    for b in beds:
        r = route_mep.rect_of(b["polygon_m"])
        assert [d for d in m["devices"] if d["type"] == "smoke_detector" and d["space"] == b["id"]], b["id"]
        heads = [d for d in m["devices"] if d["type"] == "sprinkler" and d["space"] == b["id"]]
        assert heads and all(route_mep.in_rect(h["at_m"][:2], r) for h in heads), b["id"]
        assert b["area_m2"] / len(heads) <= min(18.6, heads[0]["props"]["coverage_m2"])
        corners = [(r[0], r[2]), (r[1], r[2]), (r[1], r[3]), (r[0], r[3])]
        assert max(min(math.dist(c, h["at_m"][:2]) for h in heads) for c in corners) <= S / math.sqrt(2)


def test_every_unit_has_one_submeter(routed):
    m = routed["model"]
    units = {(s["level"], s["unit"]) for s in m["spaces"] if s.get("unit")}
    meters = defaultdict(int)
    for d in m["devices"]:
        if d["type"] == "submeter":
            meters[(d["level"], d["props"]["unit"])] += 1
    assert {u: meters[u] for u in units} == {u: 1 for u in units}


def test_counts_match_elements(routed):
    m = routed["model"]
    n = defaultdict(int)
    for x in m["segments"] + m["devices"]:
        n[x["system"]] += 1
    n["fixtures"] = len(m["fixtures"])
    assert {k: v["placed"] for k, v in m["counts"].items() if v["placed"]} == dict(n)
    assert all(v["placed"] == v["total"] for v in m["counts"].values())
    assert m["summary"]["elements"] == sum(n.values())


def test_outputs_exist_with_draft_and_assumptions(routed):
    import ezdxf
    import ifcopenshell
    import ifcopenshell.util.element as ue
    import pymupdf
    from openpyxl import load_workbook
    out, m = routed["out"], routed["model"]
    assert m["stamp"] == DRAFT_STAMP and m["assumptions"] and m["required_inputs"]
    f = ifcopenshell.open(str(out / "model.ifc"))
    pset = ue.get_psets(f.by_type("IfcProject")[0])["Toolkit_Draft"]
    assert pset["Stamp"] == DRAFT_STAMP and pset["Assumptions"]
    assert len(f.by_type("IfcPipeSegment")) > 500 and f.by_type("IfcDuctSegment") and f.by_type("IfcWall")
    clash_files = [p for p in out.iterdir() if "clash" in p.name]       # Stop hook: clash file next to IFC
    assert clash_files
    cl = json.loads((out / "clash" / "clashes.json").read_text())
    assert cl["stamp"] == DRAFT_STAMP and cl["assumptions"] and cl["n_hard"] == 0
    for k in range(1, 6):
        doc = ezdxf.readfile(out / "plans" / f"L{k}_coordination.dxf")
        texts = " ".join(e.dxf.text for e in doc.modelspace().query("TEXT"))
        assert DRAFT_STAMP in texts and "Assumptions" in texts and "LEGEND" in texts
        assert {f"M-{v[0]}" for v in route_mep.SYSTEMS.values()} <= {ly.dxf.name for ly in doc.layers}
        txt = pymupdf.open(out / "plans" / f"L{k}_coordination.pdf")[0].get_text()
        assert "DRAFT" in txt and "Assumptions" in txt and "Legend" in txt
    wb = load_workbook(out / "boq_mep.xlsx")
    assert wb["BOQ"]["A1"].value == DRAFT_STAMP and wb["Assumptions"].max_row > 1
    est = json.loads((out / "cost" / "boq_mep_estimate.json").read_text())
    assert est["stamp"] == DRAFT_STAMP and any(r.startswith("unit rate") for r in est["required_inputs"])
    assert set(est["outputs"]["total"]) == {"USD", "XCG"}
