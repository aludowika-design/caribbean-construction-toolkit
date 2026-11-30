---
name: cost-estimate
description: Price a BOQ against data/unit_rates_SAMPLE.csv with contingency, overhead, profit, USD+XCG totals, S-curve, change-order logs. Use for cost estimates or budgets from a BOQ.
model: haiku
argument-hint: <SLUG> [element or notes]
---
## When to use
Price a BOQ against data/unit_rates_SAMPLE.csv with contingency, overhead, profit, USD and XCG totals and an S-curve cash flow, plus change-order logs; use when the user asks for a cost estimate or budget from a BOQ.

## Required inputs
boq_xlsx path; contingency_pct, overhead_pct, profit_pct (user inputs); n_periods for cash flow. Rates in data/unit_rates_SAMPLE.csv (PLACEHOLDER rates are listed, never invented).
Never assume site data; anything missing is reported under Required inputs (verdict CHECK). See example_input.json.

## Steps
1. Write the input JSON (start from `.claude/skills/cost-estimate/example_input.json`).
2. Run `ca run engine/cost.py estimate --input <json> --out <project>/07_cost`
3. Hand the results to the checker subagent before reporting.
4. Report outputs and any Required inputs to the user.

## Output files
<boq>_estimate.xlsx (Estimate, CashFlow, Assumptions), .json, .md. change-orders command writes change_orders.json. All carry the DRAFT stamp and an Assumptions section/sheet.

## Limitations
Mark-ups compound; sine S-curve only; FX from data/exchange_rates.csv. DRAFT only — must be reviewed and sealed by a licensed professional engineer.

Arguments: `$ARGUMENTS` — first word = project SLUG in projects/ (ask if missing), rest = element or notes.
