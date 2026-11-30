---
name: excel-aggregate
description: Count/group/sum a big Excel sheet (thousands of rows: elements, BOQ lines, cost plans) without reading it into the conversation — reads it with openpyxl inside a script and prints at most 20 rows. Use when asked "how many per trade/level/kind", totals by group, or any aggregate over a big workbook in projects.
argument-hint: <workbook.xlsx> <sheet> --group COL [--sum COL]
---
# excel-aggregate
- Inputs: workbook path , sheet name, `--group COL` (+ optional `--group2`, `--sum`, `--where "COL=value"`).
- Run: `ca run ".../skills/excel-aggregate/aggregate.py" <workbook> <sheet> --group Trade --sum Budget`
- Output: ≤ 20 grouped rows in chat; full table in `output/excel_aggregate_*.json`.
- For a quick look at any other file use `ca peek <file> --sheet NAME --sum COL --by COL` instead.
