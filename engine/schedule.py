"""Toolkit engine: schedule (WBS, CPM with networkx, Gantt PNG, Excel + MS Project CSV).

DRAFT — must be reviewed and sealed by a licensed professional engineer before construction.

CLI: python engine/schedule.py cpm --input activities.json --out <dir>
Input: {"activities": [{"id": "A", "name": "...", "wbs": "1.1", "duration_d": 3,
        "predecessors": ["..."]}]}  (finish-to-start, zero lag; durations in working days)
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.common import DRAFT_STAMP, CalcResult, add_name_arg, load_input_with_assumptions  # noqa: E402

ASSUMPTIONS = ["Finish-to-start links with zero lag only.",
               "Durations in working days; day 0 = project start; no calendar/holidays.",
               "Durations are user inputs; resource levelling not performed."]


def build_network(activities: list[dict]):
    """Directed graph of activities; raises ValueError on unknown predecessor or cycle."""
    import networkx as nx
    g = nx.DiGraph()
    for a in activities:
        g.add_node(a["id"], **a)
    for a in activities:
        for p in a.get("predecessors", []):
            if p not in g:
                raise ValueError(f"{a['id']}: unknown predecessor {p!r}")
            g.add_edge(p, a["id"])
    if not nx.is_directed_acyclic_graph(g):
        raise ValueError("activity network contains a cycle")
    return g


def cpm(activities: list[dict]) -> CalcResult:
    """Forward/backward pass: ES, EF, LS, LF, total float, free float, critical path."""
    import networkx as nx
    res = CalcResult("CPM schedule", "N/A", {"activities": activities}, assumptions=list(ASSUMPTIONS))
    missing = [a["id"] for a in activities if a.get("duration_d") is None]
    for m in missing:
        res.required_inputs.append(f"{m}: duration_d")
    acts = [{**a, "duration_d": a.get("duration_d") or 0} for a in activities]
    g = build_network(acts)
    order = list(nx.topological_sort(g))
    es, ef = {}, {}
    for n in order:
        es[n] = max((ef[p] for p in g.predecessors(n)), default=0)
        ef[n] = es[n] + g.nodes[n]["duration_d"]
    finish = max(ef.values(), default=0)
    ls, lf = {}, {}
    for n in reversed(order):
        lf[n] = min((ls[s] for s in g.successors(n)), default=finish)
        ls[n] = lf[n] - g.nodes[n]["duration_d"]
    rows = []
    for n in order:
        ff = min((es[s] for s in g.successors(n)), default=finish) - ef[n]
        tf = ls[n] - es[n]
        rows.append({"id": n, "name": g.nodes[n].get("name", n), "wbs": g.nodes[n].get("wbs", ""),
                     "duration_d": g.nodes[n]["duration_d"],
                     "predecessors": list(g.predecessors(n)), "ES": es[n], "EF": ef[n],
                     "LS": ls[n], "LF": lf[n], "total_float": tf, "free_float": ff,
                     "critical": tf == 0})
    crit = _critical_path(g, rows)
    res.steps += [f"{r['id']}: ES={r['ES']} EF={r['EF']} LS={r['LS']} LF={r['LF']} TF={r['total_float']}"
                  for r in rows]
    res.steps.append(f"Project duration = {finish} d; critical path = {' -> '.join(crit)}")
    res.outputs = {"duration_d": finish, "critical_path": crit, "activities": rows}
    return res


def _critical_path(g, rows: list[dict]) -> list[str]:
    """Longest chain of zero-float activities linked by zero-gap edges."""
    info = {r["id"]: r for r in rows}
    path, cur = [], None
    starts = [r["id"] for r in rows if r["critical"] and r["ES"] == 0]
    cur = starts[0] if starts else None
    while cur:
        path.append(cur)
        nxt = [s for s in g.successors(cur) if info[s]["critical"] and info[s]["ES"] == info[cur]["EF"]]
        cur = nxt[0] if nxt else None
    return path


def wbs_tree(activities: list[dict]) -> dict:
    """Group activity ids by top-level WBS code ('1.2.3' -> '1')."""
    tree: dict[str, list] = {}
    for a in activities:
        tree.setdefault(str(a.get("wbs", "")).split(".")[0] or "-", []).append(a["id"])
    return tree


def gantt_png(res: CalcResult, path: Path) -> Path:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    rows = res.outputs["activities"]
    fig, ax = plt.subplots(figsize=(10, 0.4 * len(rows) + 1.5))
    for i, r in enumerate(rows):
        ax.barh(i, r["duration_d"], left=r["ES"], color="#c0392b" if r["critical"] else "#2c7fb8")
        if r["total_float"]:
            ax.barh(i, r["total_float"], left=r["EF"], color="#cccccc", alpha=0.6)
    ax.set_yticks(range(len(rows)), [f"{r['id']} {r['name']}" for r in rows])
    ax.invert_yaxis()
    ax.set_xlabel("Working day")
    ax.set_title("Gantt (red = critical, grey = total float)")
    fig.text(0.01, 0.01, DRAFT_STAMP, fontsize=7, color="red")
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=120)
    plt.close(fig)
    return path


def export_xlsx(res: CalcResult, path: Path) -> Path:
    from openpyxl import Workbook
    cols = ["id", "wbs", "name", "duration_d", "predecessors", "ES", "EF", "LS", "LF",
            "total_float", "free_float", "critical"]
    wb = Workbook()
    ws = wb.active
    ws.title = "Schedule"
    ws.append([DRAFT_STAMP])
    ws.append(cols)
    for r in res.outputs["activities"]:
        ws.append([",".join(r[c]) if c == "predecessors" else r[c] for c in cols])
    wa = wb.create_sheet("Assumptions")
    wa.append([DRAFT_STAMP])
    for a in res.assumptions:
        wa.append([a])
    wb.save(path)
    return Path(path)


def export_msproject_csv(res: CalcResult, path: Path) -> Path:
    """CSV with columns MS Project's import wizard maps easily (Name, Duration, Predecessors)."""
    ids = {r["id"]: i + 1 for i, r in enumerate(res.outputs["activities"])}
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["ID", "Name", "WBS", "Duration", "Predecessors", "Notes"])
        for r in res.outputs["activities"]:
            w.writerow([ids[r["id"]], r["name"], r["wbs"], f"{r['duration_d']} days",
                        ",".join(str(ids[p]) for p in r["predecessors"]), DRAFT_STAMP])
    return Path(path)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Toolkit schedule engine")
    p.add_argument("command", choices=["cpm"])
    p.add_argument("--input", required=True)
    p.add_argument("--out", required=True)
    add_name_arg(p)
    a = p.parse_args(argv)
    d, extra = load_input_with_assumptions(a.input)
    out = Path(a.out)
    res = cpm(d["activities"]).add_assumptions(extra)
    res.outputs["wbs"] = wbs_tree(d["activities"])
    stem = a.name or "schedule"
    res.save(out, stem)
    gantt_png(res, out / (f"{a.name}_gantt.png" if a.name else "gantt.png"))
    export_xlsx(res, out / f"{stem}.xlsx")
    print(export_msproject_csv(res, out / f"{stem}_msproject.csv"))


if __name__ == "__main__":
    main()
