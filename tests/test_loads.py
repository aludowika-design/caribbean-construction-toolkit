"""Tests for engine/loads.py. Expected values are hand-checked (unverified
against published worked examples unless noted)."""
import json
import math
import subprocess
import sys
from pathlib import Path

import pytest

from engine import loads

ROOT = Path(__file__).resolve().parents[1]


def test_ec_combination_basic():
    # unverified hand-check: 1.35*10 + 1.5*5 = 21.0 (EN 1990 eq 6.10 form)
    c = loads.combinations("EC", 10.0, 5.0)
    assert c["ULS"]["6.10 1.35G+1.5Q"] == pytest.approx(21.0)
    assert c["SLS"]["quasi-permanent G+psi2Q"] == pytest.approx(11.5)


def test_us_combination_basic():
    # unverified hand-check: 1.2*10+1.6*5 = 20.0 ; 1.4*10 = 14 ; 0.9D+W uplift
    c = loads.combinations("US", 10.0, 5.0, W=-20.0)
    assert c["ULS"]["1.2D+1.6L+0.5Lr"] == pytest.approx(20.0)
    assert c["ULS"]["1.4D"] == pytest.approx(14.0)
    assert c["ULS"]["0.9D+1.0W"] == pytest.approx(-11.0)


def test_takedown_two_floors():
    # unverified hand-check: A=20 m2, roof g=5 q=1, floor g=6 q=2 -> G=220, Q=60
    floors = [{"name": "roof", "gk_kPa": 5, "qk_kPa": 1}, {"name": "L1", "gk_kPa": 6, "qk_kPa": 2}]
    res = loads.takedown_calc({"family": "EC", "floors": floors,
                               "columns": [{"id": "C1", "trib_area_m2": 20}]})
    foot = res.outputs["footing_loads"]["C1"]
    assert foot["G_kN"] == pytest.approx(220) and foot["Q_kN"] == pytest.approx(60)
    assert foot["ULS_kN"] == pytest.approx(1.35 * 220 + 1.5 * 60)


def test_ec_wind_terrain_II():
    # unverified hand-check: vb=26, z=10, cat II: kr=0.19, cr=0.19 ln(200)=1.0067
    q = loads.ec_peak_velocity_pressure(26.0, 10.0, "II")
    vm = 0.19 * math.log(200) * 26
    Iv = 1 / math.log(200)
    assert q["qp_kPa"] == pytest.approx((1 + 7 * Iv) * 0.5 * 1.25 * vm ** 2 / 1000)
    assert q["qp_kPa"] == pytest.approx(0.99, abs=0.02)  # ~ ce(10)~2.35 x qb 0.4225 (unverified)


def test_us_wind_exposure_C():
    # unverified hand-check: Kz(10 m, C) = 2.01(10/274.32)^(2/9.5) = 1.00
    q = loads.us_velocity_pressure(70.0, 10.0, "C")
    assert q["Kz"] == pytest.approx(1.00, abs=0.01)
    assert q["qz_kPa"] == pytest.approx(0.613 * q["Kz"] * 0.85 * 70 ** 2 / 1000)


def test_wind_missing_inputs():
    r = loads.wind_calc({"family": "US", "z_m": 10, "surfaces": []})
    assert "V_m_per_s" in r.required_inputs and r.verdict == "CHECK"


def test_uplift_fails_light_canopy():
    # unverified hand-check: 1.5*1.5*1.0*10 = 22.5 vs 0.5*10 = 5 -> FAIL
    r = loads.uplift_calc({"family": "EC", "q_kPa": 1.0, "c_net": -1.5, "area_m2": 10, "gk_kPa": 0.5})
    assert r.outputs["net_uplift_kN"] == pytest.approx(17.5)
    assert r.verdict == "FAIL"


def test_seismic_us_base_shear():
    # unverified hand-check: SDS=1.0, R=8, Ie=1 -> 0.125; T=0.0466*12^0.9=0.437; SD1/(T R)=0.172
    r = loads.seismic_calc({"family": "US", "SDS": 1.0, "SD1": 0.6, "R": 8, "Ie": 1.0,
                            "hn_m": 12, "W_kN": 10000, "TL_s": 8})
    assert r.outputs["Cs"] == pytest.approx(0.125)
    assert r.outputs["V_kN"] == pytest.approx(1250)


def test_seismic_ec_plateau():
    # unverified hand-check: T1=0.075*12^0.75=0.484 in plateau TB..TC (0.15..0.5)
    # Sd = 0.2*1.2*2.5/3.9 = 0.1538 g ; Fb = 0.1538*10000*0.85
    r = loads.seismic_calc({"family": "EC", "ag_g": 0.2, "S": 1.2, "TB_s": 0.15, "TC_s": 0.5,
                            "TD_s": 2.0, "q": 3.9, "H_m": 12, "W_kN": 10000})
    assert r.outputs["V_kN"] == pytest.approx(0.2 * 1.2 * 2.5 / 3.9 * 10000 * 0.85, rel=1e-3)


def test_seismic_missing_site_data():
    r = loads.seismic_calc({"family": "EC", "H_m": 12, "W_kN": 1000})
    assert "ag_g" in r.required_inputs


def test_bad_family():
    with pytest.raises(ValueError):
        loads.combinations("BS", 1, 1)


def test_load_table_marked_placeholder():
    rows = loads.load_table("EC")
    assert rows and all("placeholder" in r["status"] for r in rows)


def test_cli_wind(tmp_path):
    inp = tmp_path / "in.json"
    inp.write_text(json.dumps({"family": "EC", "vb0_m_per_s": 30, "z_m": 9, "terrain": "II",
                               "surfaces": [{"name": "roof F", "cpe": -2.5}], "cpi": 0.2}))
    subprocess.run([sys.executable, str(ROOT / "engine/loads.py"), "wind", "--input", str(inp),
                    "--out", str(tmp_path)], check=True, cwd="/")
    md = (tmp_path / "loads_wind.md").read_text()
    assert "DRAFT" in md and "Assumptions" in md


def test_seismic_us_from_Ss_S1_with_Fa_Fv():
    # unverified hand-check: SDS = 2/3 x 1.2 x 0.30 = 0.24; SD1 = 2/3 x 1.8 x 0.10 = 0.12
    base = {"family": "US", "Ss": 0.30, "S1": 0.10, "R": 3, "Ie": 1.0, "hn_m": 6.4,
            "W_kN": 1000, "TL_s": 8}
    r = loads.seismic_calc(base)
    assert any(x.startswith("Fa") for x in r.required_inputs)
    assert any(x.startswith("Fv") for x in r.required_inputs) and r.verdict == "CHECK"
    r = loads.seismic_calc({**base, "Fa": 1.2, "Fv": 1.8})
    assert r.outputs["SDS"] == pytest.approx(0.24) and r.outputs["SD1"] == pytest.approx(0.12)
    T = 0.0466 * 6.4 ** 0.9
    Cs = min(0.24 / 3, 0.12 / (T * 3))
    assert r.outputs["V_kN"] == pytest.approx(Cs * 1000, abs=0.01)
    assert r.verdict == "INFO"         # load value only, no design check
    # SDS given directly still wins over Ss/Fa
    r2 = loads.seismic_calc({**base, "SDS": 0.5, "SD1": 0.2})
    assert not r2.required_inputs and r2.outputs["SDS"] == 0.5


def test_us_wind_requires_edition_and_is_strength_level():
    base = {"family": "US", "V_m_per_s": 60, "z_m": 6.4, "exposure": "C",
            "surfaces": [{"name": "wall", "GCp": 0.8}]}
    r = loads.wind_calc(base)
    assert r.verdict == "CHECK" and r.required_inputs[0].startswith("asce7_edition")
    r = loads.wind_calc({**base, "asce7_edition": "7-16"})
    assert not r.required_inputs and r.outputs["pressure_basis"] == "strength-level (ASCE 7)"
    assert "strength-level (ASCE 7)" in r.title and "7-16" in r.outputs["kz_source"]
    assert not any("characteristic" in a.lower() and "not" not in a.lower() for a in r.assumptions)
    r = loads.wind_calc({**base, "asce7_edition": "7-22"})
    assert any(x.startswith("Kz") for x in r.required_inputs)
    r = loads.wind_calc({**base, "asce7_edition": "7-22", "Kz": 0.9})
    assert r.outputs["Kz"] == 0.9 and r.outputs["kz_source"] == "user Kz"
