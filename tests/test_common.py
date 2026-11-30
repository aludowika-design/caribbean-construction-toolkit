from engine.common import CalcResult, Check, fx_rate, usd_xcg, verdict


def test_verdict_bands():
    assert verdict(0.5) == "PASS" and verdict(0.97) == "CHECK" and verdict(1.01) == "FAIL"


def test_fx_from_csv():
    assert fx_rate() == 1.79
    assert usd_xcg(100) == {"USD": 100, "XCG": 179.0}


def test_result_markdown_has_stamp_and_assumptions():
    r = CalcResult("t", "EC", {"L_m": 5}, ["a"], ["s"], [Check("bending", 50, 100, "kNm")])
    md = r.to_markdown()
    assert "DRAFT" in md and "## Assumptions" in md and r.verdict == "PASS"


def test_load_input_drops_underscore_metadata(tmp_path):
    from engine.common import load_input
    f = tmp_path / "in.json"
    f.write_text('{"_draft": "DRAFT", "_assumptions": ["x"], "family": "EC"}')
    assert load_input(f) == {"family": "EC"}


def test_verdict_info_when_no_checks_and_no_required_inputs():
    r = CalcResult("take-off", "N/A", {})
    assert r.verdict == "INFO" and "INFO" in r.to_markdown() and r.to_dict()["verdict"] == "INFO"
    r.required_inputs.append("x")
    assert r.verdict == "CHECK"


def test_load_input_splits_assumptions(tmp_path):
    from engine.common import load_input, load_input_with_assumptions
    import pytest
    f = tmp_path / "in.json"
    f.write_text('{"_note": "n", "assumptions": ["demo values"], "family": "EC"}')
    assert load_input(f) == {"family": "EC"}
    params, extra = load_input_with_assumptions(f)
    assert params == {"family": "EC"} and extra == ["demo values"]
    r = CalcResult("t", "EC", params, ["base"]).add_assumptions(extra)
    assert r.assumptions == ["base", "demo values"]
    f.write_text('{"assumptions": [1, 2]}')
    with pytest.raises(ValueError):
        load_input_with_assumptions(f)


def test_cli_name_and_assumptions_loads(tmp_path):
    import json
    from engine import loads
    inp = tmp_path / "in.json"
    inp.write_text(json.dumps({"family": "EC", "G": 5, "Q": 2, "assumptions": ["PLACEHOLDER loads"]}))
    loads.main(["combinations", "--input", str(inp), "--out", str(tmp_path), "--name", "combo_a"])
    loads.main(["combinations", "--input", str(inp), "--out", str(tmp_path)])
    d = json.loads((tmp_path / "combo_a.json").read_text())
    assert "PLACEHOLDER loads" in d["assumptions"] and (tmp_path / "loads_combinations.json").exists()
