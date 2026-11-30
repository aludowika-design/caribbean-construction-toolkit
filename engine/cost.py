"""Toolkit engine: cost (BOQ pricing, mark-ups, USD/XCG totals, S-curve, change orders).

DRAFT — must be reviewed and sealed by a licensed professional engineer before construction.

CLI:
  python engine/cost.py estimate      --input {"boq_xlsx": "...", "contingency_pct": 10, ...} --out <dir>
  python engine/cost.py change-orders --input {"change_orders": [...]} --out <dir>
Rates come only from data/unit_rates.csv if you created one, else from data/unit_rates_SAMPLE.csv
(example values, NOT real prices): columns rate_usd, optional rate_xcg. PLACEHOLDER rates are
never priced: they are listed as required inputs.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.common import (DATA, DRAFT_STAMP, CalcResult, add_name_arg, fx_rate,  # noqa: E402
                           load_input_with_assumptions, read_csv, usd_xcg)
from engine.quantities import read_boq_xlsx  # noqa: E402


SAMPLE_NOTE = "SAMPLE rates — example values, not real prices"


def rates_csv_name() -> str:
    """data/unit_rates.csv if the user created one, else the shipped data/unit_rates_SAMPLE.csv."""
    return "unit_rates.csv" if (DATA / "unit_rates.csv").exists() else "unit_rates_SAMPLE.csv"


def rates_are_sample(csv_name: str | None = None) -> bool:
    return (csv_name or rates_csv_name()).endswith("_SAMPLE.csv")


def rates_label(csv_name: str | None = None) -> str:
    return f"data/{csv_name or rates_csv_name()}"


def load_rates(csv_name: str | None = None) -> dict[str, dict]:
    """Rates keyed by code. Value 'rate_usd_per_unit' is None if PLACEHOLDER/blank.

    If rate_usd is missing but a rate_xcg column holds a number, it is converted with fx_rate.
    """
    out = {}
    for row in read_csv(csv_name or rates_csv_name()):
        usd = _num(row.get("rate_usd"))
        if usd is None:
            xcg = _num(row.get("rate_xcg"))
            usd = xcg / fx_rate() if xcg is not None else None
        out[row["code"]] = {**row, "rate_usd_per_unit": usd}
    return out


def _num(v) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def price_boq(rows: list[dict], rates: dict[str, dict], contingency_pct: float | None = None,
              overhead_pct: float | None = None, profit_pct: float | None = None) -> CalcResult:
    """Price BOQ rows; mark-ups are user inputs (missing -> required_inputs, priced at 0)."""
    res = CalcResult("Cost estimate", "N/A", {"n_items": len(rows), "contingency_pct": contingency_pct,
                     "overhead_pct": overhead_pct, "profit_pct": profit_pct})
    res.assumptions += [
        f"Rates from {rates_label()} only; PLACEHOLDER items excluded from totals.",
        "Mark-ups compound: contingency on direct cost, overhead on (direct+contingency), "
        "profit on (direct+contingency+overhead).",
        f"USD->XCG at {fx_rate()} from data/exchange_rates.csv.",
    ]
    if rates_are_sample():
        res.assumptions.append(SAMPLE_NOTE)
    priced, direct = [], 0.0
    for r in rows:
        code, qty = str(r.get("code") or ""), float(r.get("qty") or 0)
        rate = rates.get(code, {}).get("rate_usd_per_unit")
        amount = None
        if rate is None:
            res.required_inputs.append(f"unit rate for {code or r.get('description')} "
                                       f"({r.get('unit')}) in {rates_label()}")
        else:
            amount = qty * rate
            direct += amount
        priced.append({**r, "rate_usd": rate, "amount_usd": None if amount is None else round(amount, 2)})
    pct = {}
    for name, v in (("contingency_pct", contingency_pct), ("overhead_pct", overhead_pct),
                    ("profit_pct", profit_pct)):
        if v is None:
            res.required_inputs.append(name)
        pct[name] = v or 0.0
    cont = direct * pct["contingency_pct"] / 100
    ovh = (direct + cont) * pct["overhead_pct"] / 100
    prof = (direct + cont + ovh) * pct["profit_pct"] / 100
    total = direct + cont + ovh + prof
    res.steps += [f"Direct cost = {direct:,.2f} USD", f"Contingency = {cont:,.2f} USD",
                  f"Overhead = {ovh:,.2f} USD", f"Profit = {prof:,.2f} USD", f"Total = {total:,.2f} USD"]
    res.outputs = {"items": priced, "direct": usd_xcg(direct), "contingency": usd_xcg(cont),
                   "overhead": usd_xcg(ovh), "profit": usd_xcg(prof), "total": usd_xcg(total)}
    return res


def s_curve(total_usd: float, n_periods: int) -> list[dict]:
    """Cumulative cash flow using a sine-shaped S-curve: C(t) = total * (1 - cos(pi t/T))/2."""
    out, prev = [], 0.0
    for t in range(1, n_periods + 1):
        cum = total_usd * (1 - math.cos(math.pi * t / n_periods)) / 2
        out.append({"period": t, "spend_usd": round(cum - prev, 2), "cumulative_usd": round(cum, 2),
                    "cumulative_xcg": round(cum * fx_rate(), 2)})
        prev = cum
    return out


def change_order_log(orders: list[dict]) -> dict:
    """orders: id, description, amount_usd, status (approved/pending/rejected)."""
    by_status: dict[str, float] = {}
    for o in orders:
        by_status[o.get("status", "pending")] = by_status.get(o.get("status", "pending"), 0.0) + \
            float(o["amount_usd"])
    return {"orders": orders, "by_status_usd": {k: round(v, 2) for k, v in by_status.items()},
            "approved_total": usd_xcg(by_status.get("approved", 0.0))}


def write_estimate_xlsx(res: CalcResult, curve: list[dict], path: Path) -> Path:
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Estimate"
    ws.append([DRAFT_STAMP])
    cols = ["item", "code", "description", "unit", "qty", "rate_usd", "amount_usd"]
    ws.append(cols)
    for r in res.outputs["items"]:
        ws.append([r.get(c) for c in cols])
    ws.append([])
    for k in ("direct", "contingency", "overhead", "profit", "total"):
        ws.append([k, None, None, None, None, "USD", res.outputs[k]["USD"], "XCG", res.outputs[k]["XCG"]])
    wc = wb.create_sheet("CashFlow")
    wc.append([DRAFT_STAMP])
    wc.append(["period", "spend_usd", "cumulative_usd", "cumulative_xcg"])
    for c in curve:
        wc.append([c["period"], c["spend_usd"], c["cumulative_usd"], c["cumulative_xcg"]])
    wa = wb.create_sheet("Assumptions")
    wa.append([DRAFT_STAMP])
    for a in res.assumptions:
        wa.append([a])
    if res.required_inputs:
        wa.append([])
        wa.append(["Required inputs"])
        for r in res.required_inputs:
            wa.append([r])
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


def estimate_from_boq(boq_xlsx: Path, out_dir: Path, contingency_pct: float | None = None,
                      overhead_pct: float | None = None, profit_pct: float | None = None,
                      n_periods: int = 12, stem: str | None = None,
                      extra_assumptions: list[str] | None = None) -> Path:
    """Price a BOQ workbook and write <stem>.xlsx/.json/.md to out_dir (default stem
    '<boq stem>_estimate'); returns xlsx path."""
    out_dir = Path(out_dir)
    res = price_boq(read_boq_xlsx(Path(boq_xlsx)), load_rates(), contingency_pct, overhead_pct,
                    profit_pct)
    res.inputs["boq_xlsx"] = str(boq_xlsx)
    res.add_assumptions(extra_assumptions)
    curve = s_curve(res.outputs["total"]["USD"], n_periods)
    res.outputs["cash_flow"] = curve
    stem = stem or f"{Path(boq_xlsx).stem}_estimate"
    res.save(out_dir, stem)
    return write_estimate_xlsx(res, curve, out_dir / f"{stem}.xlsx")


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Toolkit cost engine")
    p.add_argument("command", choices=["estimate", "change-orders"])
    p.add_argument("--input", required=True)
    p.add_argument("--out", required=True)
    add_name_arg(p)
    a = p.parse_args(argv)
    d, extra = load_input_with_assumptions(a.input)
    out = Path(a.out)
    if a.command == "estimate":
        print(estimate_from_boq(Path(d["boq_xlsx"]), out, d.get("contingency_pct"),
                                d.get("overhead_pct"), d.get("profit_pct"), d.get("n_periods", 12),
                                a.name, extra))
    else:
        log = change_order_log(d["change_orders"])
        log["stamp"] = DRAFT_STAMP
        log["assumptions"] = ["Amounts in USD as entered; XCG via data/exchange_rates.csv."] + extra
        out.mkdir(parents=True, exist_ok=True)
        path = out / f"{a.name or 'change_orders'}.json"
        path.write_text(json.dumps(log, indent=2))
        print(path)


if __name__ == "__main__":
    main()
