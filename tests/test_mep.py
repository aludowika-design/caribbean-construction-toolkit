"""Tests for engine.mep. Expected values are hand-check formulas ("unverified" = no published
example value confirmed); no textbook citation is claimed unless stated."""
import json, math, subprocess, sys
from pathlib import Path
import pytest
from engine import mep

ROOT = Path(__file__).resolve().parents[1]


# --- electrical -------------------------------------------------------------
def test_3ph_current_hand_check():
    # unverified hand check: I = P/(sqrt3 V pf) = 10000/(1.732*400*0.8) = 18.04 A
    assert mep.circuit_current_A(10, 400, 0.8, 3) == pytest.approx(18.04, abs=0.01)


def test_1ph_current_and_vd_hand_check():
    # unverified hand check: I = 2300/(230*1.0)=10 A; VD = 2*10*0.0225*30/2.5*1/230 = 2.35 %
    I = mep.circuit_current_A(2.3, 230, 1.0, 1)
    assert I == pytest.approx(10.0)
    assert mep.voltage_drop_pct(I, 30, 2.5, 230, 1.0, 1) == pytest.approx(2.348, abs=0.01)


def test_load_schedule_and_us_125pct():
    data = {"family": "US", "V_3ph_V": 400, "V_1ph_V": 230,
            "circuits": [{"name": "AC", "P_kW": 10, "pf": 0.8, "phases": 3, "L_m": 30,
                          "category": "hvac"}]}
    r = mep.electrical_load_schedule(data)
    c = r.outputs["circuits"][0]
    assert c["breaker_A"] == 25  # 18.04*1.25 = 22.6 A -> 25 A
    assert c["cable_mm2"] >= 4   # Iz >= 25 A
    assert r.verdict in ("PASS", "CHECK")


def test_electrical_missing_inputs():
    r = mep.electrical_load_schedule({"family": "EC", "circuits": []})
    assert "V_3ph_V" in r.required_inputs and r.verdict == "CHECK"


# --- plumbing ---------------------------------------------------------------
def test_supply_velocity_hand_check():
    # unverified hand check: 1.0 L/s in DN32 (ID 35.1) -> v = 1.03 m/s <= 1.5
    dn, _, v = mep.size_supply_pipe(1.0, 1.5)
    assert dn == 32 and v == pytest.approx(1.033, abs=0.01)


def test_plumbing_apartment():
    # unverified: 2 WC(2.5)+2 lav(1)+2 shower(2)+1 sink(1.5) = 12.5 WSFU; DFU = 8+2+4+2 = 16
    r = mep.plumbing_sizing({"fixtures": {"wc_tank": 2, "lavatory": 2, "shower": 2,
                                          "kitchen_sink": 1}, "drain_slope_pct": 2})
    assert r.outputs["wsfu"] == 12.5 and r.outputs["dfu"] == 16
    assert r.outputs["drain_DN"] == 100 and r.outputs["vent_DN"] == 50


def test_plumbing_missing_slope():
    r = mep.plumbing_sizing({"fixtures": {"lavatory": 1}})
    assert "drain_slope_pct" in r.required_inputs


# --- hvac -------------------------------------------------------------------
def test_hvac_components_hand_check():
    # unverified hand check: wall 20*0.5*10=100 W; vent sens 1.23*10*8=98.4; vent lat
    # 3010*10*0.008=240.8; people 2*(75+55)=260; light 20*10=200; equip 20*10=200
    d = {"area_m2": 20, "t_out_C": 32, "t_in_C": 24, "w_out_kg_kg": 0.019, "w_in_kg_kg": 0.011,
         "walls": [{"A_m2": 20, "U_W_m2K": 0.5, "CLTD_K": 10}], "people": 2, "vent_Ls": 10,
         "safety_factor": 1.0}
    r = mep.hvac_cooling_load(d)
    total = 100 + 98.4 + 240.8 + 260 + 200 + 200
    assert r.outputs["total_kW"] == pytest.approx(total / 1000, abs=0.01)
    assert r.outputs["tons"] == pytest.approx(total / 3516.85, abs=0.01)


def test_hvac_missing_site_data():
    r = mep.hvac_cooling_load({"area_m2": 20})
    assert "t_out_C" in r.required_inputs and r.verdict == "CHECK"


def test_duct_equal_friction_hand_check():
    # unverified: friction chart reading ~1 m3/s at 1 Pa/m ≈ 450-500 mm round
    D = mep.duct_diameter_m(1.0, 1.0)
    assert 0.43 < D < 0.52
    assert mep.duct_friction_Pa_m(1.0, D) == pytest.approx(1.0, rel=1e-3)


# --- sprinkler --------------------------------------------------------------
def test_hazen_williams_hand_check():
    # unverified hand check of EN 12845 form: 1000 L/min, 80 mm, C=120
    p = 6.05e5 * 1000 ** 1.85 / (120 ** 1.85 * 80 ** 4.87)
    assert mep.hazen_williams_bar_per_m(1000, 80, 120) == pytest.approx(p)
    assert 0.005 < p < 0.02


def test_sprinkler_oh1_us():
    # unverified: OH1 6.1 mm/min x 139 m2 -> 12 heads @12.1 m2 -> 12*73.8 = 886 L/min
    r = mep.fire_sprinkler_layout({"family": "US", "hazard": "OH1", "supply_pressure_bar": 5,
                                   "rooms": [{"name": "Office", "L_m": 10, "W_m": 8}]})
    assert r.outputs["operating_heads"] == 12
    assert r.outputs["Q_sprinkler_Lmin"] == pytest.approx(886, abs=1)
    assert r.outputs["rooms"][0]["heads"] == 7  # max(ceil(80/12.1)=7, grid 3x2=6)
    

def test_sprinkler_en_and_missing():
    r = mep.fire_sprinkler_layout({"family": "EC", "hazard": "LH", "rooms": []})
    assert "supply_pressure_bar" in r.required_inputs
    with pytest.raises(ValueError):
        mep.fire_sprinkler_layout({"family": "EC", "hazard": "EH1", "rooms": [],
                                   "supply_pressure_bar": 5})


def test_cli(tmp_path):
    inp = tmp_path / "in.json"
    inp.write_text(json.dumps({"fixtures": {"lavatory": 2}, "drain_slope_pct": 1}))
    subprocess.run([sys.executable, str(ROOT / "engine/mep.py"), "plumbing", "--input", str(inp),
                    "--out", str(tmp_path)], check=True, cwd="/")
    md = (tmp_path / "mep_plumbing.md").read_text()
    assert "DRAFT" in md and "Assumptions" in md
