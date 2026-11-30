import math
import pytest
from engine.pavement import required_SN, flexible, rigid, westergaard_stresses_MPa, radius_of_relative_stiffness_m, main


def test_aashto_nomograph_example():
    # AASHTO Guide for Design of Pavement Structures 1993, flexible nomograph example:
    # W18=5e6, R=95% (ZR=-1.645), S0=0.35, MR=5000 psi, dPSI=1.9 -> SN = 5.0
    assert required_SN(5e6, -1.645, 0.35, 1.9, 5000) == pytest.approx(5.0, abs=0.1)


def test_flexible_layer_sum():
    # unverified: hand-check SN = sum a D m with D in inches
    layers = [{"name": "AC", "D_mm": 100, "a": 0.44}, {"name": "Base", "D_mm": 250, "a": 0.14, "m": 1.0},
              {"name": "Subbase", "D_mm": 200, "a": 0.11, "m": 0.9}]
    r = flexible(1e6, 5, layers)
    exp = 0.44 * 100 / 25.4 + 0.14 * 250 / 25.4 + 0.11 * 200 / 25.4 * 0.9
    assert r.outputs["SN_provided"] == pytest.approx(exp, abs=1e-3) and r.outputs["MR_psi"] == 7500


def test_westergaard_interior_hand_check():
    # unverified: Westergaard interior formula (Huang, Pavement Analysis and Design, ch.4 form)
    P, a, h, E, nu, k = 40, 0.15, 0.2, 28000, 0.15, 50
    l = radius_of_relative_stiffness_m(E, h, nu, k)
    b = math.sqrt(1.6 * a ** 2 + h ** 2) - 0.675 * h
    exp = 3 * 0.04 * 1.15 / (2 * math.pi * h ** 2) * (math.log(l / b) + 0.6159)
    s = westergaard_stresses_MPa(P, a, h, E, nu, k)
    assert s["interior"] == pytest.approx(exp) and s["edge"] > s["interior"]


@pytest.mark.parametrize("fam", ["EC", "US"])
def test_rigid_driveway(fam):
    r = rigid(40, 700, 200, 50, 30, family=fam)
    assert r.checks and r.outputs["f_flex_MPa"] > 3


def test_missing_inputs():
    assert rigid(40, 700, 200, None, 30).required_inputs == ["k_MN_per_m3"]
    assert set(flexible(None, None, []).required_inputs) == {"W18", "cbr_pct"}


def test_cli(tmp_path):
    inp = tmp_path / "in.json"
    inp.write_text('{"P_kN": 40, "tyre_kPa": 700, "h_mm": 150, "k_MN_per_m3": 40, "fck_MPa": 30}')
    assert main(["rigid", "--input", str(inp), "--out", str(tmp_path)]) == 0
    assert "DRAFT" in (tmp_path / "pavement_rigid.md").read_text()
