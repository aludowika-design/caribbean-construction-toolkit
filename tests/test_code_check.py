"""Tests for engine/code_check.py on hand-made building models that follow
docs/specs/building_model_schema.md (plus the optional `site` block).
Expected values are hand-checked geometry against the TYPICAL (unverified) limits in data/code_rules."""
import copy
import json
import math
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from engine import code_check as cc
from engine.common import DRAFT_STAMP, UNVERIFIED

ROOT = Path(__file__).resolve().parents[1]
RULE_FILES = sorted((ROOT / "data" / "code_rules").glob("*.yaml"))


# ---------------------------------------------------------------- fixture builder
def rect(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def make_model(n_levels=4):
    """20 x 12 m block, 2 units/floor (1-bed), corridor, 2 stairs, 1 elevator, 1 shaft."""
    H = 3.1
    levels = [{"id": f"L{i + 1}", "name": f"Level {i + 1}", "elevation_m": round(i * H, 3), "height_m": H}
              for i in range(n_levels)]
    span = ["L1", f"L{n_levels}"]
    cores = [
        {"id": "STAIR1", "type": "stair", "polygon_m": rect(0, 4, 3, 8), "levels": span, "enclosure_rating_h": 2},
        {"id": "STAIR2", "type": "stair", "polygon_m": rect(17, 4, 20, 8), "levels": span, "enclosure_rating_h": 2},
        {"id": "ELEV1", "type": "elevator", "polygon_m": rect(3, 7, 5, 9), "levels": span, "enclosure_rating_h": 2},
        {"id": "SH1", "type": "shaft", "polygon_m": rect(5, 7, 6, 8), "levels": span, "enclosure_rating_h": 2},
    ]
    layout = {  # unit -> room -> (rect, type)
        "U1": {"KIT": (rect(3, 0, 6, 5), "kitchen"), "LIV": (rect(6, 0, 11, 5), "living"),
               "BED1": (rect(11, 0, 14, 5), "bedroom"), "BATH": (rect(14, 0, 17, 5), "bathroom")},
        "U2": {"KIT": (rect(3, 9, 6, 12), "kitchen"), "LIV": (rect(6, 7, 11, 12), "living"),
               "BED1": (rect(11, 7, 14, 12), "bedroom"), "BATH": (rect(14, 7, 17, 12), "bathroom")},
    }
    unit_doors = {  # (name, at, from, to)
        "U1": [("ENT", [8.5, 5], "LIV", "CORR"), ("KIT", [6, 2.5], "KIT", "LIV"),
               ("BED", [11, 2.5], "BED1", "LIV"), ("BATH", [14, 2.5], "BATH", "BED1")],
        "U2": [("ENT", [8.5, 7], "LIV", "CORR"), ("KIT", [6, 10.5], "KIT", "LIV"),
               ("BED", [11, 9.5], "BED1", "LIV"), ("BATH", [14, 9.5], "BATH", "BED1")],
    }
    lv_sd = {"U1": [10, 2.5], "U2": [10, 9.5]}       # detector outside bedroom, 1.0 m from door
    dryer_at = {"U1": ([5, 1], [5, 0]), "U2": ([5, 11], [5, 12])}
    spaces, doors, windows, devices, fixtures, segments, connections = [], [], [], [], [], [], []

    def dev(did, lv, sid, typ, at, system, props=None):
        devices.append({"id": did, "level": lv["id"], "space": sid, "type": typ, "system": system,
                        "at_m": at, "props": props or {}})

    for lv in levels:
        L, z0 = lv["id"], lv["elevation_m"]
        zc = round(z0 + H - 0.1, 3)
        spaces.append({"id": f"{L}-CORR", "level": L, "unit": None, "type": "corridor",
                       "polygon_m": rect(3, 5, 17, 7), "area_m2": 28.0})
        for u, rooms in layout.items():
            for r, (poly, typ) in rooms.items():
                xs, ys = [p[0] for p in poly], [p[1] for p in poly]
                spaces.append({"id": f"{L}-{u}-{r}", "level": L, "unit": u, "type": typ, "polygon_m": poly,
                               "area_m2": (max(xs) - min(xs)) * (max(ys) - min(ys))})
            for name, at, f, t in unit_doors[u]:
                sp = lambda s: f"{L}-CORR" if s == "CORR" else f"{L}-{u}-{s}"  # noqa: E731
                doors.append({"id": f"{L}-{u}-D-{name}", "level": L, "wall": None, "at_m": at, "width_mm": 900,
                              "swing": "in", "from_space": sp(f), "to_space": sp(t), "exit": False})
            bed = f"{L}-{u}-BED1"
            windows.append({"id": f"{bed}-WI", "level": L, "space": bed, "at_m": [12.5, 0 if u == "U1" else 12],
                            "width_mm": 1000, "height_mm": 1200, "sill_mm": 900, "openable_area_m2": 0.6,
                            "egress": True})
            dev(f"{bed}-SD", lv, bed, "smoke_detector", [12.5, 2.5 if u == "U1" else 9.5, zc], "fire_alarm")
            dev(f"{L}-{u}-LIV-SD", lv, f"{L}-{u}-LIV", "smoke_detector", lv_sd[u] + [zc], "fire_alarm")
            dev(f"{L}-{u}-LIV-RC1", lv, f"{L}-{u}-LIV", "receptacle", [7, 1 if u == "U1" else 11, z0 + 0.3],
                "electrical")
            dev(f"{bed}-RC1", lv, bed, "receptacle", [12, 1 if u == "U1" else 11, z0 + 0.3], "electrical")
            dev(f"{L}-{u}-BATH-EF", lv, f"{L}-{u}-BATH", "exhaust_fan", [15.5, 2.5 if u == "U1" else 9.5, zc],
                "exhaust", {"airflow_l_s": 30})
            dev(f"{L}-{u}-KIT-HOOD", lv, f"{L}-{u}-KIT", "exhaust_fan", [4.5, 1 if u == "U1" else 11, zc],
                "exhaust", {"airflow_l_s": 60})
            dev(f"{L}-{u}-SM", lv, f"{L}-{u}-KIT", "submeter", [4, 4.5 if u == "U1" else 9.5, z0 + 1.0],
                "cold_water")
            # fixtures + trap arms + vents
            for ftype, room, at, size in (("wc", "BATH", [16, 1 if u == "U1" else 11], 100),
                                          ("basin", "BATH", [15, 1 if u == "U1" else 11], 40),
                                          ("shower", "BATH", [16, 4 if u == "U1" else 8], 50),
                                          ("sink", "KIT", [4, 1 if u == "U1" else 11], 40),
                                          ("washer", "KIT", [4, 3 if u == "U1" else 10], 50)):
                fid = f"{L}-{u}-{ftype.upper()}"
                fixtures.append({"id": fid, "level": L, "space": f"{L}-{u}-{room}", "type": ftype, "at_m": at,
                                 "dfu": 2, "wsfu_cold": 1, "wsfu_hot": 0})
                zf = round(z0 + 0.3, 3)
                segments.append({"id": f"{fid}-TA", "system": "drainage", "kind": "pipe", "role": "trap_arm",
                                 "start_m": at + [zf], "end_m": [at[0] - 1.0, at[1], zf], "size_mm": size,
                                 "slope_pct": 2.0, "from": fid, "to": f"{fid}-V", "level": L})
                segments.append({"id": f"{fid}-V", "system": "vent", "kind": "pipe", "role": "branch",
                                 "start_m": [at[0] - 1.0, at[1], zf], "end_m": [at[0] - 1.0, at[1], zf + 1.0],
                                 "size_mm": 40, "from": f"{fid}-TA", "to": "RISER-V", "level": L})
                connections.append({"fixture": fid, "supply": [], "drain": f"{fid}-TA", "vent": f"{fid}-V"})
            # dryer: 2.0 m up + 1.0 m to the facade = 3.0 m straight, one 90 deg elbow
            dxy, ext = dryer_at[u]
            did = f"{L}-{u}-DRYER"
            fixtures.append({"id": did, "level": L, "space": f"{L}-{u}-KIT", "type": "dryer", "at_m": dxy,
                             "dfu": 0, "wsfu_cold": 0, "wsfu_hot": 0})
            za, zb = round(z0 + 0.5, 3), round(z0 + 2.5, 3)
            segments.append({"id": f"{did}-EX1", "system": "exhaust", "kind": "duct", "role": "branch",
                             "start_m": dxy + [za], "end_m": dxy + [zb], "size_mm": 100, "from": did,
                             "to": f"{did}-EX2", "level": L})
            segments.append({"id": f"{did}-EX2", "system": "exhaust", "kind": "duct", "role": "branch",
                             "start_m": dxy + [zb], "end_m": ext + [zb], "size_mm": 100, "from": f"{did}-EX1",
                             "to": "EXT", "level": L})
        # exit doors from corridor into the stairs; on L1 also stair -> exterior
        for sid, at, inside in (("STAIR1", [3, 6], [3.3, 6]), ("STAIR2", [17, 6], [16.7, 6])):
            doors.append({"id": f"{L}-D-{sid}", "level": L, "wall": None, "at_m": at, "width_mm": 1000,
                          "swing": "out", "from_space": f"{L}-CORR", "to_space": sid, "exit": True})
            dev(f"{L}-PS-{sid}", lv, f"{L}-CORR", "pull_station", inside + [z0 + 1.2], "fire_alarm")
            c = [1.5, 6] if sid == "STAIR1" else [18.5, 6]
            dev(f"{L}-HV-{sid}", lv, None, "hose_valve", c + [z0 + 1.0], "standpipe")
        if L == "L1":
            for sid, at, inside in (("STAIR1", [0, 6], [0.3, 6]), ("STAIR2", [20, 6], [19.7, 6])):
                doors.append({"id": f"L1-D-{sid}-EXT", "level": L, "wall": None, "at_m": at, "width_mm": 1000,
                              "swing": "out", "from_space": sid, "to_space": "EXTERIOR", "exit": True})
                dev(f"L1-PS-{sid}-EXT", lv, None, "pull_station", inside + [1.2], "fire_alarm")
            dev("L1-FDC", lv, None, "fdc", [10, -0.1, 0.8], "standpipe")
        # sprinklers: ceil(area / 18.6) heads per space, spread along x
        for s in [x for x in spaces if x["level"] == L]:
            xs, ys = [p[0] for p in s["polygon_m"]], [p[1] for p in s["polygon_m"]]
            n = max(1, math.ceil(s["area_m2"] / 18.6))
            w = max(xs) - min(xs)
            for i in range(n):
                dev(f"{s['id']}-SP{i + 1}", lv, s["id"], "sprinkler",
                    [round(min(xs) + (i + 0.5) * w / n, 3), (min(ys) + max(ys)) / 2, zc], "sprinkler",
                    {"coverage_m2": 20})
    return {"stamp": DRAFT_STAMP, "project": "TEST_compliant",
            "brief": {"use": "residential", "storeys": n_levels, "units_per_floor": 2, "code_family": "US",
                      "jurisdiction": "US_generic", "floor_to_floor_m": H},
            "assumptions": ["hand-made test fixture"], "required_inputs": [],
            "levels": levels, "spaces": spaces, "walls": [], "doors": doors, "windows": windows, "cores": cores,
            "fixtures": fixtures, "devices": devices, "segments": segments, "connections": connections,
            "counts": {}, "site": {"fire_access_points_m": [[10, -8]]}}


NO_CLASH = {"stamp": DRAFT_STAMP, "clashes": [], "n_hard": 0, "n_clearance": 0}
ONE_CLASH = {"stamp": DRAFT_STAMP, "n_hard": 1, "n_clearance": 0, "clashes": [
    {"id": "C001", "type": "hard", "a": "L2-U1-DRYER-EX2", "b": "BEAM-L2-1", "kind_a": "duct", "kind_b": "structure",
     "gap_mm": -50.0, "required_clearance_mm": 50.0, "location_m": [5, 0.5, 5.6],
     "suggestion": {"move_element": "L2-U1-DRYER-EX2", "action": "lower", "by_mm": 100.0}}]}


def broken_model():
    m = copy.deepcopy(make_model())
    m["project"] = "TEST_broken"
    m["devices"] = [d for d in m["devices"] if d["id"] not in ("L3-U2-BED1-SD", "L3-U2-SM")]
    m["devices"].append({"id": "L2-STAIR1-RC1", "level": "L2", "space": None, "type": "receptacle",
                         "system": "electrical", "at_m": [1.5, 5.0, 3.4], "props": {}})
    for s in m["segments"]:
        if s["id"] == "L2-U1-DRYER-EX2":
            s["end_m"] = [5, -10, s["end_m"][2]]           # 11 m horizontal run
    for d in m["doors"]:
        if d["id"] == "L2-D-STAIR1":
            d["swing"] = "in"
    return m


def by_id(rep):
    return {r["rule_id"]: r for r in rep["results"]}


# ---------------------------------------------------------------- rule files
@pytest.mark.parametrize("path", RULE_FILES, ids=lambda p: p.stem)
def test_rule_file_loads_and_functions_exist(path):
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert "DRAFT" in data["stamp"]
    ids = [r["id"] for r in data["rules"]]
    assert len(ids) == len(set(ids)) and ids
    for r in data["rules"]:
        for k in ("id", "check", "family", "clause", "source_document", "verified", "function", "params"):
            assert k in r, f"{r.get('id')} missing {k}"
        assert r["family"] in ("US", "EC", "local")
        assert r["verified"] is False, f"{r['id']} must stay unverified until the user provides code text"
        assert r["clause"].startswith(UNVERIFIED), f"{r['id']}: clause must be '{UNVERIFIED}' until verified"
        fn = getattr(cc, r["function"], None)
        assert callable(fn) and r["function"].startswith("check_"), r["function"]
        for name, v in (r["params"] or {}).items():
            raw = v.get("value") if isinstance(v, dict) else v
            if isinstance(raw, (int, float, dict)) and not isinstance(raw, bool):
                assert isinstance(v, dict) and "confirm against code text" in v.get("limit_source", ""), \
                    f"{r['id']}.{name} needs limit_source"
        assert r["source_document"] is None


def test_rule_sets_cover_spec_rule_types():
    fns = {r["function"] for r in cc.load_rules("US_generic")}
    need = {"check_exits_per_storey", "check_floor_area", "check_travel_distance", "check_exit_door_swing",
            "check_enclosure_rating", "check_stair_elevator_separation", "check_no_receptacles_in_stairs",
            "check_fdc_location", "check_pull_stations", "check_smoke_in_bedrooms", "check_smoke_outside_sleeping",
            "check_sprinkler_coverage", "check_standpipe_valves", "check_escape_windows", "check_trap_arm_length",
            "check_fixture_venting", "check_dryer_duct", "check_exhaust_airflow", "check_submeters",
            "check_zero_clashes"}
    assert need <= fns
    assert {r["function"] for r in cc.load_rules("EC")} >= need
    assert cc.load_rules("US,caribbean_template")[-1]["rule_set"] == "caribbean_template"


# ---------------------------------------------------------------- compliant / broken
def test_compliant_model_passes_US():
    rep = cc.run_checks(make_model(), ["US_generic"], NO_CLASH)
    bad = {r["rule_id"]: (r["status"], r["method"], r["required_inputs"]) for r in rep["results"]
           if r["status"] != "PASS"}
    assert not bad, bad
    assert rep["summary"]["headline"] == f"{len(rep['results'])}/{len(rep['results'])} checks passed · 0 clashes"
    assert rep["summary"]["verified_rules"] == 0
    r = by_id(rep)
    assert "graph" in r["US-EGR-03"]["method"]
    assert 10 < r["US-EGR-03"]["measured"] < 25              # ~16 m hand estimate bath -> stair
    assert r["US-MECH-01"]["measured"] == pytest.approx(3.0 + 0.76)
    assert r["US-EGR-01"]["measured"] == 2


def test_compliant_model_passes_EC():
    rep = cc.run_checks(make_model(), ["EC_generic"], NO_CLASH)
    bad = {r["rule_id"]: r["status"] for r in rep["results"] if r["status"] != "PASS"}
    assert not bad, bad


def test_broken_model_fails_exactly_planted_rules():
    rep = cc.run_checks(broken_model(), ["US_generic"], ONE_CLASH)
    failed = {r["rule_id"] for r in rep["results"] if r["status"] == "FAIL"}
    assert failed == {"US-FA-02", "US-ELEC-01", "US-MECH-01", "US-PLB-03", "US-EGR-04", "US-COORD-01"}
    assert not [r for r in rep["results"] if r["status"] == "CHECK"]
    r = by_id(rep)
    assert "add smoke detector in L3-U2-BED1 at room centre [12.5, 9.5" in r["US-FA-02"]["fixes"][0]["description"]
    assert r["US-ELEC-01"]["elements"] == ["L2-STAIR1-RC1"]
    assert r["US-MECH-01"]["measured"] == pytest.approx(2.0 + math.hypot(0, 11) + 0.76)
    assert r["US-PLB-03"]["fixes"][0]["target"] == "L3-U2"
    assert r["US-EGR-04"]["elements"] == ["L2-D-STAIR1"]
    assert r["US-COORD-01"]["measured"] == 1
    assert rep["summary"]["headline"].endswith("· 1 clashes")
    fx = cc.fixes_doc(rep)
    assert fx["n_fixes"] == 6 and all(f["approved"] is False for f in fx["fixes"])
    assert "not applied" in fx["status"]


def test_missing_clash_report_is_check_not_pass():
    rep = cc.run_checks(make_model(), ["US_generic"], None)
    r = by_id(rep)["US-COORD-01"]
    assert r["status"] == "CHECK" and r["required_inputs"]
    assert "clashes not checked" in rep["summary"]["headline"]


def test_travel_distance_fails_and_straight_line_fallback():
    m = make_model()
    rule = {"id": "T", "params": {"max_travel_distance_m": {"value": 10}, "straight_line_factor": {"value": 1.5},
                                  "exclude_space_types": ["stair"]}}
    res = cc.check_travel_distance(cc.Model(m), rule, {})
    assert res["status"] == "FAIL" and res["fixes"]
    # remove all internal unit doors on L1 -> rooms fall back to straight line x 1.5
    m["doors"] = [d for d in m["doors"] if not (d["level"] == "L1" and not d["exit"])]
    rule["params"]["max_travel_distance_m"]["value"] = 100
    res = cc.check_travel_distance(cc.Model(m), rule, {})
    assert res["status"] == "PASS" and "straight-line x 1.5" in res["method"]


def test_elevator_inside_stair_fails():
    m = make_model()
    m["cores"][2]["polygon_m"] = rect(0.5, 4.5, 2.5, 6.5)
    res = cc.run_checks(m, ["US_generic"], NO_CLASH)
    assert by_id(res)["US-FIRE-02"]["status"] == "FAIL"


# ---------------------------------------------------------------- local template rules
def test_local_without_site_data_is_check_with_required_inputs():
    m = make_model()
    rep = cc.run_checks(m, ["caribbean_template"])
    for r in rep["results"]:
        assert r["status"] == "CHECK", (r["rule_id"], r["status"])
        assert r["required_inputs"], r["rule_id"]
        assert r["verified"] is False and r["source_document"] is None


def test_local_setbacks_from_site_data():
    m = make_model()
    m["site"].update({"plot_polygon_m": rect(-3, -3, 23, 15), "front_edge_indices": [0],
                      "lowest_original_ground_m": 0.0, "pools": [], "outbuildings": []})
    r = by_id(cc.run_checks(m, ["caribbean_template"]))
    assert r["LOC-ZON-01"]["status"] == "PASS" and r["LOC-ZON-01"]["measured"] == pytest.approx(3.0)
    assert r["LOC-ZON-09"]["status"] == "PASS"
    # project-specific height start value: computed FAIL (12.4 m > 6 m) but reported CHECK until confirmed
    h = r["LOC-ZON-06"]
    assert h["status"] == "CHECK" and h["measured"] == pytest.approx(12.4) and "computed FAIL" in h["notes"][0]
    m["site"]["plot_polygon_m"] = rect(-1, -3, 23, 15)
    m["site"]["confirmed_limits"] = {"LOC-ZON-06": {"max_building_height_m": 15.0}}
    r = by_id(cc.run_checks(m, ["caribbean_template"]))
    assert r["LOC-ZON-01"]["status"] == "FAIL" and r["LOC-ZON-01"]["fixes"]
    assert r["LOC-ZON-06"]["status"] == "PASS"


# ---------------------------------------------------------------- outputs / CLI
def test_cli_writes_all_outputs(tmp_path):
    inp = tmp_path / "building_model.json"
    inp.write_text(json.dumps(broken_model()))
    cl = tmp_path / "clashes.json"
    cl.write_text(json.dumps(ONE_CLASH))
    out = tmp_path / "cc"
    p = subprocess.run([sys.executable, str(ROOT / "engine" / "code_check.py"), "check", "--input", str(inp),
                        "--rules", "US_generic,caribbean_template", "--out", str(out), "--clashes", str(cl)],
                       capture_output=True, text=True, cwd=ROOT)
    assert p.returncode == 0, p.stderr
    summary = json.loads(p.stdout)
    assert "US-FA-02" in summary["failed_rules"]
    rep = json.loads((out / "code_check.json").read_text())
    assert rep["stamp"] == DRAFT_STAMP and rep["assumptions"]
    md = (out / "code_check.md").read_text()
    assert DRAFT_STAMP in md and "## Assumptions" in md and "✗ **US-FA-02**" in md and "verified: no" in md
    assert rep["summary"]["headline"] in md
    assert (out / "code_check.pdf").read_bytes()[:4] == b"%PDF"
    fx = json.loads((out / "fixes.json").read_text())
    assert fx["stamp"] == DRAFT_STAMP and fx["n_fixes"] >= 6


def test_default_rule_sets_from_brief():
    m = make_model()
    assert cc.default_rule_sets(m) == ["US_generic"]
    m["brief"]["jurisdiction"] = "caribbean_template"
    assert cc.default_rule_sets(m) == ["US_generic", "caribbean_template"]


def test_engine_never_marks_verified_without_source():
    rule = dict(cc.load_rules("US_generic")[0], verified=True)
    out = cc.run_rule(cc.Model(make_model()), rule, {})
    assert out["verified"] is False and any("treated as unverified" in n for n in out["notes"])


def test_pdf_survives_long_fix_lists(tmp_path):
    """Regression: reportlab LayoutError when one rule had ~70 fixes (route-mep report)."""
    from engine import code_check
    fixes = [{"description": f"add sprinkler head in room R{i} at centre " * 3} for i in range(80)]
    rep = {"project": "T", "rule_sets": ["US_generic"], "disclaimer": "d", "assumptions": ["a"],
           "required_inputs": [], "summary": {"headline": "0/1 checks passed · 0 clashes", "failed": 1,
                                             "check": 0, "verified_rules": 0, "total": 1},
           "results": [{"status": "FAIL", "rule_id": "R1", "check": "c", "measured": 1, "limit": 0, "unit": "",
                        "clause": "clause to be verified", "verified": False, "fixes": fixes,
                        "required_inputs": []}]}
    assert code_check.write_pdf(rep, tmp_path / "x.pdf").stat().st_size > 0
