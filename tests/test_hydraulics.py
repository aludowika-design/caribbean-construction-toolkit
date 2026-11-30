import math
import pytest
from engine.hydraulics import (rational_Q_m3_per_s, rational, pipe_full_Q, pipe_capacity, circular_section,
                               channel_capacity, pipe_size, storage_volume, main)


def test_rational_hand_check():
    # unverified: Q = CiA/360 (A in ha) form; C=0.9, i=100 mm/h, A=1 ha -> 0.25 m3/s
    assert rational_Q_m3_per_s(0.9, 100, 10000) == pytest.approx(0.25)
    r = rational(150, [{"A_m2": 600, "C": 0.95}, {"A_m2": 400, "C": 0.3}])
    assert r.outputs["C"] == pytest.approx(0.69) and r.outputs["Q_L_per_s"] == pytest.approx(0.69 * 150 * 1000 / 3600, abs=0.01)


def test_manning_full_pipe_hand_check():
    # unverified: D=0.3 m, S=0.01, n=0.013: Q = (1/n) (pi D^2/4) (D/4)^(2/3) S^0.5 ~ 0.0967 m3/s
    D = 0.3
    expected = (math.pi * D ** 2 / 4) * (D / 4) ** (2 / 3) * 0.1 / 0.013
    assert pipe_full_Q(D, 0.01, 0.013) == pytest.approx(expected) and expected == pytest.approx(0.0967, abs=5e-4)


def test_half_full_pipe_is_half_full_flow():
    # geometric identity: half-full has same R as full -> Q_half = Q_full/2
    A, P = circular_section(1.0, 0.5)
    assert A == pytest.approx(math.pi / 8)
    assert pipe_capacity(300, 0.01, 0.013, y_over_D=0.5).outputs["Q_cap_m3_per_s"] == pytest.approx(
        pipe_full_Q(0.3, 0.01, 0.013) / 2, abs=1e-5)


def test_rectangular_channel_hand_check():
    # unverified: b=2, y=1, S=0.001, n=0.015: A=2, P=4, R=0.5 -> Q = 2*0.5^(2/3)*0.03162/0.015
    exp = 2 * 0.5 ** (2 / 3) * math.sqrt(0.001) / 0.015
    assert channel_capacity(2, 1, 0.001, 0.015).outputs["Q_cap_m3_per_s"] == pytest.approx(exp, abs=1e-4)


def test_pipe_size_picks_smallest():
    r = pipe_size(0.09, 0.01, 0.013)
    assert r.outputs["D_mm"] == 300  # 225 carries ~0.045


def test_storage_and_missing_rainfall():
    storms = [{"duration_min": 60, "i_mm_per_h": 80}, {"duration_min": 180, "i_mm_per_h": 40}]
    r = storage_volume(1000, 0.9, storms, provided_m3=200)
    assert r.outputs["V_required_m3"] == pytest.approx(0.9 * 0.12 * 1000) and r.outputs["critical_duration_min"] == 180
    r2 = storage_volume(1000, 0.9, None, infil_area_m2=20)
    assert len(r2.required_inputs) == 2 and r2.verdict == "CHECK"
    assert rational(None, [{"A_m2": 1, "C": 1}]).required_inputs == ["i_mm_per_h"]


def test_cli(tmp_path):
    inp = tmp_path / "in.json"
    inp.write_text('{"Q_design_m3_per_s": 0.05, "S": 0.005, "n": 0.013}')
    assert main(["size", "--input", str(inp), "--out", str(tmp_path)]) == 0
    assert "Assumptions" in (tmp_path / "hydraulics_size.md").read_text()
