---
name: estimate
description: Price the BOQ into a cost estimate in USD and XCG.
argument-hint: <SLUG>
disable-model-invocation: true
model: haiku
---
# /estimate $ARGUMENTS

Delegate to cost-estimator (skill cost-estimate) using 06_boq/*.xlsx, data/unit_rates_SAMPLE.csv and data/exchange_rates.csv. List PLACEHOLDER rates as Required inputs. Output 07_cost/.

All outputs DRAFT-stamped with an Assumptions section; write only inside projects/<SLUG>/.
