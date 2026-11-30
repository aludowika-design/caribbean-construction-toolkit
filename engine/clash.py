"""Toolkit engine: clash.

Hard and clearance clash detection on element boxes (elements.json from
engine/bim.py). Broad phase = AABB; exact phase = shapely footprint
intersection + z-extent overlap. Clearances from data/mep_clearances.csv.
Outputs clash list JSON/CSV, reroute suggestions, PNG plan/section snapshots
and a coordination report PDF (reportlab).
Units: metres internally, clearances in mm. DRAFT — must be reviewed and sealed by a licensed professional engineer before construction.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.common import DRAFT_STAMP, read_csv  # noqa: E402

TOL_M = 1e-6  # overlaps/gaps below this are treated as touching, not clashing
MISSING_RULE_SEARCH_MM = 500.0  # pairs this close with no clearance rule are reported as required input
ASSUMPTIONS = [
    "Elements are axis-aligned boxes (from engine/bim.py elements.json).",
    "Elements of the same system are not checked against each other (connected segments).",
    "Structure-vs-structure is not checked (walls/slabs/columns meet by design).",
    "Clearance values from data/mep_clearances.csv are placeholders until confirmed by the project.",
    "Pairs within 500 mm with no clearance rule are listed under required inputs.",
    "Reroute suggestions move the MEP element only; they ignore knock-on clashes.",
]


def load_clearances() -> dict:
    """Return {frozenset({kind_a, kind_b}): min_clearance_mm} from data/mep_clearances.csv."""
    return {frozenset((r["system_a"], r["system_b"])): float(r["min_clearance_mm"])
            for r in read_csv("mep_clearances.csv")}


def aabb_overlap(a: dict, b: dict) -> list[float]:
    """Overlap per axis (negative = gap)."""
    return [min(a["max_m"][i], b["max_m"][i]) - max(a["min_m"][i], b["min_m"][i]) for i in range(3)]


def aabb_distance_m(a: dict, b: dict) -> float:
    """Euclidean gap between boxes (0 if touching/overlapping)."""
    return math.sqrt(sum(max(0.0, -o) ** 2 for o in aabb_overlap(a, b)))


def exact_hard_clash(a: dict, b: dict) -> float:
    """Exact check: shapely footprint intersection area x z-overlap. Returns volume m3."""
    from shapely.geometry import box
    fa = box(a["min_m"][0], a["min_m"][1], a["max_m"][0], a["max_m"][1])
    fb = box(b["min_m"][0], b["min_m"][1], b["max_m"][0], b["max_m"][1])
    dz_m = min(a["max_m"][2], b["max_m"][2]) - max(a["min_m"][2], b["min_m"][2])
    area_m2 = fa.intersection(fb).area
    return area_m2 * dz_m if dz_m > TOL_M and area_m2 > TOL_M ** 2 else 0.0


def _skip(a: dict, b: dict) -> bool:
    if a["kind"] == "structure" and b["kind"] == "structure":
        return True
    return a["kind"] != "structure" and a.get("system") == b.get("system")


def _volume(e):
    return math.prod(e["max_m"][i] - e["min_m"][i] for i in range(3))


def suggest_reroute(a: dict, b: dict, clearance_mm: float) -> dict:
    """Smallest move (raise/lower/shift) of the MEP element to restore clearance."""
    if a["kind"] == "structure" or (b["kind"] != "structure" and _volume(b) < _volume(a)):
        a, b = b, a           # 'a' is the element we move
    c_m = clearance_mm / 1000.0
    names = {0: ("shift +x", "shift -x"), 1: ("shift +y", "shift -y"), 2: ("raise", "lower")}
    options = []
    for i in range(3):
        if i < 2 and (a["max_m"][i] - a["min_m"][i]) > 4 * (a["max_m"][2] - a["min_m"][2]) + 1.0:
            continue          # don't shift a long run along its own axis
        options.append((b["max_m"][i] + c_m - a["min_m"][i], names[i][0]))
        options.append((a["max_m"][i] - (b["min_m"][i] - c_m), names[i][1]))
    move_m, action = min(options)
    return {"move_element": a["id"], "action": action, "by_mm": round(move_m * 1000.0, 1)}


def detect_clashes(elements: list, clearances: dict | None = None) -> dict:
    """Find hard and clearance clashes. Returns {clashes, required_inputs, stamp, assumptions}."""
    clearances = load_clearances() if clearances is None else clearances
    clashes, missing = [], set()
    for i, a in enumerate(elements):
        for b in elements[i + 1:]:
            if _skip(a, b):
                continue
            c_mm = clearances.get(frozenset((a["kind"], b["kind"])))
            margin_m = (c_mm if c_mm is not None else MISSING_RULE_SEARCH_MM) / 1000.0
            ov = aabb_overlap(a, b)
            if any(o < -margin_m - TOL_M for o in ov):
                continue                       # broad phase: far apart
            vol_m3 = exact_hard_clash(a, b) if all(o > TOL_M for o in ov) else 0.0
            if vol_m3 > 0:
                ctype, gap_mm = "hard", -min(ov) * 1000.0
            else:
                if c_mm is None:
                    missing.add(f"min clearance {a['kind']} vs {b['kind']} (data/mep_clearances.csv)")
                    continue
                gap_mm = aabb_distance_m(a, b) * 1000.0
                if gap_mm >= c_mm - 1e-6:
                    continue
                ctype = "clearance"
            req_mm = c_mm or 0.0
            clashes.append({
                "id": f"C{len(clashes) + 1:03d}", "type": ctype, "a": a["id"], "b": b["id"],
                "kind_a": a["kind"], "kind_b": b["kind"],
                "gap_mm": round(gap_mm if ctype == "clearance" else -gap_mm, 1),
                "required_clearance_mm": req_mm,
                "location_m": [round((max(a["min_m"][k], b["min_m"][k]) +
                                      min(a["max_m"][k], b["max_m"][k])) / 2, 3) for k in range(3)],
                "suggestion": suggest_reroute(a, b, req_mm)})
    return {"stamp": DRAFT_STAMP, "assumptions": ASSUMPTIONS, "clashes": clashes,
            "n_hard": sum(c["type"] == "hard" for c in clashes),
            "n_clearance": sum(c["type"] == "clearance" for c in clashes),
            "required_inputs": sorted(missing),
            "verdict": "PASS" if not clashes and not missing else "CHECK" if not clashes else "FAIL"}


# ---------------------------------------------------------------- outputs
def write_csv(result: dict, path: Path) -> None:
    cols = ["id", "type", "a", "b", "kind_a", "kind_b", "gap_mm", "required_clearance_mm",
            "location_m", "suggestion"]
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow([f"# {DRAFT_STAMP}"])
        w.writerow([f"# Assumptions: {' | '.join(result['assumptions'])}"])
        w.writerow(cols)
        for c in result["clashes"]:
            s = c["suggestion"]
            w.writerow([c[k] for k in cols[:8]] + [c["location_m"],
                                                    f"{s['action']} {s['move_element']} by {s['by_mm']} mm"])


def snapshot(elements: list, clash: dict, out_png: Path, radius_m: float = 2.0) -> Path:
    """Plan (x-y) and section (x-z or y-z) snapshot around a clash."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle
    cx, cy, cz = clash["location_m"]
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10, 4.5))
    for e in elements:
        mn, mx = e["min_m"], e["max_m"]
        if mx[0] < cx - radius_m or mn[0] > cx + radius_m or mx[1] < cy - radius_m or mn[1] > cy + radius_m:
            continue
        hit = e["id"] in (clash["a"], clash["b"])
        style = dict(fill=hit, alpha=0.5 if hit else 1.0, lw=1.5 if hit else 0.5,
                     ec="red" if hit else "0.4", fc="red" if hit else "none")
        ax1.add_patch(Rectangle((mn[0], mn[1]), mx[0] - mn[0], mx[1] - mn[1], **style))
        if mn[1] - 0.01 <= cy <= mx[1] + 0.01:
            ax2.add_patch(Rectangle((mn[0], mn[2]), mx[0] - mn[0], mx[2] - mn[2], **style))
    ax1.set_xlim(cx - radius_m, cx + radius_m)
    ax1.set_ylim(cy - radius_m, cy + radius_m)
    ax1.set_title(f"Plan at {clash['id']} ({clash['type']})", fontsize=9)
    ax2.set_xlim(cx - radius_m, cx + radius_m)
    ax2.set_ylim(cz - radius_m, cz + radius_m)
    ax2.set_title(f"Section y = {cy} m", fontsize=9)
    for ax in (ax1, ax2):
        ax.set_aspect("equal")
    fig.suptitle(DRAFT_STAMP, fontsize=7)
    fig.savefig(out_png, dpi=100, bbox_inches="tight")
    plt.close(fig)
    return out_png


def write_pdf(result: dict, pngs: list, path: Path, project: str = "") -> Path:
    """Coordination report PDF with stamp, assumptions, clash table and snapshots."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    ss = getSampleStyleSheet()
    story = [Paragraph(f"Coordination report {project}", ss["Title"]),
             Paragraph(f"<b>{DRAFT_STAMP}</b>", ss["Normal"]), Spacer(1, 8),
             Paragraph(f"Hard clashes: {result['n_hard']} &nbsp; Clearance clashes: "
                       f"{result['n_clearance']} &nbsp; Verdict: {result['verdict']}", ss["Normal"]),
             Paragraph("Assumptions", ss["Heading2"])]
    story += [Paragraph(f"- {a}", ss["Normal"]) for a in result["assumptions"]]
    if result["required_inputs"]:
        story.append(Paragraph("Required inputs", ss["Heading2"]))
        story += [Paragraph(f"- {r}", ss["Normal"]) for r in result["required_inputs"]]
    story.append(Paragraph("Clash list", ss["Heading2"]))
    rows = [["ID", "Type", "A", "B", "Gap mm", "Req mm", "Suggestion"]]
    for c in result["clashes"]:
        s = c["suggestion"]
        rows.append([c["id"], c["type"], c["a"], c["b"], c["gap_mm"], c["required_clearance_mm"],
                     f"{s['action']} {s['move_element']} {s['by_mm']} mm"])
    t = Table(rows, repeatRows=1)
    t.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 6),
                           ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
                           ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey)]))
    story.append(t)
    for p in pngs:
        story += [Spacer(1, 8), Image(str(p), width=480, height=216)]
    story += [Spacer(1, 8), Paragraph(f"<b>{DRAFT_STAMP}</b>", ss["Normal"])]
    SimpleDocTemplate(str(path), pagesize=A4).build(story)
    return path


def run(elements: list, out_dir: Path, project: str = "", max_snapshots: int = 20) -> dict:
    """Detect clashes and write clashes.json/.csv, snapshots/*.png, coordination_report.pdf."""
    out_dir = Path(out_dir)
    (out_dir / "snapshots").mkdir(parents=True, exist_ok=True)
    res = detect_clashes(elements)
    (out_dir / "clashes.json").write_text(json.dumps(res, indent=2))
    write_csv(res, out_dir / "clashes.csv")
    pngs = [snapshot(elements, c, out_dir / "snapshots" / f"{c['id']}.png")
            for c in res["clashes"][:max_snapshots]]
    write_pdf(res, pngs, out_dir / "coordination_report.pdf", project)
    return res


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Clash detection on bim.py elements.json")
    ap.add_argument("command", choices=["detect"])
    ap.add_argument("--input", required=True, help="elements.json from engine/bim.py")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    data = json.loads(Path(a.input).read_text())
    res = run(data["elements"], Path(a.out), data.get("project", ""))
    print(json.dumps({"n_hard": res["n_hard"], "n_clearance": res["n_clearance"],
                      "verdict": res["verdict"], "required_inputs": res["required_inputs"]}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
