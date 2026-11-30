import math
import pytest
from engine import cost, quantities as q
from engine.common import fx_rate

RATES = {"A": {"rate_usd_per_unit": 100.0}, "B": {"rate_usd_per_unit": 2.0}, "P": {"rate_usd_per_unit": None}}


def test_markups_compound_hand_check():
    # unverified hand-check: direct 10*100 + 500*2 = 2000; cont 10% = 200; OH 10% of 2200 = 220;
    # profit 5% of 2420 = 121; total 2541
    res = cost.price_boq([{"code": "A", "qty": 10, "unit": "m3"}, {"code": "B", "qty": 500, "unit": "kg"}],
                         RATES, 10, 10, 5)
    assert res.outputs["direct"]["USD"] == 2000
    assert res.outputs["total"]["USD"] == pytest.approx(2541)
    assert res.outputs["total"]["XCG"] == pytest.approx(2541 * fx_rate(), abs=0.01)
    assert not res.required_inputs


def test_placeholder_rate_and_missing_markups_flagged():
    res = cost.price_boq([{"code": "P", "qty": 5, "unit": "m2"}], RATES)
    assert res.verdict == "CHECK"
    assert len(res.required_inputs) == 4 and res.outputs["total"]["USD"] == 0


def test_s_curve_properties():
    # unverified: sine S-curve reaches total, half at mid-point
    c = cost.s_curve(1000, 10)
    assert c[-1]["cumulative_usd"] == pytest.approx(1000)
    assert c[4]["cumulative_usd"] == pytest.approx(500)
    assert sum(x["spend_usd"] for x in c) == pytest.approx(1000, abs=0.05)


def test_estimate_from_boq_with_placeholder_csv(tmp_path):
    boq = q.write_boq_xlsx([{"item": 1, "code": "CON-C30", "description": "c", "unit": "m3", "qty": 3}],
                           tmp_path / "boq.xlsx", ["a"])
    p = cost.estimate_from_boq(boq, tmp_path / "07_cost")
    assert p.exists() and p.name == "boq_estimate.xlsx"
    assert (tmp_path / "07_cost" / "boq_estimate.md").read_text().count("Required inputs")


def test_change_order_log():
    log = cost.change_order_log([{"id": "CO1", "amount_usd": 100, "status": "approved"},
                                 {"id": "CO2", "amount_usd": 50, "status": "pending"},
                                 {"id": "CO3", "amount_usd": 25, "status": "approved"}])
    assert log["by_status_usd"] == {"approved": 125, "pending": 50}
