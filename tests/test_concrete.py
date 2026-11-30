"""Tests for engine/concrete.py. Expected values are hand-check formula results (unverified
against published textbook answers unless stated)."""
import json
import math
import subprocess
import sys
from pathlib import Path

import pytest

from engine import concrete as rc

ROOT = Path(__file__).resolve().parents[1]


# --- beam flexure -----------------------------------------------------------
def test_ec_singly_reinforced_As_req():
    # Textbook-style EC2 design (Mosley & Bungey design form) - unverified, hand-check:
    # K = 185e6/(300*440^2*30) = 0.1062; z = d(0.5+sqrt(0.25-K/1.134)) = 394.0; As = M/(0.87 fyk z)
    r = rc.ec_flexure_As_req_mm2(185, 300, 440, 30, 500)
    assert r["K"] == pytest.approx(0.1062, abs=1e-4)
    assert r["z_mm"] == pytest.approx(394.0, abs=0.5)
    assert r["As_req_mm2"] == pytest.approx(185e6 / (0.87 * 500 * 394.0), rel=2e-3)


def test_aci_rectangular_phiMn():
    # ACI 318 Whitney block worked example - unverified, hand-check:
    # a = 1530*420/(0.85*28*300) = 90 mm; Mn = 1530*420*(500-45) = 292.4 kNm; tension-controlled
    r = rc.aci_flexure_phiMn_kNm(1530, 300, 500, 28, 420)
    assert r["a_mm"] == pytest.approx(90.0, abs=0.1)
    assert r["Mn_kNm"] == pytest.approx(292.38, abs=0.05)
    assert r["phi"] == 0.90


def test_aci_tbeam_flange_exceeded():
    # unverified hand-check: Cf = 0.85*28*(800-300)*100 = 1190 kN; T = 6000*420 = 2520 kN
    r = rc.aci_flexure_phiMn_kNm(6000, 800, 600, 28, 420, bw_mm=300, hf_mm=100)
    a = (2520e3 - 1190e3) / (0.85 * 28 * 300)
    assert r["a_mm"] == pytest.approx(a, rel=1e-6)


def test_ec_shear_vrdc():
    # EC2 VRd,c hand-check (unverified): k = 1+sqrt(200/440) = 1.674
    r = rc.ec_shear(150, 300, 440, 30, 1470, 500, None, None)
    rho = 1470 / (300 * 440)
    v = 0.12 * 1.674 * (100 * rho * 30) ** (1 / 3)
    assert r["k"] == pytest.approx(1.674, abs=1e-3)
    assert r["VRdc_kN"] == pytest.approx(v * 300 * 440 / 1e3, rel=1e-3)


def test_aci_shear_vc():
    # ACI simplified Vc = 0.17 sqrt(fc') bw d (hand-check, unverified)
    r = rc.aci_shear(200, 300, 500, 28, 420, 157, 200)
    assert r["Vc_kN"] == pytest.approx(0.17 * math.sqrt(28) * 300 * 500 / 1e3, rel=1e-6)
    assert r["Vs_kN"] == pytest.approx(157 * 420 * 500 / 200 / 1e3, rel=1e-6)


def _beam(family="EC", **kw):
    p = {"family": family, "b_mm": 300, "h_mm": 500, "fc_MPa": 30, "fy_MPa": 500,
         "M_Ed_kNm": 150, "V_Ed_kN": 120, "bar_dia_mm": 20, "n_bars": 4, "exposure": "XS1",
         "M_sls_kNm": 90, "Asw_mm2": 157, "s_mm": 200, "bar_spacing_mm": 80}
    p.update(kw)
    return rc.design_beam(p)


def test_beam_both_families_run():
    assert _beam("EC").checks
    assert _beam("US", exposure="weather_bar_ge_19", fc_MPa=28, fy_MPa=420).checks


def test_beam_missing_exposure_required():
    r = _beam(exposure=None)
    assert "exposure" in r.required_inputs and r.verdict == "CHECK"


def test_cover_marine_ec():
    c, _ = rc.nominal_cover("EC", "XS3")
    assert c == 55.0


def test_aci_crack_spacing():
    # 380(280/280) - 2.5*50 = 255; 300 -> 255 (hand-check)
    assert rc.aci_max_bar_spacing_mm(280, 50) == pytest.approx(255)


# --- column -----------------------------------------------------------------
def test_column_squash_load_ec():
    # unverified hand-check: N0 = 0.567*30*(90000-2513) + 400*2513
    r = rc.column_interaction("EC", 300, 300, [(45, 1256.6), (255, 1256.6)], 30, 500)
    As = 2513.3
    N0 = (0.567 * 30 * (90000 - As) + 400 * As) / 1e3
    assert max(q["N_kN"] for q in r) == pytest.approx(N0, rel=1e-3)


def test_column_slender_flag():
    p = {"family": "EC", "b_mm": 300, "h_mm": 300, "fc_MPa": 30, "fy_MPa": 500, "N_Ed_kN": 1000,
         "M_Ed_kNm": 60, "bar_dia_mm": 20, "n_bars_per_face": 2, "exposure": "XC1", "l0_m": 6}
    r = rc.design_column(p)
    assert r.outputs["slender"] and r.verdict == "CHECK"
    r2 = rc.design_column({**p, "family": "US", "exposure": "interior_beam_column", "l0_m": 1.5})
    assert not r2.outputs["slender"]


def test_column_missing_l0():
    r = rc.design_column({"family": "US"})
    assert "l0_m" in r.required_inputs


# --- slab -------------------------------------------------------------------
def test_two_way_square_coeff():
    # Grashof-Rankine square panel: alpha = 1/16 each way (hand-check)
    ax, ay = rc.two_way_simple_coeffs(4, 4)
    assert ax == pytest.approx(0.0625) and ay == pytest.approx(0.0625)


def test_ec_span_depth_low_rho():
    # EC2 eq 7.16a with rho = rho0 (fck=25): L/d = K(11 + 1.5*5) = 18.5 (hand-check)
    assert rc.ec_span_depth_limit(0.005, 25, 1.0) == pytest.approx(18.5)


def test_slab_one_way_us_hmin():
    r = rc.design_slab({"family": "US", "h_mm": 150, "fc_MPa": 28, "fy_MPa": 420,
                        "w_uls_kN_per_m2": 12, "lx_m": 4, "bar_dia_mm": 12, "bar_spacing_mm": 200,
                        "exposure": "interior_slab_wall"})
    chk = [c for c in r.checks if c.name.startswith("Deflection")][0]
    assert chk.demand == pytest.approx(4000 / 20 * (0.4 + 420 / 700))
    assert r.outputs["M_Ed_kNm_per_m"] == pytest.approx(24.0)


# --- pool -------------------------------------------------------------------
POOL = {"family": "EC", "H_wall_m": 1.8, "t_wall_mm": 250, "t_floor_mm": 250, "pool_length_m": 10,
        "pool_width_m": 5, "fc_MPa": 35, "fy_MPa": 500, "bar_dia_mm": 12, "bar_spacing_mm": 150,
        "exposure": "XS1", "soil_unit_weight_kN_per_m3": 18, "soil_Ka": 0.33,
        "groundwater_depth_below_ground_m": 0.5}


def test_pool_water_moment():
    # Hydrostatic cantilever M = gamma_w H^3/6 (hand-check)
    a = rc.pool_wall_actions(2.0, 18, 0.33, 10.0)
    assert a["M_full_kNm"] == pytest.approx(9.81 * 8 / 6)
    assert a["M_empty_kNm"] == pytest.approx(0.33 * 18 * 8 / 6)


def test_pool_flotation_fails_high_gw():
    r = rc.design_pool(POOL)
    f = [c for c in r.checks if c.name.startswith("Flotation")][0]
    # uplift on OUTER footprint (10 + 2x0.25) x (5 + 2x0.25), head 1.8 + 0.25 - 0.5 = 1.55 m
    assert f.demand == pytest.approx(9.81 * 1.55 * 10.5 * 5.5, rel=1e-6) and f.verdict == "FAIL"


def test_pool_requires_groundwater():
    p = dict(POOL)
    p["groundwater_depth_below_ground_m"] = None
    r = rc.design_pool(p)
    assert "groundwater_depth_below_ground_m" in r.required_inputs


def test_cli(tmp_path):
    inp = tmp_path / "in.json"
    inp.write_text(json.dumps(POOL))
    subprocess.run([sys.executable, str(ROOT / "engine/concrete.py"), "pool", "--input", str(inp),
                    "--out", str(tmp_path)], check=True, cwd="/")
    md = (tmp_path / "pool_shell.md").read_text()
    assert "DRAFT" in md and "Assumptions" in md


# --- durability exposure (US) / second order (fixes from Demo A) -------------------------
def test_aci_durability_class_separate_from_cover():
    # 'C2' as cover condition -> explanatory error; as durability_exposure -> recorded
    with pytest.raises(ValueError, match="DURABILITY exposure class"):
        _beam("US", exposure="C2", fc_MPa=28, fy_MPa=420)
    r = _beam("US", exposure="weather_bar_ge_19", fc_MPa=28, fy_MPa=420,
              durability_exposure=["F0", "S1", "W1", "C2"], fc_min_durability_MPa=35)
    assert r.outputs["durability_exposure"] == ["F0", "S1", "W1", "C2"]
    assert any("clause to be verified" in a and "C2" in a for a in r.assumptions)
    chk = [c for c in r.checks if c.name.startswith("Durability f'c")][0]
    assert chk.verdict == "FAIL"   # 35 > 28 user-supplied limit
    with pytest.raises(ValueError):
        _beam("US", exposure="weather_bar_ge_19", fc_MPa=28, fy_MPa=420, durability_exposure="C9")
    assert _beam("EC", exposure="XS1").checks           # EC X-classes unchanged
    assert rc.nominal_cover("EC", "XD2")[0] == 50.0


def test_aci_moment_magnifier_hand_check():
    # unverified hand-check: Ec = 4700 sqrt(28); Ig = 300^4/12; EI = 0.4 Ec Ig / 1.6;
    # Pc = pi^2 EI / 4000^2; delta = 1/(1 - 1000/(0.75 Pc)); M2 = max(50, 1000(15+9)/1e3 = 24)
    Ec = 4700 * math.sqrt(28)
    EI = 0.4 * Ec * 300 ** 4 / 12 / 1.6
    Pc = math.pi ** 2 * EI / 4000 ** 2 / 1e3
    delta = 1 / (1 - 1000 / (0.75 * Pc))
    mm = rc.aci_moment_magnifier_nonsway(1000, 50, 300, 300, 4000, Ec, 0.6, 1.0)
    assert mm["Pc_kN"] == pytest.approx(Pc) and mm["delta_ns"] == pytest.approx(delta)
    assert mm["Mc_kNm"] == pytest.approx(delta * 50)
    assert rc.aci_moment_magnifier_nonsway(10, 0.1, 300, 300, 4000, Ec, 0.6, Cm=0.6)["delta_ns"] == 1.0
    p = {"family": "US", "b_mm": 300, "h_mm": 300, "fc_MPa": 28, "fy_MPa": 420, "N_Ed_kN": 1000,
         "M_Ed_kNm": 50, "bar_dia_mm": 20, "n_bars_per_face": 3, "exposure": "interior_beam_column",
         "k": 1.0, "lu_m": 4.0, "braced": True}
    r = rc.design_column(p)
    assert r.outputs["slender"] and "beta_dns" in r.required_inputs[0]
    r = rc.design_column({**p, "beta_dns": 0.6})
    mag = [c for c in r.checks if c.name.startswith("Magnified")][0]
    assert mag.demand == pytest.approx(delta * 50) and not r.required_inputs


def test_sway_column_needs_second_order_moment():
    p = {"family": "US", "b_mm": 300, "h_mm": 300, "fc_MPa": 28, "fy_MPa": 420, "N_Ed_kN": 170,
         "M_Ed_kNm": 44, "bar_dia_mm": 16, "n_bars_per_face": 3, "exposure": "weather_bar_le_16",
         "cover_mm": 50, "l0_m": 3.24, "braced": False}
    r = rc.design_column(p)
    assert any(x.startswith("M_second_order_kNm") for x in r.required_inputs)
    r2 = rc.design_column({**p, "M_second_order_kNm": 52})
    assert not r2.required_inputs and any(c.name.startswith("Second-order") for c in r2.checks)


def test_ec_nominal_curvature_hand_check():
    # unverified hand-check of EC2 nominal curvature formulas, 300x300, d = 250, 4H20 (2 per face)
    N, l0, lam, phi = 1000.0, 6000.0, 6000 / (300 / math.sqrt(12)), 2.0
    As, fcd, fyd = 4 * math.pi * 100, 0.85 * 30 / 1.5, 500 / 1.15
    n, om = N * 1e3 / (90000 * fcd), As * fyd / (90000 * fcd)
    Kr = min((1 + om - n) / (1 + om - 0.4), 1.0)
    Kphi = max(1 + (0.35 + 30 / 200 - lam / 150) * phi, 1.0)
    e2 = Kr * Kphi * (fyd / 200000) / (0.45 * 250) * l0 ** 2 / 10
    nc = rc.ec_nominal_curvature(N, 60, 300, 300, 250, As, 30, 500, l0, lam, phi)
    assert nc["e2_mm"] == pytest.approx(e2) and nc["M_Ed2_kNm"] == pytest.approx(60 + N * e2 / 1e3)
    p = {"family": "EC", "b_mm": 300, "h_mm": 300, "fc_MPa": 30, "fy_MPa": 500, "N_Ed_kN": 1000,
         "M_Ed_kNm": 60, "bar_dia_mm": 20, "n_bars_per_face": 2, "exposure": "XC1", "l0_m": 6,
         "link_dia_mm": 10, "cover_mm": 30}
    assert "phi_ef" in rc.design_column(p).required_inputs[0]
    r = rc.design_column({**p, "phi_ef": 2.0})
    assert any(c.name.startswith("Second-order M_Ed") for c in r.checks) and not r.required_inputs
    assert r.outputs["e2_mm"] == pytest.approx(e2, abs=0.1)   # d = 300-30-10-10 = 250


def test_concrete_cli_name(tmp_path):
    inp = tmp_path / "c.json"
    inp.write_text(json.dumps({"id": "C1", "family": "EC", "b_mm": 300, "h_mm": 300, "fc_MPa": 30,
                               "fy_MPa": 500, "N_Ed_kN": 500, "M_Ed_kNm": 20, "bar_dia_mm": 16,
                               "n_bars_per_face": 2, "exposure": "XC1", "l0_m": 2.5,
                               "assumptions": ["demo"]}))
    rc.main(["column", "--input", str(inp), "--out", str(tmp_path), "--name", "C1_rerun"])
    d = json.loads((tmp_path / "C1_rerun.json").read_text())
    assert "demo" in d["assumptions"] and not (tmp_path / "C1.json").exists()


def test_pool_flotation_outer_footprint_and_gw_cases():
    # inner 8 x 4 m, 250 mm walls -> outer 8.5 x 4.5 m; GWL 1.0 m below grade and at grade (flood)
    p = {"family": "US", "H_wall_m": 1.5, "t_wall_mm": 250, "t_floor_mm": 250, "pool_length_m": 8,
         "pool_width_m": 4, "fc_MPa": 28, "fy_MPa": 420, "bar_dia_mm": 12, "bar_spacing_mm": 150,
         "exposure": "weather_bar_le_16", "cover_mm": 50, "soil_unit_weight_kN_per_m3": 18,
         "soil_Ka": 0.33, "groundwater_depth_below_ground_m": 1.0, "flotation_FS": 1.25}
    r = rc.design_pool(p)
    cases = r.outputs["flotation_cases"]
    assert set(cases) == {"design GWL", "flood / high tide", "construction stage (before backfill)"}
    d, f = cases["design GWL"], cases["flood / high tide"]
    assert (d["L_out_m"], d["B_out_m"]) == (8.5, 4.5)
    assert d["U_kN"] == pytest.approx(9.81 * 0.75 * 8.5 * 4.5, abs=0.01)     # head 1.75 - 1.0
    assert f["U_kN"] == pytest.approx(9.81 * 1.75 * 8.5 * 4.5, abs=0.01)     # at grade
    # walls (8.5 x 4.5 - 8 x 4) x 1.5 x 25; floor 8.5 x 4.5 x 0.25 x 25
    assert d["G_kN"] == pytest.approx((38.25 - 32) * 1.5 * 25 + 38.25 * 0.25 * 25, abs=0.01)
    flot = [c for c in r.checks if c.name.startswith("Flotation")]
    assert len(flot) == 3 and flot[1].demand == pytest.approx(1.25 * f["U_kN"], abs=0.02)
    # toe projection: soil on toe only in service cases, not at construction stage
    r2 = rc.design_pool({**p, "floor_toe_m": 0.3})
    c2 = r2.outputs["flotation_cases"]
    assert c2["design GWL"]["L_out_m"] == pytest.approx(9.1)
    assert c2["design GWL"]["W_soil_kN"] > 0 and c2["construction stage (before backfill)"]["W_soil_kN"] == 0
