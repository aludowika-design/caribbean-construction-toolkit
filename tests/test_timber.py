import pytest
from engine.timber import check_beam, udl_deflection_mm, uplift


def test_ec5_c24_joist_hand_check():
    # unverified: 47x200 C24, L=4 m, w=2 kN/m -> M=4 kNm, sigma=4e6/(47*200^2/6)=12.77 MPa;
    # fm,d = 0.8*24/1.3 = 14.77 MPa
    r = check_beam({"b_mm": 47, "h_mm": 200, "L_m": 4, "w_uls_kN_per_m": 2, "w_sls_kN_per_m": 1.4,
                    "grade": "C24"}, "EC")
    bend = r.checks[0]
    assert bend.demand == pytest.approx(12.77, abs=0.01)
    assert bend.capacity == pytest.approx(14.77, abs=0.01)


def test_deflection_formula():
    # unverified: 5wL^4/384EI, w=1, L=4 m, E=11000, I=47*200^3/12 -> 9.67 mm
    assert udl_deflection_mm(1, 4, 11000, 47 * 200 ** 3 / 12) == pytest.approx(9.67, abs=0.01)


def test_nds_beam_runs():
    r = check_beam({"b_mm": 38, "h_mm": 235, "L_m": 3.6, "w_uls_kN_per_m": 2, "w_sls_kN_per_m": 2,
                    "Fb_MPa": 6.2, "Fv_MPa": 1.2, "E_MPa": 9650, "CD": 1.0}, "US")
    assert len(r.checks) == 3


def test_uplift_per_post():
    # unverified hand check: W=0.8*1.2*20=19.2, G=0.3*20=6; net=1.5*19.2-0.9*6=23.4; /4 = 5.85 kN
    r = uplift({"q_wind_kPa": 0.8, "cp_net": -1.2, "roof_area_m2": 20, "n_posts": 4, "dead_kPa": 0.3,
                "connection_capacity_kN": 10}, "EC")
    assert r.outputs["uplift_per_post_kN"] == pytest.approx(5.85)
    assert r.verdict == "PASS"


def test_uplift_requires_site_wind():
    r = uplift({"cp_net": -1.2, "roof_area_m2": 20, "n_posts": 4, "dead_kPa": 0.3}, "US")
    assert "q_wind_kPa" in r.required_inputs and r.verdict == "CHECK"


def test_beam_missing_grade():
    r = check_beam({"b_mm": 47, "h_mm": 200, "L_m": 4, "w_uls_kN_per_m": 2, "w_sls_kN_per_m": 1}, "EC")
    assert r.required_inputs
