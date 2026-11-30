import pytest
from engine import schedule as s

# unverified: classic small AON network, hand-checked forward/backward pass
NET = [{"id": "A", "name": "Site prep", "wbs": "1.1", "duration_d": 3},
       {"id": "B", "name": "Footings", "wbs": "1.2", "duration_d": 4, "predecessors": ["A"]},
       {"id": "C", "name": "Services", "wbs": "2.1", "duration_d": 2, "predecessors": ["A"]},
       {"id": "D", "name": "Slab", "wbs": "1.3", "duration_d": 5, "predecessors": ["B", "C"]},
       {"id": "E", "name": "Fence", "wbs": "3.1", "duration_d": 1, "predecessors": ["A"]}]


def test_cpm_hand_check():
    r = s.cpm(NET)
    assert r.outputs["duration_d"] == 12
    assert r.outputs["critical_path"] == ["A", "B", "D"]
    acts = {a["id"]: a for a in r.outputs["activities"]}
    assert (acts["C"]["ES"], acts["C"]["LS"], acts["C"]["total_float"]) == (3, 5, 2)
    assert acts["E"]["total_float"] == 8 and acts["E"]["free_float"] == 8


def test_cpm_two_parallel_chains():
    # unverified hand-check: chains 2+6 and 5+1 -> duration 8, critical X->Y
    r = s.cpm([{"id": "X", "duration_d": 2}, {"id": "Y", "duration_d": 6, "predecessors": ["X"]},
               {"id": "P", "duration_d": 5}, {"id": "Q", "duration_d": 1, "predecessors": ["P"]}])
    assert r.outputs["duration_d"] == 8 and r.outputs["critical_path"] == ["X", "Y"]


def test_missing_duration_and_bad_network():
    r = s.cpm([{"id": "A"}])
    assert r.required_inputs and r.verdict == "CHECK"
    with pytest.raises(ValueError):
        s.cpm([{"id": "A", "duration_d": 1, "predecessors": ["Z"]}])
    with pytest.raises(ValueError):
        s.cpm([{"id": "A", "duration_d": 1, "predecessors": ["B"]},
               {"id": "B", "duration_d": 1, "predecessors": ["A"]}])


def test_cli_outputs(tmp_path):
    import json
    inp = tmp_path / "in.json"
    inp.write_text(json.dumps({"activities": NET}))
    s.main(["cpm", "--input", str(inp), "--out", str(tmp_path)])
    for f in ("gantt.png", "schedule.xlsx", "schedule_msproject.csv", "schedule.md"):
        assert (tmp_path / f).exists()
    assert "DRAFT" in (tmp_path / "schedule_msproject.csv").read_text()
