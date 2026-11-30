"""excel-aggregate: group/count/sum a big Excel sheet with openpyxl, inside code.

  ca run skills/excel-aggregate/aggregate.py <workbook.xlsx> <sheet> --group COL [--group2 COL] [--sum COL] [--where "COL=value"]

Reads the whole sheet in the script, prints <= 20 rows,
saves the full table to output/.
"""
import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def read_all(path: str, sheet: str) -> list[list]:
    """Read the whole sheet (read-only openpyxl) inside the script."""
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        return [list(r) for r in wb[sheet].iter_rows(values_only=True)]
    finally:
        wb.close()


def show(rows: list[dict], name: str = "excel_aggregate", limit: int = 20) -> None:
    """Print at most `limit` rows; save the full table to output/<name>_<n>.json."""
    out = ROOT / "output"
    out.mkdir(exist_ok=True)
    path = out / f"{name}_{len(rows)}rows.json"
    path.write_text(json.dumps(rows, indent=1))
    for r in rows[:limit]:
        print(r)
    if len(rows) > limit:
        print(f"... {len(rows) - limit} more rows; full table: {path}")
    else:
        print(f"full table: {path}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("workbook"); ap.add_argument("sheet")
    ap.add_argument("--group", required=True); ap.add_argument("--group2")
    ap.add_argument("--sum"); ap.add_argument("--where")
    a = ap.parse_args()
    vals = read_all(str(Path(a.workbook).resolve()), a.sheet)
    h = next(i for i, r in enumerate(vals) if sum(isinstance(c, str) for c in r) >= 3)
    cols = [str(c) for c in vals[h]]
    data = [dict(zip(cols, r)) for r in vals[h + 1:] if any(c is not None for c in r)]
    if a.where:
        k, v = a.where.split("=", 1)
        data = [r for r in data if str(r.get(k)) == v]
    keys = [a.group] + ([a.group2] if a.group2 else [])
    cnt, tot = Counter(), defaultdict(float)
    for r in data:
        k = tuple(str(r.get(c)) for c in keys)
        cnt[k] += 1
        if a.sum and isinstance(r.get(a.sum), (int, float)):
            tot[k] += r[a.sum]
    rows = [{**dict(zip(keys, k)), "count": n, **({a.sum: round(tot[k], 2)} if a.sum else {})} for k, n in cnt.most_common()]
    print(f"{len(data)} data rows read from {a.sheet}")
    show(rows)


if __name__ == "__main__":
    main()
