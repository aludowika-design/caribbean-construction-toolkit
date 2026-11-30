import math
import pytest
from engine.retaining import ka_rankine, ka_coulomb, kp_rankine, cantilever_wall, earth_pressure, main


def test_rankine_phi30():
    # Craig's Soil Mechanics / Das: phi=30 -> Ka=1/3, Kp=3 (exact closed form)
    assert ka_rankine(30) == pytest.approx(1 / 3) and kp_rankine(30) == pytest.approx(3)


def test_coulomb_reduces_to_rankine_and_wall_friction():
    # unverified: Coulomb with delta=beta=0, vertical wall equals Rankine; delta>0 lowers Ka
    assert ka_coulomb(30) == pytest.approx(1 / 3)
    assert ka_coulomb(30, delta_deg=20) < 1 / 3
    # unverified hand-check value Ka(phi=30, delta=20) ~ 0.297
    assert ka_coulomb(30, delta_deg=20) == pytest.approx(0.297, abs=0.002)


def test_cantilever_hand_check():
    # unverified: hand-calc. H=4, g=18, Ka=1/3 -> Pa=48 kN/m; q=10 -> 13.33 kN/m
    r = cantilever_wall("US", 4, 30, 18, 150, B_m=2.8, toe_m=0.6, t_base_m=0.4, t_stem_m=0.3, q_surcharge_kPa=10)
    o = r.outputs
    assert o["Pa_soil_kN_per_m"] == pytest.approx(48.0) and o["Pa_q_kN_per_m"] == pytest.approx(13.33, abs=0.01)
    # stem 25*0.3*3.6=27, base 25*2.8*0.4=28, heel soil 18*1.9*3.6=123.12
    assert o["V_G_kN_per_m"] == pytest.approx(178.12, abs=0.01)
    assert o["Mo_kNm_per_m"] == pytest.approx(48 * 4 / 3 + 13.333 * 2, abs=0.02)
    # stem forces with 1.6 factors at h=3.6
    M = 1.6 * (1 / 3) * 18 * 3.6 ** 3 / 6 + 1.6 * (1 / 3) * 10 * 3.6 ** 2 / 2
    assert o["M_stem_design_kNm_per_m"] == pytest.approx(M, abs=0.01)


def test_cantilever_ec_sliding_fails_short_base():
    r = cantilever_wall("EC", 4, 30, 18, 150, B_m=2.8, toe_m=0.6, t_base_m=0.4, t_stem_m=0.3, q_surcharge_kPa=10)
    assert r.verdict == "FAIL"  # sliding util ~1.31 without shear key


def test_missing_soil_inputs():
    r = cantilever_wall("EC", 3, None, None, None, 2, 0.5, 0.3, 0.25)
    assert set(r.required_inputs) == {"phi_deg", "gamma_soil_kN_per_m3", "q_allow_kPa"}
    assert earth_pressure(None).required_inputs == ["phi_deg"]


def test_cli(tmp_path):
    inp = tmp_path / "in.json"
    inp.write_text('{"phi_deg": 32, "method": "coulomb", "delta_deg": 15}')
    assert main(["pressure", "--input", str(inp), "--out", str(tmp_path)]) == 0
    assert "DRAFT" in (tmp_path / "retaining_pressure.md").read_text()
