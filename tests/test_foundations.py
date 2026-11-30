import math
import pytest
from engine.foundations import (pad_footing, strip_footing, footing_stability, flexure_steel_EC_mm2,
                                flexure_steel_US_mm2, bearing_pressure_kPa, shear_capacity_EC_kN, main)


def test_ec_flexure_hand_check():
    # unverified: hand-check of EC2 rectangular-block formula (as in Mosley & Bungey style design)
    # M=100 kNm, b=1000, d=500, fck=30 -> K=0.01333, z capped at 0.95d=475, As=100e6/(0.87*500*475)
    assert flexure_steel_EC_mm2(100, 1000, 500, 30, 500) == pytest.approx(100e6 / (0.87 * 500 * 475), rel=1e-6)


def test_aci_flexure_hand_check():
    # unverified: hand-check of Whitney block; verify Mu = 0.9 As fy (d - a/2)
    As = flexure_steel_US_mm2(200, 1000, 450, 28, 420)
    a = As * 420 / (0.85 * 28 * 1000)
    assert 0.9 * As * 420 * (450 - a / 2) / 1e6 == pytest.approx(200, rel=1e-6)


def test_bearing_middle_third_and_triangular():
    # unverified: standard eccentric footing formulas (Das, Principles of Foundation Engineering, method)
    qmax, qmin = bearing_pressure_kPa(600, 2, 2, 100)  # e=0.1667 <= L/6=0.333
    assert qmax == pytest.approx(150 * 1.5) and qmin == pytest.approx(75)
    qmax, qmin = bearing_pressure_kPa(600, 2, 2, 300)  # e=0.5 > L/6
    assert qmax == pytest.approx(2 * 600 / (3 * 2 * 0.5)) and qmin == 0


def test_ec_shear_vmin():
    # unverified: EC2 vmin = 0.035 k^1.5 fck^0.5; d=500 -> k=1.632
    k = 1 + math.sqrt(200 / 500)
    assert shear_capacity_EC_kN(1000, 500, 30, 0) == pytest.approx(0.035 * k ** 1.5 * math.sqrt(30) * 500)


@pytest.mark.parametrize("fam", ["EC", "US"])
def test_pad_sizes_for_bearing(fam):
    r = pad_footing(fam, 800, 300, 200)
    B = r.outputs["B_m"]
    assert (1100 + 15 * B * B) / B ** 2 <= 200 and r.verdict in ("PASS", "CHECK")
    assert r.outputs["As_req_mm2_per_m"] > 0


def test_pad_missing_bearing_is_required():
    r = pad_footing("EC", 800, 300, None)
    assert r.required_inputs == ["q_allow_kPa"] and r.verdict == "CHECK"


def test_strip_and_family_guard():
    r = strip_footing("US", 100, 40, 150)
    assert r.outputs["B_m"] * (150 - 10) >= 140
    with pytest.raises(ValueError):
        strip_footing("BS", 100, 40, 150)


def test_stability_uplift_fail_and_missing_mu():
    r = footing_stability("EC", 2, 2, G_kN=100, uplift_W_kN=80, mu_base=0.5)
    assert r.verdict == "FAIL"  # 1.5*80=120 > 0.9*100=90
    assert footing_stability("US", 2, 2, 100).required_inputs == ["mu_base"]


def test_cli(tmp_path):
    inp = tmp_path / "in.json"
    inp.write_text('{"family": "EC", "N_G_kN": 500, "N_Q_kN": 200, "q_allow_kPa": 150}')
    assert main(["pad", "--input", str(inp), "--out", str(tmp_path)]) == 0
    md = (tmp_path / "footing_pad.md").read_text()
    assert "DRAFT" in md and "## Assumptions" in md


@pytest.mark.parametrize("fam", ["EC", "US"])
def test_pad_autosize_targets_090(fam):
    r = pad_footing(fam, 800, 300, 200)
    gov = max(c.utilization for c in r.checks)
    assert gov <= 0.90 and r.verdict == "PASS" and r.outputs["target_util"] == 0.90
    # one size step smaller must exceed the target (smallest B)
    smaller = pad_footing(fam, 800, 300, 200, B_m=r.outputs["B_m"] - 0.05)
    assert max(c.utilization for c in smaller.checks) > 0.90
    assert any("0.95" in a for a in r.assumptions)


def test_pad_autosize_unreachable_target_flagged():
    # very thin pad: shear governs and grows with B -> target unreachable by plan size
    r = pad_footing("US", 1500, 600, 300, cx_mm=300, cy_mm=300, h_mm=250, cover_mm=75)
    assert any("NOT reachable" in a for a in r.assumptions)
