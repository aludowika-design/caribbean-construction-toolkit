"""Append the demo PLACEHOLDER labels to the Assumptions of every engine output (JSON, MD, XLSX, CSV).

DRAFT — must be reviewed and sealed by a licensed professional engineer before construction.
The engine has no input key for user assumptions, so the labels are appended after each run.
Idempotent: files already carrying the label are skipped.
"""
import json
from pathlib import Path

from openpyxl import load_workbook

P = Path(__file__).resolve().parent
TAG = "PLACEHOLDER — demo only, not site data"
COMMON = [
    f"SITE DATA ({TAG}): island Example Island (demo); basic wind speed 60 m/s (≈134 mph), risk category II, "
    "exposure C; seismic Ss 0.30 g / S1 0.10 g, site class D; allowable bearing 150 kPa; groundwater "
    "1.0 m below grade; marine exposure ACI C2, cover 50 mm. f'c 28 MPa, fy 420 MPa.",
    f"ADDITIONAL PLACEHOLDERS added for the demo, not in the brief ({TAG}): soil unit weight 18 kN/m3, "
    "Ka 0.33, base friction 0.5, block wall 2.5 kPa, column k = 1.2, drift limit H/400, wind Cp/GCp "
    "coefficients, lap 40d, excavation working space 0.3 m; geometry and member sizes are demo trial sizes.",
    "Input assembly (tributary loads, unit conversions, governing-force selection) by "
    "projects/DEMO_villa/03_calcs/inputs/build_inputs.py; all design checks by engine/*.py.",
]
EXTRA = {
    "takeoff": ["Rebar rates (kg/m3) are example values from the data/unit_rates_SAMPLE.csv notes (SMP-31.10: 80, "
                "SMP-31.22: 150, SMP-31.21: ~100, SMP-60.01: 120); SOG = 6 mm mesh @150. BBS not fed back.",
                "Ground-cast elements (grade beams, SOG, pool floor) entered as kind 'footing' so only side/edge "
                "formwork is counted (engine has no ground-slab kind).",
                "Block openings not deducted and internal walls excluded (no architectural drawings)."],
    "bbs": ["Links/ties approximated as shape 21 (engine supports 00/11/21 only, no closed link 51); "
            "support top bars of slabs omitted; X-direction 4 m beams assumed as B1 (not designed)."],
    "boq_takeoff_estimate": [
        "Mark-ups contingency 10 %, overhead 15 %, profit 10 % are EXAMPLE base values, "
        "not confirmed for this project. VAT/sales tax excluded.",
        "BOQ codes mapped to closest SAMPLE rates: concrete SMP-R31.00 (C28/35 delivered, "
        "pumped, placed), rebar SMP-31.02, formwork SMP-31.03, blockwork SMP-32.03 (8 in hollow), excavation "
        "SMP-30.01 (rate is an example value)."],
    "schedule": ["Durations are PLACEHOLDER planner values (demo), not a contractor programme."],
}
COST_REQUIRED = [
    "UNMAPPED (no BOQ line from takeoff engine) - blinding C12/15 50 mm (closest code SMP-31.11, m2)",
    "UNMAPPED - backfill and compaction (SMP-30.03) and disposal of surplus soil (SMP-30.04)",
    "UNMAPPED - dewatering for footings/pool (GW 1.0 m placeholder): no rate in the unit rates file",
    "UNMAPPED - rock excavation surcharge if rock found (SMP-30.02); excavation bulking factor (soil report)",
    "UNMAPPED - pool waterproofing (SMP-60.02), pool mosaic (SMP-60.03), pool equipment (SMP-60.04 is for a 192 m3 pool, not scalable)",
    "UNMAPPED - roof waterproofing/falls (SMP-33.03), concrete pump/transport surcharges (SMP-10.14/10.15/10.16)",
    "UNMAPPED - plaster, finishes, windows/doors, MEP, kitchen, external works (architectural scope not defined)",
    "contingency/overhead/profit % confirmation by the user (example values used)",
]


def annotate_json_md(js: Path):
    d = json.loads(js.read_text())
    if any(TAG in a for a in d.get("assumptions", [])):
        return False
    stem = js.stem
    add = COMMON + EXTRA.get(stem, [])
    d.setdefault("assumptions", []).extend(add)
    req = COST_REQUIRED if stem == "boq_takeoff_estimate" else []
    if req:
        d.setdefault("required_inputs", []).extend(req)
        d["verdict"] = "CHECK"
    js.write_text(json.dumps(d, indent=2))
    md = js.with_suffix(".md")
    if md.exists():
        lines = md.read_text().splitlines()
        i = lines.index("## Assumptions") + 1
        if lines[i] == "- none stated":
            lines.pop(i)
        lines[i:i] = [f"- {a}" for a in add]
        if req:
            if "## Required inputs" in lines:
                j = lines.index("## Required inputs") + 1
                lines[j:j] = [f"- {r}" for r in req]
            else:
                j = lines.index("## Calculation")
                lines[j:j] = ["## Required inputs"] + [f"- {r}" for r in req] + [""]
        md.write_text("\n".join(lines))
    return True


def annotate_xlsx(x: Path, stem_key: str):
    wb = load_workbook(x)
    ws = wb["Assumptions"]
    if any(TAG in str(c.value) for row in ws.iter_rows() for c in row if c.value):
        return False
    for a in COMMON + EXTRA.get(stem_key, []):
        ws.append([a])
    if stem_key == "boq_takeoff_estimate":
        ws.append([])
        ws.append(["Required inputs (added)"])
        for r in COST_REQUIRED:
            ws.append([r])
    wb.save(x)
    return True


def annotate_csv(c: Path):
    t = c.read_text()
    if TAG in t:
        return False
    lines = t.splitlines(keepends=True)
    lines[2:2] = [f"# {a}\n" for a in COMMON]
    c.write_text("".join(lines))
    return True


if __name__ == "__main__":
    done = []
    for js in list(P.glob("03_calcs/**/*.json")) + list(P.glob("06_boq/*.json")) + \
            list(P.glob("07_cost/*.json")) + list(P.glob("08_schedule/*.json")):
        if "inputs" in js.parts or js.name.endswith("_input.json"):
            continue
        d = json.loads(js.read_text())
        if "stamp" not in d:
            continue
        if annotate_json_md(js):
            done.append(js)
    for x, k in [("06_boq/boq_takeoff.xlsx", "takeoff"), ("06_boq/bbs.xlsx", "bbs"),
                 ("07_cost/boq_takeoff_estimate.xlsx", "boq_takeoff_estimate"),
                 ("08_schedule/schedule.xlsx", "schedule")]:
        if annotate_xlsx(P / x, k):
            done.append(x)
    for c in P.glob("03_calcs/frame_*.csv"):
        if annotate_csv(c):
            done.append(c)
    for d in done:
        print("annotated", d)
