import math
import pytest
from engine.steel import aisc_fcr, check_member, ec3_chi


def test_ec3_ipe300_bending_hand_check():
    # unverified: hand-check Mc,Rd = Wpl fy = 628.4e3 * 275 = 172.8 kNm (cf. SCI P363 tables)
    r = check_member({"section": "IPE300", "fy_MPa": 275, "L_m": 6, "M_kNm": 150, "V_kN": 100}, "EC")
    assert r.outputs["Mc_Rd_kNm"] == pytest.approx(172.8, rel=1e-3)
    assert r.verdict == "PASS"


def test_ec3_chi_curve_b():
    # unverified: EC3 curve b at lambda_bar=1.0 -> chi ~ 0.597 (standard buckling table value)
    assert ec3_chi(1.0, 0.34) == pytest.approx(0.597, abs=2e-3)


def test_aisc_fcr_inelastic_hand_check():
    # unverified: E3-2 hand check, Fy=345, KL/r=80 -> Fe=308.4, Fcr=0.658^(345/308.4)*345
    fe = math.pi ** 2 * 200000 / 80 ** 2
    assert aisc_fcr(345, 80) == pytest.approx(0.658 ** (345 / fe) * 345, rel=1e-6)


def test_aisc_w10x33_column_combined():
    # unverified: phiMn = 0.9*345*636e3 = 197.5 kNm hand check
    r = check_member({"section": "W10x33", "fy_MPa": 345, "L_m": 4, "N_kN": 500, "M_kNm": 80}, "US")
    assert r.outputs["phiMn_kNm"] == pytest.approx(197.5, rel=1e-3)
    assert any(c.name == "Combined P+M" for c in r.checks)


def test_missing_inputs():
    r = check_member({"section": "IPE200"}, "EC")
    assert "fy_MPa" in r.required_inputs and r.verdict == "CHECK"


def test_bad_family():
    with pytest.raises(ValueError):
        check_member({}, "XX")
