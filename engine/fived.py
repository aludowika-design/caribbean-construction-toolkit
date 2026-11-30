"""Toolkit engine: fived — 5D data (3D model <-> 4D programme <-> 5D cost) for the 5D viewer.

DRAFT — must be reviewed and sealed by a licensed professional engineer before construction.

CLI:
  python engine/fived.py build     --project <dir> [--source <read-only folder>]
  python engine/fived.py update    --project <dir> [--update "<site update text>" | --update <file>]
  python engine/fived.py developer --project <dir> --input dev.json
  python engine/fived.py sample    --out projects/DEMO_5D_apartments [--no-mep] [--no-run] [--force]

Inputs (READ-ONLY baseline, never overwritten), searched in <dir>/5d_inputs, 04_drawings, 05_bim, 07_cost,
08_schedule (and --source): drawings PDF/DXF/IFC, blueprint JSON, 05_bim/building_model.json (route-mep),
cost plan Excel, programme Excel/CSV/MSPDI XML (MS Project / ProjectLibre). Missing cost plan or programme
is DRAFTED with the quantities/cost/schedule engines into <dir>/5d/drafts/ and said loudly.
Outputs in <dir>/5d/: 01-alignment.xlsx, 02-cash-flow.xlsx, 5d_data.json (docs/specs/5d_data_schema.md),
after `update`: current-programme.xlsx, current-cost-plan.xlsx (live formulas), current-cash-flow.xlsx,
after `developer`: 03-developer.xlsx. Every number is computed here (Python does the math); every mapping or
spread decision is logged (assumptions / judgement log); open points become questions (ask, don't guess).

Spend rule (contract): spend(date) = sum over cost lines of budget x share x fraction complete of the
linked activity, fraction linear in CALENDAR days, start and finish inclusive, at the END of the day:
0 before start, (d - start + 1) / (finish - start + 1) during, 1 from the finish day. Month-end = last day.
IFC convention (optional): property set "Toolkit_5D" {kind, material, category, trade} per element;
otherwise kind is inferred from the IFC class and name.
"""
from __future__ import annotations

import argparse
import calendar
import datetime as dt
import hashlib
import json
import math
import re
import shutil
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np  # noqa: E402

from engine import bim as _bim  # noqa: E402
from engine import cost as _cost  # noqa: E402
from engine import quantities as _quantities  # noqa: E402
from engine import schedule as _schedule  # noqa: E402
from engine.common import DRAFT_STAMP, ROOT, fx_rate  # noqa: E402

DEV_LABEL = "Draft for own review — not financial advice"
OUT_DIR = "5d"
DRAWING_DIRS = ["5d_inputs", "04_drawings", "05_bim", "10_site"]
DESIGN_DIR = "02_design"        # also searched (read-only) for GLB/glTF/OBJ exports and concept_model.json
COST_DIRS = ["5d_inputs", "07_cost"]
PROG_DIRS = ["5d_inputs", "08_schedule"]
SKIP_PARTS = {"5d", ".git", "__pycache__", "clash", "cost", "drafts", "archive"}
USD_PER_M2_MIN, USD_PER_M2_MAX = 100.0, 10000.0   # sanity band for total / GFA (loud warning outside)
INDICATIVE_USD_PER_M3 = 450.0   # only to put a size on drawn-but-unpriced items; flagged "indicative"
STEEL_KG_PER_M = 60.0           # demo / draft average for roof steel members (assumption, logged)
DEFAULT_LAG_MONTHS = 1
DEFAULT_RETENTION_PCT = 5.0
DEFAULT_DLP_MONTHS = 12

BASE_ASSUMPTIONS = [
    "Inputs are the baseline and are read-only; outputs are written only to <project>/5d/.",
    "Calendar: 5-day week (Mon-Fri), no public holidays; durations and float in working days.",
    "Logic links finish-to-start; SS/FF/SF links (if any) treated as FS with their lag (flagged).",
    "Spend = value earned (work in place), linear in calendar days within each activity (start and finish "
    "inclusive); month-end = last calendar day. Payment lag and retention are shown separately in "
    "02-cash-flow.xlsx (Payments) and do not change 5d_data.json cashflow.",
    "Cost element <-> activity mapping by keyword category (engine/fived.py COST_CATS / ACT_CATS); every "
    "mapping that is not a direct match is listed under Exceptions with its proposed assumption.",
    "Element geometry = axis-aligned bounding boxes (IFC preferred, else blueprint JSON / DXF); schematic only.",
    "Site context (neighbours, streets, kerbs, pavements, markings, trees) is GENERATED for orientation, not "
    "surveyed. Temporary works are GENERATED at typical positions and linked to install/remove activities.",
    "Currency USD; XCG at the rate in data/exchange_rates.csv (engine.common.fx_rate).",
]

# ------------------------------------------------------------------ keyword categories (ordered)
COST_CATS = [
    ("contingency", r"contingen|risk allow|risk reserve|onvoorzien|risico"),
    ("markup", r"^\s*(overhead|profit|ohp|o&p)\b|overhead.{0,5}profit|winst|algemene kosten"),
    ("prelims_time", r"prelim\w*.{0,30}time|time[- ]related|site management|supervision|uitvoeringskosten"),
    ("temp_crane", r"tower crane|torenkraan|\bcranes?\b|\bkraan"),
    ("temp_hoist", r"hoist|bouwlift|material lift"),
    ("temp_scaffold", r"scaffold|steiger"),
    ("temp_edge", r"edge protection|randbeveiliging"),
    ("prelims_fixed", r"prelim|site set[- ]?up|site establish|hoarding|cabin|bouwplaats|keet|general requirement"),
    ("excavation", r"excavat|earthwork|grondwerk|ontgrav"),
    ("foundations", r"foundation|footing|fundering|\bpiles?\b|\bpoer|\braft"),
    ("ground_slab", r"ground (floor )?slab|slab on grade|begane.?grondvloer|ground bearing"),
    ("roof_steel", r"roof steel|steel roof|roof\w* steelwork|dakstaal|plant deck|canopy steel"),
    ("cores", r"\bcores?\b|lift shaft|stair core|\bkern"),
    ("stairs", r"\bstair|\btrap(pen)?\b"),
    ("slabs", r"\bslabs?\b|floor plate|verdiepingsvloer"),
    ("windows", r"external door"),
    ("doors", r"\bdoors?\b|\bdeur"),
    ("frame", r"\bframe|column|\bbeams?\b|kolom|\bbalk|skelet|casco|superstructure|concrete|reinforc|"
              r"rebar|formwork|bekisting|wapening|beton"),
    ("windows", r"window|glazing|kozijn|\braam|curtain wall|external door"),
    ("plaster", r"internal (plaster|render)|plaster|\bstuc(?!werk buiten)"),
    ("facade_finish", r"render|external paint|facade (finish|paint)|buitenschilder|cladding"),
    ("facade", r"facade|façade|external wall|envelope|\bgevel|buitenmuur"),
    ("roof", r"\broof|\bdak"),
    ("partitions", r"partition|internal wall|binnenwand|blokwand|drywall"),
    ("lifts", r"\blifts?\b|elevator"),
    ("landscaping", r"landscap|planting|beplanting|\bgroen\b|garden"),
    ("external_works", r"external works|paving|asphalt|parking|bestrating|boundary wall|erfmuur|fenc|site drainage"),
    ("utilities", r"utilit|connection|aansluiting|incoming services"),
    ("signage", r"signage|mailbox|brievenbus|\bsigns?\b"),
    ("mep_fire", r"fire (protection|alarm|fighting)|sprinkler|standpipe|brandbeveilig"),
    ("mep_hvac", r"hvac|air ?con|airco|ventilat|mechanical|split.?unit|cooling|ductwork"),
    ("sanitary", r"sanitary|sanitair|bathroom fixtures"),
    ("mep_plumbing", r"plumb|drainage|water supply|waterleiding|riolering|pipework"),
    ("mep_electrical", r"electric|elektr|power|lighting|low voltage"),
    ("screed", r"screed|dekvloer"),
    ("finishes_floor", r"floor finish|tiling|\btiles?\b|tegel|flooring"),
    ("painting", r"paint|decorat|schilder|\bverf"),
    ("kitchens", r"kitchen|keuken|joinery"),
    ("commissioning", r"commission|testing|\bt&c\b"),
    ("handover", r"handover|snag|oplevering"),
]
ACT_CATS = [
    ("crane_install", r"crane.{0,20}(erect|install|assembl)|(erect|install).{0,20}crane"),
    ("crane_remove", r"crane.{0,20}(dismantl|remov|strike)|(dismantl|remov).{0,20}crane"),
    ("hoist_install", r"hoist.{0,20}(install|erect)|(install|erect).{0,20}hoist"),
    ("hoist_remove", r"hoist.{0,20}(remov|dismantl)|(remov|dismantl).{0,20}hoist"),
    ("scaffold_install", r"scaffold.{0,20}(erect|install)|(erect|install).{0,20}scaffold"),
    ("scaffold_remove", r"scaffold.{0,20}(strike|dismantl|remov)|(strike|dismantl|remov).{0,20}scaffold"),
    ("demob", r"demob|hoarding.{0,30}remov|remov.{0,20}(hoarding|cabin)|clear site"),
    ("site_setup", r"site (establish|set[- ]?up|mobil)|mobilis|hoarding|bouwplaats inricht"),
    ("excavation", r"excavat|earthwork|grondwerk|ontgrav"),
    ("foundations", r"foundation|footing|fundering|\bpiles?\b|\bpoer|\braft"),
    ("ground_slab", r"ground (floor )?slab|slab on grade|begane.?grondvloer"),
    ("roof_steel", r"roof steel|steel roof|roof\w* steelwork|dakstaal|plant deck"),
    ("frame", r"\bframe|structure|casco|column|\bslab|\bcore|skelet"),
    ("windows", r"window|glazing|kozijn|curtain wall"),
    ("facade_finish", r"render|facade (finish|paint)|external (paint|decor)|cladding"),
    ("facade", r"facade|façade|external wall|envelope|\bgevel|blockwork"),
    ("roof_plant", r"roof plant|condenser|plant install"),
    ("roof", r"\broof|\bdak"),
    ("partitions", r"partition|internal wall|binnenwand"),
    ("lifts", r"\blifts?\b|elevator"),
    ("mep_2nd", r"(2nd|second) fix|tweede"),
    ("mep_1st", r"(1st|first) fix|\bmep\b|services|installat|eerste"),
    ("plaster", r"plaster|screed|\bstuc|dekvloer"),
    ("finishes_floor", r"tiling|\btiles?\b|floor finish|tegel"),
    ("kitchens", r"kitchen|keuken|joinery"),
    ("doors", r"\bdoors?\b|\bdeur"),
    ("painting", r"paint|decorat|schilder"),
    ("landscaping", r"landscap|planting|beplanting"),
    ("external_works", r"external works|paving|asphalt|parking|bestrating|site drainage"),
    ("commissioning", r"commission|testing|\bt&c\b"),
    ("handover", r"handover|snag|oplevering|completion"),
]
_SPLIT = [("mep_1st", 0.6), ("mep_2nd", 0.4)]
COST_TO_ACT = {
    "prelims_fixed": [("site_setup", 0.7), ("demob", 0.3)],
    "prelims_time": "HAMMOCK:project",
    "temp_crane": "HAMMOCK:crane_install>crane_remove",
    "temp_hoist": "HAMMOCK:hoist_install>hoist_remove",
    "temp_scaffold": "HAMMOCK:scaffold_install>scaffold_remove",
    "temp_edge": [("frame", 1.0)],
    "excavation": [("excavation", 1.0)], "foundations": [("foundations", 1.0)],
    "ground_slab": [("ground_slab", 1.0)], "frame": [("frame", 1.0)], "slabs": [("frame", 1.0)],
    "cores": [("frame", 1.0)], "stairs": [("frame", 1.0)], "roof_steel": [("roof_steel", 1.0)],
    "facade": [("facade", 1.0)], "facade_finish": [("facade_finish", 1.0)], "windows": [("windows", 1.0)],
    "roof": [("roof", 1.0)], "partitions": [("partitions", 1.0)], "doors": [("doors", 1.0)],
    "mep_electrical": _SPLIT, "mep_plumbing": _SPLIT, "mep_fire": _SPLIT,
    "mep_hvac": [("mep_1st", 0.55), ("mep_2nd", 0.30), ("roof_plant", 0.15)],
    "sanitary": [("mep_2nd", 1.0)], "lifts": [("lifts", 1.0)], "screed": [("plaster", 1.0)],
    "plaster": [("plaster", 1.0)], "finishes_floor": [("finishes_floor", 1.0)], "painting": [("painting", 1.0)],
    "kitchens": [("kitchens", 1.0)], "external_works": [("external_works", 1.0)],
    "landscaping": [("landscaping", 1.0)], "utilities": [("utilities", 1.0)], "signage": [("signage", 1.0)],
    "commissioning": [("commissioning", 1.0)], "handover": [("handover", 1.0)],
    "contingency": "PRORATA", "markup": "PRORATA",
}
FALLBACK = {  # proposed mapping when a priced item has no programme activity of its own
    "utilities": ["external_works", "commissioning"], "signage": ["handover", "painting"],
    "roof_steel": ["roof", "frame"], "facade_finish": ["facade"], "screed": ["finishes_floor"],
    "landscaping": ["external_works"], "kitchens": ["finishes_floor"], "doors": ["painting", "finishes_floor"],
    "sanitary": ["mep_1st"], "lifts": ["mep_2nd", "commissioning"], "temp_edge": ["frame"],
    "windows": ["facade"], "roof": ["frame"], "ground_slab": ["foundations", "frame"],
    "excavation": ["foundations"], "commissioning": ["mep_2nd"], "handover": [], "plaster": ["painting"],
    "painting": ["plaster"], "finishes_floor": ["plaster"], "partitions": ["frame"],
    "mep_electrical": ["mep_1st"], "mep_plumbing": ["mep_1st"], "mep_fire": ["mep_1st"], "mep_hvac": ["mep_1st"],
    "prelims_fixed": ["site_setup"],
}
ELEMENT_COST_FALLBACK = {
    "stairs": ["cores", "frame"], "cores": ["frame"], "slabs": ["frame"], "ground_slab": ["slabs", "frame"],
    "roof_steel": ["roof", "frame"], "facade": ["facade_finish"], "frame": ["slabs"], "foundations": ["frame"],
    "landscaping": ["external_works"], "external_works": ["landscaping"],
}
ACT_TRADE = {
    "frame": "structure", "foundations": "structure", "excavation": "structure", "ground_slab": "structure",
    "roof_steel": "structure", "facade": "facade", "facade_finish": "facade", "windows": "facade",
    "roof": "roof", "roof_plant": "mep", "mep_1st": "mep", "mep_2nd": "mep", "commissioning": "mep",
    "lifts": "mep", "partitions": "finishes", "plaster": "finishes", "finishes_floor": "finishes",
    "kitchens": "finishes", "doors": "finishes", "painting": "finishes", "external_works": "external",
    "landscaping": "external", "site_setup": "temporary", "demob": "temporary", "crane_install": "temporary",
    "crane_remove": "temporary", "hoist_install": "temporary", "hoist_remove": "temporary",
    "scaffold_install": "temporary", "scaffold_remove": "temporary", "handover": "general",
}
COST_TRADE = {
    "prelims_time": "prelims", "prelims_fixed": "prelims", "temp_crane": "temporary", "temp_hoist": "temporary",
    "temp_scaffold": "temporary", "temp_edge": "temporary", "excavation": "structure", "foundations": "structure",
    "ground_slab": "structure", "frame": "structure", "slabs": "structure", "cores": "structure",
    "stairs": "structure", "roof_steel": "structure", "facade": "facade", "facade_finish": "facade",
    "windows": "facade", "roof": "roof", "partitions": "finishes", "doors": "finishes", "plaster": "finishes",
    "screed": "finishes", "finishes_floor": "finishes", "painting": "finishes", "kitchens": "finishes",
    "mep_electrical": "mep", "mep_plumbing": "mep", "mep_hvac": "mep", "mep_fire": "mep", "sanitary": "mep",
    "lifts": "mep", "external_works": "external", "landscaping": "external", "utilities": "external",
    "signage": "finishes", "commissioning": "mep", "handover": "general", "contingency": "risk",
    "markup": "markup",
}
MEP_SYSTEM_CAT = {"cold_water": "mep_plumbing", "hot_water": "mep_plumbing", "drainage": "mep_plumbing",
                  "vent": "mep_plumbing", "supply_air": "mep_hvac", "return_air": "mep_hvac",
                  "exhaust": "mep_hvac", "sprinkler": "mep_fire", "standpipe": "mep_fire",
                  "fire_alarm": "mep_fire", "electrical": "mep_electrical"}
KIND_CAT = {"foundation": "foundations", "column": "frame", "beam": "frame", "core": "cores",
            "stair": "stairs", "facade": "facade", "window": "windows", "roof": "roof", "wall": "partitions"}
MAT_COLOUR = {"concrete": "#B8B5AD", "glass": "#7FB8D8", "render": "#EDE7DA", "steel": "#5E6B74",
              "timber": "#A47148", "asphalt": "#3B3B3D", "paving": "#C8C1B3", "grass": "#78A85A",
              "tree": "#2F7D32", "mep": "#9E9E9E"}
KIND_MATERIAL = {"foundation": "concrete", "slab": "concrete", "column": "concrete", "beam": "concrete",
                 "core": "concrete", "stair": "concrete", "facade": "render", "window": "glass",
                 "roof": "concrete", "wall": "render", "mep": "mep", "site": "paving", "temp": "steel"}
WORDNUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
           "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "a": 1, "an": 1}


# ------------------------------------------------------------------ small helpers
def _d(v) -> dt.date | None:
    if v is None or v == "":
        return None
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    s = str(v).strip()
    try:
        return dt.date.fromisoformat(s[:10])
    except ValueError:
        pass
    try:
        from dateutil import parser as dp
        return dp.parse(s, dayfirst=True, fuzzy=True).date()
    except (ValueError, OverflowError, ImportError):
        return None


def _iso(d) -> str | None:
    return d.isoformat() if d else None


def wd_add(start: dt.date, n: int) -> dt.date:
    """Date of working day index n (0 = first working day on/after start)."""
    return np.busday_offset(np.datetime64(start), int(n), roll="forward").astype("datetime64[D]").item()


def wd_index(start: dt.date, d: dt.date) -> int:
    """Number of working days in [start, d)."""
    return int(np.busday_count(np.datetime64(start), np.datetime64(d)))


def month_end(y: int, m: int) -> dt.date:
    return dt.date(y, m, calendar.monthrange(y, m)[1])


def month_list(d0: dt.date, d1: dt.date) -> list[tuple[int, int]]:
    out, y, m = [], d0.year, d0.month
    while (y, m) <= (d1.year, d1.month):
        out.append((y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def frac_complete(start: dt.date, finish: dt.date, d: dt.date) -> float:
    if d < start:
        return 0.0
    if d >= finish:
        return 1.0
    return ((d - start).days + 1) / ((finish - start).days + 1)


def _num(v) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return None if (isinstance(v, float) and math.isnan(v)) else float(v)
    s = re.sub(r"[^\d.,\-]", "", str(v))
    if not s or s in "-.,":
        return None
    if s.count(",") and s.count("."):
        s = s.replace(",", "") if s.rfind(".") > s.rfind(",") else s.replace(".", "").replace(",", ".")
    elif s.count(",") == 1 and len(s.split(",")[1]) != 3:
        s = s.replace(",", ".")
    else:
        s = s.replace(",", "")
    try:
        return float(s)
    except ValueError:
        return None


def _sha(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def classify(text: str, table) -> str | None:
    t = (text or "").lower()
    for cat, pat in table:
        if re.search(pat, t):
            return cat
    return None


def _wordnum(s: str) -> float:
    s = s.lower().strip()
    return float(WORDNUM[s]) if s in WORDNUM else float(s)


def _rel(p: Path, base: Path) -> str:
    try:
        return str(Path(p).resolve().relative_to(Path(base).resolve()))
    except ValueError:
        return str(p)


def _level_num(lid: str):
    m = re.search(r"(-?\d+)", str(lid))
    return int(m.group(1)) if m else None


def roof_level(level_ids: list[str]) -> str | None:
    for lid in level_ids:
        if re.fullmatch(r"(RF|ROOF|R|DAK)", str(lid).upper()) or "roof" in str(lid).lower():
            return lid
    return None


def levels_in_text(text: str, level_ids: list[str], ground: str | None = None) -> list[str]:
    """Level ids mentioned in a text: 'L1', 'Level 3', 'L1-L3', 'levels 4 to 6', 'roof', 'ground floor'."""
    nums = {}
    # 'L<n>' ids win the numeric lookup (so 'L1' never resolves to a 'P1' parking level)
    for lid in sorted(level_ids, key=lambda x: not re.fullmatch(r"L\d+", str(x), re.I)):
        n = _level_num(lid)
        if n is not None and not str(lid).upper().startswith(("RF", "FDN")):
            nums.setdefault(n, lid)
    out: list[str] = []
    t = text or ""
    other = [str(x) for x in level_ids if not re.fullmatch(r"L\d+|RF|FDN\w*", str(x), re.I) and len(str(x)) >= 2]
    if other:   # exact ids such as P0 / P1 / B1 / GF, and ranges between any two ids ('P0–L1')
        alt = "|".join(re.escape(str(x)) for x in sorted(level_ids, key=lambda s: -len(str(s))))
        for m in re.finditer(rf"(?<![\w])({alt})\s*[-–—]\s*({alt})(?![\w])", t):
            i, j = level_ids.index(m.group(1)), level_ids.index(m.group(2))
            out += [x for x in level_ids[min(i, j):max(i, j) + 1] if x not in out]
        for lid in other:
            if lid not in out and re.search(rf"(?<![\w]){re.escape(lid)}(?![\w])", t):
                out.append(lid)
    for m in re.finditer(r"\b(?:L|levels?\s*|lvl\s*)(\d{1,2})\s*(?:[-–—]|to)\s*(?:L|level\s*)?(\d{1,2})\b",
                         t, re.I):
        a, b = int(m.group(1)), int(m.group(2))
        out += [nums[k] for k in range(min(a, b), max(a, b) + 1) if k in nums]
    if not out:
        for m in re.finditer(r"\b(?:L|level\s*|lvl\s*)(\d{1,2})\b", t, re.I):
            k = int(m.group(1))
            if k in nums and nums[k] not in out:
                out.append(nums[k])
    rf = roof_level(level_ids)
    if rf and re.search(r"\broof|\bRF\b|\bdak\b", t, re.I) and rf not in out:
        out.append(rf)
    if ground and re.search(r"ground floor|ground slab|begane grond", t, re.I) and ground not in out:
        out.append(ground)
    return out


def level_label(levels: list[str]) -> str | None:
    if not levels:
        return None
    return levels[0] if len(levels) == 1 else f"{levels[0]}-{levels[-1]}"


# ------------------------------------------------------------------ input discovery
def _walk(base: Path, exts: set, max_depth: int = 4, max_files: int = 5000):
    base = Path(base)
    if not base.is_dir():
        return []
    out = []
    for p in sorted(base.rglob("*")):
        if len(out) >= max_files:
            break
        rel = p.relative_to(base).parts
        if len(rel) > max_depth or any(x in SKIP_PARTS for x in rel[:-1]) or p.name.startswith(("~$", ".")):
            continue
        if p.is_file() and p.suffix.lower() in exts:
            out.append(p)
    return out


def _sniff_table(path: Path) -> str | None:
    """'programme' or 'cost_plan' from header words of an Excel/CSV file."""
    rows = _table_rows(path, max_rows=25)
    best = None
    for sheet, rr in rows.items():
        for r in rr:
            words = " ".join(str(c).lower() for c in r if c is not None)
            if re.search(r"predecessor|\bpreds?\b", words) or (re.search(r"duration|\bdur\b", words)
                                                               and re.search(r"\bstart\b|finish", words)):
                return "programme"
            if re.search(r"amount|budget|bedrag|\btotal\b|\btotaal\b", words) and re.search(r"descr|element|omschr", words):
                best = "cost_plan"
    return best


def _table_rows(path: Path, max_rows: int | None = None) -> dict:
    path = Path(path)
    if path.suffix.lower() == ".csv":
        import csv
        with open(path, newline="", encoding="utf-8-sig", errors="replace") as f:
            rr = []
            for i, r in enumerate(csv.reader(f)):
                if max_rows and i >= max_rows:
                    break
                rr.append([c if c != "" else None for c in r])
        return {"csv": rr}
    from openpyxl import load_workbook
    wb = load_workbook(path, read_only=True, data_only=True)
    out = {}
    for ws in wb.worksheets:
        rr = []
        for i, r in enumerate(ws.iter_rows(values_only=True)):
            if max_rows and i >= max_rows:
                break
            rr.append(list(r))
        out[ws.title] = rr
    wb.close()
    return out


def discover(project: Path, source: Path | None = None) -> dict:
    """Find 5D inputs. Returns dict of lists of Paths (read-only)."""
    P = Path(project)
    inp = {"ifc": [], "dxf": [], "pdf": [], "blueprints": [], "building_model": None, "cost_plan": [],
           "programme": [], "mesh": [], "concept_model": None, "all": []}
    bases = [P / d for d in DRAWING_DIRS] + ([Path(source)] if source else [])
    for base in bases + [P / DESIGN_DIR]:     # 3D exports (SketchUp/Blender): GLB/glTF/OBJ, read-only
        for p in _walk(base, MESH_EXTS, max_depth=5):
            if any(MESH_SKIP_DIR_RE.match(x) for x in p.relative_to(base).parts[:-1]):
                continue
            if p not in inp["mesh"]:
                inp["mesh"].append(p)
    cms = [p for p in _walk(P / DESIGN_DIR, {".json"}, max_depth=5)
           if re.search(r"concept.?model", p.name, re.I) and not re.search(r"supersed|old|archive|backup", p.name, re.I)]
    for p in sorted(cms, key=lambda p: (p.name.lower() != "concept_model.json", -p.stat().st_mtime)):
        try:
            d = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(d, dict) and ({"measured", "levels_new", "keys_per_level"} & set(d)):
            inp["concept_model"] = p
            break
    for base in bases:
        for p in _walk(base, {".ifc", ".dxf", ".pdf", ".json"}):
            low = p.name.lower()
            if p.suffix.lower() == ".json":
                if low == "building_model.json" and inp["building_model"] is None:
                    inp["building_model"] = p
                elif "blueprint" in low:
                    inp["blueprints"].append(p)
                continue
            if "report" in low:
                continue
            inp[p.suffix.lower()[1:]].append(p)
    for d in COST_DIRS + PROG_DIRS:
        for p in _walk(P / d, {".xlsx", ".xlsm", ".csv", ".xml"}, max_depth=2):
            if p in inp["cost_plan"] or p in inp["programme"]:
                continue
            if p.suffix.lower() == ".xml":
                if d in PROG_DIRS and _is_mspdi(p):
                    inp["programme"].append(p)
                continue
            kind = _sniff_table(p)
            if kind == "programme" and d in PROG_DIRS:
                inp["programme"].append(p)
            elif kind == "cost_plan" and d in COST_DIRS:
                inp["cost_plan"].append(p)
    if source:
        for p in _walk(Path(source), {".xlsx", ".xml", ".csv"}):
            low = p.name.lower()
            if p.suffix.lower() == ".xml" and _is_mspdi(p):
                inp["programme"].append(p)
            elif re.search(r"cost|kosten|begroting|raming|budget", low) and _sniff_table(p) == "cost_plan":
                inp["cost_plan"].append(p)
            elif re.search(r"programme|program|planning|schedule", low) and _sniff_table(p) == "programme":
                inp["programme"].append(p)
    inp["all"] = sorted({*inp["ifc"], *inp["dxf"], *inp["pdf"], *inp["blueprints"], *inp["cost_plan"],
                         *inp["programme"], *([inp["building_model"]] if inp["building_model"] else []),
                         *inp["mesh"], *([inp["concept_model"]] if inp["concept_model"] else [])})
    return inp


def _is_mspdi(p: Path) -> bool:
    try:
        head = Path(p).read_bytes()[:4000].decode("utf-8", "ignore")
    except OSError:
        return False
    return "schemas.microsoft.com/project" in head or "<Project" in head and "<Tasks" in head


def input_manifest(inp: dict, base: Path) -> dict:
    return {_rel(p, base): _sha(p) for p in inp["all"]}


# ------------------------------------------------------------------ drawing sheets
SHEET_RE = re.compile(r"\b([A-Z]{1,3}-\d{2,4}[A-Z]?)\b")


def sheet_infos(path: Path, level_ids: list[str], base: Path, ground: str | None) -> list[dict]:
    """One entry per sheet (PDF page / DXF / IFC): sheet id, levels, drawing kind."""
    path = Path(path)
    texts = []
    try:
        if path.suffix.lower() == ".pdf":
            import pymupdf
            with pymupdf.open(str(path)) as doc:
                texts = [pg.get_text() for pg in doc]
        elif path.suffix.lower() == ".dxf":
            import ezdxf
            msp = ezdxf.readfile(str(path)).modelspace()
            texts = [" ".join(getattr(e.dxf, "text", "") or "" for e in msp.query("TEXT"))
                     + " " + " ".join(e.text for e in msp.query("MTEXT"))]
        else:
            texts = [path.stem]
    except Exception as exc:  # unreadable file -> listed, not guessed
        return [{"sheet": path.stem, "levels": [], "kind": "drawing", "file": _rel(path, base),
                 "notes": f"could not read: {type(exc).__name__}"}]
    out = []
    for i, t in enumerate(texts or [""]):
        m = SHEET_RE.search(path.stem.upper()) or SHEET_RE.search(t or "")
        sheet = m.group(1) if m else (path.stem + (f" p{i + 1}" if len(texts) > 1 else ""))
        both = f"{path.stem.replace('_', ' ')} {t}"
        lower = both.lower()
        kind = "site_plan" if re.search(r"site plan|situatie|siteplan", lower) else (
            "ifc" if path.suffix.lower() == ".ifc" else "drawing")
        dkind = ("site plan" if kind == "site_plan" else "elevation" if re.search(r"elevation|gevel", lower)
                 else "section" if re.search(r"section|doorsnede", lower) else
                 "model" if kind == "ifc" else "plan")
        lv = [] if kind != "drawing" or dkind == "elevation" else levels_in_text(
            path.stem.replace("_", " ") + " " + " ".join(re.findall(r"(?i)level\s+\w+|\bL\d{1,2}\b plan", t or "")),
            level_ids, ground)
        out.append({"sheet": sheet, "levels": lv, "kind": kind, "dkind": dkind, "file": _rel(path, base),
                    "notes": f"{dkind}" + (f"; levels {', '.join(lv)}" if lv else "")})
    return out


# ------------------------------------------------------------------ elements: IFC / blueprint / DXF / MEP
def _ifc_box(el, scale: float, settings_holder: dict):
    """Axis-aligned box in metres. Fast path for un-rotated extruded rectangles, else ifcopenshell.geom."""
    try:
        pl = el.ObjectPlacement
        rep = el.Representation
        if pl is not None and pl.is_a("IfcLocalPlacement") and pl.PlacementRelTo is None and rep:
            rp = pl.RelativePlacement
            if getattr(rp, "Axis", None) is None and getattr(rp, "RefDirection", None) is None:
                items = [it for r in rep.Representations for it in r.Items]
                if len(items) == 1 and items[0].is_a("IfcExtrudedAreaSolid"):
                    s = items[0]
                    prof = s.SweptArea
                    if (prof.is_a("IfcRectangleProfileDef") and tuple(s.ExtrudedDirection.DirectionRatios)
                            == (0.0, 0.0, 1.0) and getattr(s.Position, "Axis", None) is None):
                        loc = [float(v) for v in rp.Location.Coordinates] + [0.0] * (3 - len(rp.Location.Coordinates))
                        sp = list(s.Position.Location.Coordinates) + [0.0]
                        pc = list(prof.Position.Location.Coordinates) if prof.Position else [0.0, 0.0]
                        x0 = loc[0] + sp[0] + pc[0] - prof.XDim / 2
                        y0 = loc[1] + sp[1] + pc[1] - prof.YDim / 2
                        z0 = loc[2] + sp[2]
                        mn = [x0, y0, z0]
                        mx = [x0 + prof.XDim, y0 + prof.YDim, z0 + s.Depth]
                        return [round(v * scale, 3) for v in mn], [round(v * scale, 3) for v in mx]
    except (AttributeError, TypeError, IndexError):
        pass
    try:
        import ifcopenshell.geom as geom
        if "s" not in settings_holder:
            st = geom.settings()
            for key in ("use-world-coords", "USE_WORLD_COORDS"):
                try:
                    st.set(key if isinstance(key, str) and "-" in key else getattr(st, key), True)
                    break
                except Exception:
                    continue
            settings_holder["s"] = st
        sh = geom.create_shape(settings_holder["s"], el)
        v = np.array(sh.geometry.verts, dtype=float).reshape(-1, 3)
        if not len(v):
            return None
        return [round(float(x), 3) for x in v.min(0)], [round(float(x), 3) for x in v.max(0)]
    except Exception:
        return None


def _infer_kind(el, name: str, psets: dict) -> str | None:
    n = (name or "").lower()
    if el.is_a("IfcDistributionElement"):
        return "mep"
    if el.is_a("IfcFooting") or el.is_a("IfcPile"):
        return "foundation"
    if el.is_a("IfcSlab"):
        return "roof" if getattr(el, "PredefinedType", None) == "ROOF" else "slab"
    if el.is_a("IfcRoof") or (el.is_a("IfcCovering") and "roof" in n):
        return "roof"
    if el.is_a("IfcColumn"):
        return "column"
    if el.is_a("IfcBeam") or el.is_a("IfcMember"):
        return "beam"
    if el.is_a("IfcWall"):
        ext = (psets.get("Pset_WallCommon") or {}).get("IsExternal")
        if re.search(r"core|stair|lift|shaft|kern|elev", n):
            return "core"
        if ext or re.search(r"\bext|facade|gevel|exterior|outer", n):
            return "facade"
        return "wall"
    if el.is_a("IfcCurtainWall") or el.is_a("IfcPlate"):
        return "facade"
    if el.is_a("IfcWindow"):
        return "window"
    if el.is_a("IfcStair") or el.is_a("IfcStairFlight") or el.is_a("IfcRamp"):
        return "stair"
    if el.is_a("IfcBuildingElementProxy"):
        return "site"
    return None


def elements_from_ifc(path: Path, skip_mep: bool) -> tuple[list, list, list]:
    """(levels, raw elements, notes). Raw element: id, kind, level, min, max, material, category, system."""
    import ifcopenshell
    import ifcopenshell.util.element as ue
    import ifcopenshell.util.unit as uu
    m = ifcopenshell.open(str(path))
    scale = uu.calculate_unit_scale(m)
    storeys = sorted(m.by_type("IfcBuildingStorey"), key=lambda s: float(s.Elevation or 0.0))
    levels = [{"id": (s.Name or f"S{i}").strip(), "elevation_m": round(float(s.Elevation or 0.0) * scale, 3)}
              for i, s in enumerate(storeys)]
    notes, out, seen, holder, skipped = [], [], set(), {}, {}
    for el in m.by_type("IfcElement"):
        if el.is_a("IfcOpeningElement") or el.is_a("IfcVirtualElement") or el.is_a("IfcFeatureElement"):
            continue
        if skip_mep and el.is_a("IfcDistributionElement"):
            continue
        psets = ue.get_psets(el)
        p5 = psets.get("Toolkit_5D") or {}
        name = el.Name or el.GlobalId
        kind = p5.get("kind") or _infer_kind(el, name, psets)
        if kind is None:
            skipped[el.is_a()] = skipped.get(el.is_a(), 0) + 1
            continue
        box = _ifc_box(el, scale, holder)
        if box is None:
            skipped[el.is_a() + " (no geometry)"] = skipped.get(el.is_a() + " (no geometry)", 0) + 1
            continue
        cont = ue.get_container(el)
        level = (cont.Name.strip() if cont is not None and cont.is_a("IfcBuildingStorey") and cont.Name else
                 _level_for_z(levels, box[0][2]))
        eid = name if name not in seen else f"{name}-{el.GlobalId[:6]}"
        seen.add(eid)
        material = p5.get("material")
        if not material:
            mat = ue.get_material(el)
            mname = (getattr(mat, "Name", "") or "").lower() if mat is not None else ""
            material = next((k for k in ("steel", "glass", "timber", "concrete") if k in mname),
                            KIND_MATERIAL.get(kind, "concrete"))
        system = None
        if kind == "mep":
            sy = _quantities._systems_of(el) or [(psets.get("Toolkit_MEP") or {}).get("system", "mep")]
            system = sy[0]
        out.append({"id": eid, "kind": kind, "level": level, "min": box[0], "max": box[1], "material": material,
                    "category": p5.get("category"), "trade": p5.get("trade"), "system": system,
                    "ifc_class": el.is_a()})
    if skipped:
        notes.append("IFC elements not shown in 5D (no 5D kind or no geometry): " +
                     ", ".join(f"{k} x{v}" for k, v in sorted(skipped.items())))
    return levels, out, notes


def _level_for_z(levels: list[dict], z: float) -> str | None:
    chosen = levels[0]["id"] if levels else None
    for lv in levels:
        if z >= lv["elevation_m"] - 0.5:
            chosen = lv["id"]
    return chosen


def elements_from_blueprints(paths: list[Path]) -> tuple[list, list, list]:
    levels, out = {}, []
    for p in paths:
        bp = json.loads(Path(p).read_text())
        for lv in bp.get("levels", []):
            levels[lv.get("id", lv["name"])] = {"id": lv.get("id", lv["name"]), "elevation_m": float(lv["elevation_m"])}
        els, _ = _bim.structure_elements(bp)
        lvmap = {lv["name"]: lv for lv in bp.get("levels", [])}
        for e in els:
            lv = next((w.get("level") for k in ("walls", "slabs", "columns", "beams") for w in bp.get(k, [])
                       if w["id"] == e["id"]), None)
            low = e["id"].lower()
            kind = {"IfcSlab": "slab", "IfcColumn": "column", "IfcBeam": "beam"}.get(e["ifc_class"])
            if kind is None:
                kind = "core" if re.search(r"core|stair|elev|shaft", low) else (
                    "facade" if re.search(r"ext", low) else "wall")
            out.append({"id": e["id"], "kind": kind, "level": lv, "min": e["min_m"], "max": e["max_m"],
                        "material": KIND_MATERIAL[kind], "category": None, "trade": None, "system": None,
                        "source_file": p})
        walls = {w["id"]: w for w in bp.get("walls", [])}
        for o in bp.get("openings", []):
            w = walls.get(o.get("wall_id"))
            if o.get("type") != "window" or not w or "at_m" not in o:
                continue
            e0 = float(lvmap.get(w["level"], {"elevation_m": 0}).get("elevation_m", 0))
            mn, mx = _opening_box(w, o, e0)
            out.append({"id": f"E-{o['id']}", "kind": "window", "level": w["level"], "min": mn, "max": mx,
                        "material": "glass", "category": None, "trade": None, "system": None, "source_file": p})
    lv = sorted(levels.values(), key=lambda x: x["elevation_m"])
    return lv, out, ["Elements from blueprint JSON (no IFC found): walls, slabs, columns, beams, windows."]


def _opening_box(w: dict, o: dict, e0: float):
    (x0, y0), (x1, y1) = w["start_m"], w["end_m"]
    t = w["thickness_mm"] / 1000.0 + 0.06
    cx, cy = o["at_m"]
    half = float(o["width_m"]) / 2
    z0 = e0 + float(o.get("sill_m", 0.0) or 0.0)
    z1 = z0 + float(o["height_m"])
    if abs(y0 - y1) < 1e-6:
        mn, mx = [cx - half, y0 - t / 2, z0], [cx + half, y0 + t / 2, z1]
    else:
        mn, mx = [x0 - t / 2, cy - half, z0], [x0 + t / 2, cy + half, z1]
    return [round(v, 3) for v in mn], [round(v, 3) for v in mx]


DXF_UNITS_M = {1: 0.0254, 2: 0.3048, 4: 0.001, 5: 0.01, 6: 1.0, 14: 0.1}   # $INSUNITS -> metres
DXF_UNIT_NAME = {0: "unitless", 1: "inch", 2: "ft", 4: "mm", 5: "cm", 6: "m", 14: "dm"}
ISO_SHEETS_MM = {"A0": (1189, 841), "A1": (841, 594), "A2": (594, 420), "A3": (420, 297), "A4": (297, 210)}
SHEET_SCALES = (1, 50, 100, 200, 500, 1000)
FRAME_LAYER_RE = re.compile(r"frame|kader|title|border|stempel|sheet|cartouche|rand", re.I)
OUTLINE_LAYER_RE = re.compile(r"wall|muur|wand|gevel|outline|contour|slab|vloer|facade|footprint", re.I)
MAX_FOOTPRINT_M2 = 250000.0      # sanity: larger footprint = wrong scale (multi-building site models ~50,000 m2)
MAX_STOREY_H_M = 50.0            # sanity: one storey taller than this = wrong scale
MAX_PLAN_DIM_M = 1000.0          # sanity: plan dimension larger than this = wrong scale


def sheet_frame_match(w_mm: float, h_mm: float, tol: float = 0.05) -> str | None:
    """'A1 @ 1:100' when a w x h (mm, real size) rectangle matches an ISO sheet (or its inner border) x scale."""
    a, b = max(w_mm, h_mm), min(w_mm, h_mm)
    for name, (sw, sh) in ISO_SHEETS_MM.items():
        for s in SHEET_SCALES:
            if abs(a - sw * s) <= tol * sw * s and abs(b - sh * s) <= tol * sh * s:
                return f"{name} @ 1:{s}"
    return None


def dxf_outline(path: Path) -> dict:
    """Building outline of one DXF plan sheet in metres: scale by $INSUNITS, exclude sheet frames/title blocks,
    take the largest credible closed polyline (outline layers preferred). Never invents geometry: returns
    {'outline': None, 'required': '...'} when nothing credible remains or the scale fails the sanity limits."""
    import ezdxf
    doc = ezdxf.readfile(str(path))
    ins = int(doc.header.get("$INSUNITS", 0) or 0)
    msp = doc.modelspace()
    polys = []
    for e in list(msp.query("LWPOLYLINE")) + list(msp.query("POLYLINE")):
        try:
            closed = e.closed if e.dxftype() == "LWPOLYLINE" else e.is_closed
            pts = [(q[0], q[1]) for q in e.get_points()] if e.dxftype() == "LWPOLYLINE" else \
                [(v.dxf.location[0], v.dxf.location[1]) for v in e.vertices]
        except Exception:
            continue
        if not closed or len(pts) < 3:
            continue
        xs, ys = [q[0] for q in pts], [q[1] for q in pts]
        area = 0.5 * abs(sum(xs[i] * ys[i - 1] - xs[i - 1] * ys[i] for i in range(len(pts))))
        polys.append({"layer": e.dxf.layer, "n": len(pts), "bbox": (min(xs), min(ys), max(xs), max(ys)),
                      "area": area})
    notes = []
    if ins in DXF_UNITS_M:
        k = DXF_UNITS_M[ins]
    else:   # unitless: decide from the drawing itself and say so
        big = max((max(p["bbox"][2] - p["bbox"][0], p["bbox"][3] - p["bbox"][1]) for p in polys), default=0.0)
        k = 0.001 if big > 2000 else 1.0
        notes.append(f"$INSUNITS={ins} (unitless) - ASSUMED {'mm' if k == 0.001 else 'm'} from drawing size")
    frames, cands = [], []
    for p in sorted(polys, key=lambda q: -q["area"]):
        x0, y0, x1, y1 = p["bbox"]
        w_m, h_m = (x1 - x0) * k, (y1 - y0) * k
        p.update(w_m=w_m, h_m=h_m, area_m2=p["area"] * k * k)
        sheet = sheet_frame_match(w_m * 1000, h_m * 1000) if p["n"] in (4, 5) else None
        on_frame_layer = bool(FRAME_LAYER_RE.search(p["layer"]))
        if on_frame_layer or (sheet and not OUTLINE_LAYER_RE.search(p["layer"])):
            frames.append(f"{p['layer']} {w_m:,.1f} x {h_m:,.1f} m" + (f" (= {sheet} sheet)" if sheet else ""))
            continue
        if p["area_m2"] < 4.0:
            continue
        cands.append(p)
    pref = [p for p in cands if OUTLINE_LAYER_RE.search(p["layer"])]
    pool = pref or cands
    best = max(pool, key=lambda p: p["area_m2"]) if pool else None
    res = {"units": DXF_UNIT_NAME.get(ins, str(ins)), "scale_to_m": k, "frames_excluded": frames, "notes": notes,
           "outline": None, "layer": None, "required": None}
    if best is None:
        res["required"] = (f"{Path(path).name}: no credible building outline (closed polyline) besides the sheet "
                           f"frame/title block - supply the outline or an IFC/GLB model")
        return res
    if best["area_m2"] > MAX_FOOTPRINT_M2 or max(best["w_m"], best["h_m"]) > MAX_PLAN_DIM_M:
        res["required"] = (f"{Path(path).name}: outline {best['w_m']:,.0f} x {best['h_m']:,.0f} m "
                           f"({best['area_m2']:,.0f} m2) fails the sanity limit (> {MAX_FOOTPRINT_M2:,.0f} m2 or > "
                           f"{MAX_PLAN_DIM_M:,.0f} m) - wrong units/scale ($INSUNITS={ins}); not priced")
        return res
    x0, y0, x1, y1 = best["bbox"]
    res.update(outline=(x0 * k, y0 * k, x1 * k, y1 * k), layer=best["layer"], area_m2=best["area_m2"],
               preferred_layer=bool(pref))
    return res


def elements_from_dxf(paths: list[Path], level_ids: list[str], levels_hint: list[dict] | None = None
                      ) -> tuple[list, list, list]:
    """DXF fallback: building outline per plan sheet -> slab for that level (metres, frames excluded).
    Returns (levels, elements, notes); notes starting 'REQUIRED INPUT' must become questions."""
    out, levels, notes = [], [], []
    ids = level_ids or [f"L{k}" for k in range(0, 30)]
    hint = {lv["id"]: lv["elevation_m"] for lv in (levels_hint or [])}
    plans = []
    for p in paths:
        lv = levels_in_text(Path(p).stem.replace("_", " "), ids)
        if lv:
            plans.append((p, lv[0]))
    has_l0 = any(_level_num(lv) == 0 for _, lv in plans)
    assumed_h = False
    for p, lid in plans:
        try:
            r = dxf_outline(p)
        except Exception as exc:
            notes.append(f"REQUIRED INPUT: {Path(p).name} could not be read ({type(exc).__name__}).")
            continue
        notes += [f"{Path(p).name}: {n}" for n in r["notes"]]
        if r["frames_excluded"]:
            notes.append(f"{Path(p).name}: units {r['units']} (x{r['scale_to_m']:g} to m); sheet frame/title "
                         f"block excluded: {'; '.join(r['frames_excluded'][:3])}"
                         + (f" (+{len(r['frames_excluded']) - 3} more)" if len(r['frames_excluded']) > 3 else ""))
        if r["required"]:
            notes.append("REQUIRED INPUT: " + r["required"])
            continue
        if lid in hint:
            z = float(hint[lid])
        else:
            kk = _level_num(lid) or 0
            z = 3.0 * (kk if has_l0 else max(kk - 1, 0))
            assumed_h = True
        x0, y0, x1, y1 = r["outline"]
        if lid not in {lv["id"] for lv in levels}:
            levels.append({"id": lid, "elevation_m": z})
        out.append({"id": f"E-{lid}-SLAB-DXF", "kind": "slab", "level": lid,
                    "min": [round(x0, 3), round(y0, 3), z - 0.2], "max": [round(x1, 3), round(y1, 3), z],
                    "material": "concrete", "category": None, "trade": None, "system": None, "source_file": p})
        notes.append(f"{Path(p).name}: level {lid} outline {x1 - x0:.1f} x {y1 - y0:.1f} m from layer {r['layer']}"
                     + ("" if r.get("preferred_layer") else " (no wall/outline layer - largest closed polyline)"))
    if out:
        notes.append("DXF fallback: one slab outline per plan sheet (bounding box of the outline)"
                     + ("; storey height 3.0 m ASSUMED (confirm)." if assumed_h else "; elevations from the concept "
                                                                                    "model / project levels."))
    return sorted(levels, key=lambda x: x["elevation_m"]), out, notes


# ------------------------------------------------------------------ concept model / project levels
LEVEL_ID_RE = re.compile(r"(?<![A-Za-z0-9])([A-Z]{1,3}-?\d{1,2})(?![0-9])")
NOT_STOREY_RE = re.compile(r"ridge|\bnok\b|\btop\b|parapet|eaves|goot|\bkap\b", re.I)


def _levels_from_mapping(mp: dict, notes: list, what: str) -> list[dict]:
    out, seen = [], set()
    for name, z in mp.items():
        zf = _num(z)
        if zf is None:
            continue
        m = LEVEL_ID_RE.search(str(name))
        if not m:
            notes.append(f"{what}: '{name}' (+{zf:.2f} m) is not a storey (no level id) - not used as a level")
            continue
        if NOT_STOREY_RE.search(str(name)) and not re.search(r"suite|room|guest|floor|vloer", str(name), re.I):
            notes.append(f"{what}: '{name}' treated as a roof/ridge height, not a storey")
            continue
        lid = m.group(1).replace("-", "")
        if lid in seen:
            continue
        seen.add(lid)
        out.append({"id": lid, "elevation_m": round(zf, 3), "name": str(name)})
    return sorted(out, key=lambda x: x["elevation_m"])


def concept_levels(path: Path) -> tuple[list, list, dict]:
    """Levels from a concept model JSON: levels_new, else measured.levels*, else top-level levels, else the
    '+z.zz' elevations in keys_per_level. Returns (levels, notes, info); info = {'keys_per_level', 'total_keys',
    'gfa_ref' (per-level reference areas: gfa_m2 / measured.gfa_measured_m2 / measured.plates_m2)}."""
    d = json.loads(Path(path).read_text())
    notes: list = []
    meas = d.get("measured") or {}
    cands = [("levels_new", d.get("levels_new"))]
    cands += [(f"measured.{k}", meas[k]) for k in meas if k.startswith("levels") and isinstance(meas[k], dict)]
    cands += [("levels", d.get("levels"))]
    kpl = d.get("keys_per_level") or {}
    cands += [("keys_per_level", {k: m.group(1) for k in kpl if (m := re.search(r"\+(\d+(?:\.\d+)?)", str(k)))})]
    levels, what = [], None
    for what, mp in cands:
        if isinstance(mp, dict) and mp:
            levels = _levels_from_mapping(mp, notes, f"concept model {what}")
            if levels:
                break
    ref = d.get("gfa_m2") if isinstance(d.get("gfa_m2"), dict) else (
        meas.get("gfa_measured_m2") or meas.get("plates_m2") or {})
    info = {"keys_per_level": kpl or None, "total_keys": d.get("total_keys"), "gfa_ref": ref,
            "gfa_total": d.get("gfa_total_m2"), "levels_key": what, "version": d.get("version")}
    return levels, notes, info


def project_levels(project: Path) -> list[dict]:
    """Optional `levels:` in project.yaml - list of {id|name, elevation_m} or a mapping name -> elevation."""
    py = Path(project) / "project.yaml"
    if not py.exists():
        return []
    try:
        import yaml
        y = yaml.safe_load(py.read_text()) or {}
    except Exception:
        return []
    lv = y.get("levels")
    if isinstance(lv, dict):
        return _levels_from_mapping(lv, [], "project.yaml levels")
    out = []
    for x in lv or []:
        if isinstance(x, dict) and _num(x.get("elevation_m", x.get("elevation"))) is not None:
            out.append({"id": str(x.get("id") or x.get("name")),
                        "elevation_m": float(_num(x.get("elevation_m", x.get("elevation"))))})
    return sorted(out, key=lambda x: x["elevation_m"])


# ------------------------------------------------------------------ GLB / glTF / OBJ (SketchUp / Blender exports)
MESH_EXTS = {".glb", ".gltf", ".obj"}
MESH_SKIP_DIR_RE = re.compile(r"^(assets?|textures?|tex|hdri|renders?|library|lib|furniture|props?|materials?|"
                              r"thumbnails?|cache)$", re.I)
MESH_MAX_ELEMENTS = 8000
MESH_MAX_SITE = 400
MESH_MESH_FACES = 200          # components up to this many faces may carry their mesh (non-box shapes)
MESH_MESH_BUDGET = 60000       # total faces exported as meshes
GLB_STOREY_H = 3.2             # z-band storey height when no levels are given (assumption, logged)
_CTX_TOK = {"ctx", "context", "surrounding", "surroundings", "nbr", "neighbour", "neighbor", "existing", "env"}
_MESH_RULES = [   # (group, token prefixes) - matched on material name first, then node name
    ("window", ("glass", "glaz", "win")),
    ("pool", ("pool", "water")),
    ("roof", ("gable", "tile", "ridge", "roof", "dak", "pan")),
    ("facade", ("facade", "gevel", "stone", "band", "fin", "fins", "cladding", "render", "stucco", "plaster")),
    ("structure", ("concrete", "beton", "frame", "slab", "vloer", "column", "kolom", "beam", "balk", "core",
                   "struct", "wall", "muur", "wand")),
    ("site", ("paver", "pavers", "paving", "grass", "lawn", "road", "kerb", "curb", "asphalt", "sidewalk",
              "street", "parking", "terrain", "ground")),
]
_TREE_TOK = ("palm", "tree", "leaf", "leaves", "frond", "trunk", "shrub", "plant", "bush", "hedge", "foliage")
_FFE_TOK = ("lamp", "light", "chair", "table", "sofa", "bed", "furn", "cabana", "umbrella", "parasol", "neon",
            "fab", "tab", "cushion", "stool", "sign", "car", "person", "people", "ceil")


def _toks(s: str) -> list[str]:
    return [t for t in re.split(r"[^a-z0-9]+", str(s or "").lower()) if t]


def _tok_hit(toks: list[str], prefixes) -> bool:
    return any(t.startswith(p) for t in toks for p in prefixes)


def mesh_classify(node: str, material: str) -> str:
    """Group of a mesh node: context|tree|other|window|pool|roof|facade|structure|site|unclassified."""
    nt, mt = _toks(node), _toks(material)
    if nt and nt[0] in _CTX_TOK:
        return "context"
    if _tok_hit(nt + mt, _TREE_TOK):
        return "tree"
    if _tok_hit(nt, _FFE_TOK) or _tok_hit(mt, _FFE_TOK):
        return "other"
    for toks in (mt, nt):
        for grp, pre in _MESH_RULES:
            if _tok_hit(toks, pre):
                return grp
    return "unclassified"


def _site_material(node: str, material: str) -> str:
    t = _toks(node) + _toks(material)
    if _tok_hit(t, ("asphalt", "road", "street", "parking")):
        return "asphalt"
    if _tok_hit(t, ("grass", "lawn", "terrain", "ground")):
        return "grass"
    if _tok_hit(t, _TREE_TOK):
        return "tree"
    if _tok_hit(t, ("glass", "win")):
        return "glass"
    if _tok_hit(t, ("paver", "paving", "kerb", "curb", "sidewalk")):
        return "paving"
    return "render"


def _hex(rgba) -> str | None:
    try:
        r, g, b = [int(v) for v in list(rgba)[:3]]
    except (TypeError, ValueError):
        return None
    return f"#{r:02X}{g:02X}{b:02X}"


def load_mesh_components(path: Path) -> tuple[list, list]:
    """Connected components (Z-up, metres) of every named mesh in a GLB/glTF/OBJ. glTF is Y-up by spec; OBJ is
    ASSUMED Y-up (Blender/SketchUp default). Ground/terrain planes are dropped. Returns (components, notes)."""
    import trimesh
    path = Path(path)
    sc = trimesh.load(str(path), force="scene")
    yup = np.array([[1, 0, 0, 0], [0, 0, -1, 0], [0, 1, 0, 0], [0, 0, 0, 1]], dtype=float)  # (x,y,z)->(x,-z,y)
    comps, dropped, notes = [], [], []
    for node in sc.graph.nodes_geometry:
        T, gname = sc.graph[node]
        g = sc.geometry.get(gname)
        if g is None or not hasattr(g, "faces") or len(g.faces) == 0:
            continue
        m = g.copy()
        m.apply_transform(yup @ T)
        mat = getattr(getattr(m.visual, "material", None), "name", None) or ""
        col = None
        vm = getattr(m.visual, "material", None)
        if vm is not None:
            col = _hex(getattr(vm, "baseColorFactor", None)) if getattr(vm, "baseColorFactor", None) is not None \
                else _hex(getattr(vm, "main_color", None))
        try:
            m.merge_vertices(merge_tex=True, merge_norm=True)
        except TypeError:
            m.merge_vertices()
        parts = m.split(only_watertight=False) if len(m.faces) > 1 else [m]
        for k, pm in enumerate(parts):
            mn, mx = pm.bounds
            dx, dy, dz = mx - mn
            if max(dx, dy) > 500.0 or (dz < 0.05 and max(dx, dy) > 200.0):
                dropped.append(f"{node} ({max(dx, dy):,.0f} m x {dz:.2f} m)")
                continue
            comps.append({"node": str(node), "material": mat, "colour": col, "k": k, "mesh": pm,
                          "min": [float(v) for v in mn], "max": [float(v) for v in mx],
                          "group": mesh_classify(str(node), mat)})
    notes.append(f"{path.name}: {'glTF Y-up' if path.suffix.lower() != '.obj' else 'OBJ (Y-up ASSUMED)'} converted "
                 f"to Z-up; {len(comps)} connected components from {len(sc.graph.nodes_geometry)} mesh nodes")
    if dropped:
        notes.append("Ground/terrain planes dropped (> 500 m, or < 0.05 m thick and > 200 m wide): " +
                     ", ".join(dropped[:5]) + (f" (+{len(dropped) - 5} more)" if len(dropped) > 5 else ""))
    return comps, notes


class _Grid:
    """Plan raster for union areas (cells of `cell` m)."""

    def __init__(self, x0, y0, x1, y1, cell=0.25, max_n=1600):
        span = max(x1 - x0, y1 - y0, 1.0)
        self.cell = max(cell, span / max_n)
        self.x0, self.y0 = x0, y0
        self.nx = int(math.ceil((x1 - x0) / self.cell)) + 1
        self.ny = int(math.ceil((y1 - y0) / self.cell)) + 1

    def empty(self):
        return np.zeros((self.ny, self.nx), dtype=bool)

    def area(self, mask) -> float:
        return float(mask.sum()) * self.cell * self.cell

    def perimeter(self, mask) -> float:
        m = np.pad(mask, 1)
        edges = np.count_nonzero(m[1:, :] != m[:-1, :]) + np.count_nonzero(m[:, 1:] != m[:, :-1])
        return float(edges) * self.cell

    def tris(self, tri2d, mask=None, weights=None):
        """Rasterise triangles (n,3,2): a cell is set when its centre lies inside a triangle. With `weights`
        (one per triangle) `mask` is a float array that keeps the max weight per cell (overlaps counted once)."""
        if mask is None:
            mask = self.empty() if weights is None else np.zeros((self.ny, self.nx))
        c = self.cell
        for ti, t in enumerate(np.asarray(tri2d, dtype=float)):
            (ax, ay), (bx, by), (cx, cy) = t
            den = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
            if abs(den) < 1e-12:
                continue
            i0 = max(int((min(ax, bx, cx) - self.x0) / c), 0)
            i1 = min(int((max(ax, bx, cx) - self.x0) / c) + 1, self.nx - 1)
            j0 = max(int((min(ay, by, cy) - self.y0) / c), 0)
            j1 = min(int((max(ay, by, cy) - self.y0) / c) + 1, self.ny - 1)
            if i1 < i0 or j1 < j0:
                continue
            X, Y = np.meshgrid(self.x0 + (np.arange(i0, i1 + 1) + 0.5) * c, self.y0 + (np.arange(j0, j1 + 1) + 0.5) * c)
            l1 = ((by - cy) * (X - cx) + (cx - bx) * (Y - cy)) / den
            l2 = ((cy - ay) * (X - cx) + (ax - cx) * (Y - cy)) / den
            ins = (l1 >= -1e-9) & (l2 >= -1e-9) & (1 - l1 - l2 >= -1e-9)
            if weights is None:
                mask[j0:j1 + 1, i0:i1 + 1] |= ins
            else:
                sub = mask[j0:j1 + 1, i0:i1 + 1]
                sub[ins] = np.maximum(sub[ins], weights[ti])
        return mask

    def segs(self, seg2d, mask=None):
        mask = self.empty() if mask is None else mask
        for (ax, ay), (bx, by) in np.asarray(seg2d, dtype=float):
            n = max(int(math.hypot(bx - ax, by - ay) / (self.cell * 0.5)), 1)
            t = np.linspace(0, 1, n + 1)
            i = np.clip(((ax + (bx - ax) * t - self.x0) / self.cell).astype(int), 0, self.nx - 1)
            j = np.clip(((ay + (by - ay) * t - self.y0) / self.cell).astype(int), 0, self.ny - 1)
            mask[j, i] = True
        return mask


def _faces_where(pm, cond):
    n = pm.face_normals
    sel = cond(n)
    return pm.triangles[sel], pm.area_faces[sel]


def _one_side_area(pm) -> float:
    """Elevation area of a panel/wall component: one side only (closed thin solids counted once)."""
    n = pm.face_normals
    a = pm.area_faces
    vert = np.abs(n[:, 2]) < 0.3
    if not vert.any():
        return 0.0
    d = n[vert][np.argmax(a[vert])]
    dims = pm.bounds[1] - pm.bounds[0]
    if min(dims[0], dims[1]) < 0.6:      # thin panel: faces on the principal side only
        return float(a[vert][(n[vert] @ d) > 0.5].sum())
    return float(a[vert].sum())          # volumetric massing: whole vertical envelope


def elements_from_mesh(path: Path, levels_hint: list[dict] | None = None, ref_gfa: dict | None = None
                       ) -> tuple[list, list, list, dict]:
    """(levels, raw elements, notes, quantities) from a GLB/glTF/OBJ massing model. Quantities (m2) are measured
    on the meshes: floor areas per level (horizontal structure faces, else enclosed footprint), facade
    (perimeter x storey height), windows (glass panels), flat + pitched roof, pool water, own site works.
    Notes starting 'REQUIRED INPUT' must become questions. Nothing is priced here."""
    import trimesh
    from scipy import ndimage
    comps, notes = load_mesh_components(path)
    env_g = ("structure", "facade", "window")
    bld = [c for c in comps if c["group"] in env_g + ("roof",)]
    if not bld:
        notes.append(f"REQUIRED INPUT: {Path(path).name}: no structure/facade/roof components recognised from the "
                     "node/material names - name the parts (concrete/facade/glass/roof) or supply an IFC.")
        return [], [], notes, {}
    bx0, by0 = min(c["min"][0] for c in bld), min(c["min"][1] for c in bld)
    bx1, by1 = max(c["max"][0] for c in bld), max(c["max"][1] for c in bld)
    bz0, bz1 = min(c["min"][2] for c in bld), max(c["max"][2] for c in bld)
    if (bx1 - bx0) * (by1 - by0) > MAX_FOOTPRINT_M2 or max(bx1 - bx0, by1 - by0) > MAX_PLAN_DIM_M or \
            bz1 - bz0 > 1000.0:
        notes.append(f"REQUIRED INPUT: {Path(path).name}: building extent {bx1 - bx0:,.0f} x {by1 - by0:,.0f} x "
                     f"{bz1 - bz0:,.0f} m fails the sanity limits - wrong units/scale; not priced.")
        return [], [], notes, {}
    # ---- levels
    if levels_hint:
        levels = [dict(lv) for lv in levels_hint]
    else:
        ups = [float(z) for c in comps if c["group"] == "structure"
               for z in c["mesh"].triangles_center[c["mesh"].face_normals[:, 2] > 0.9][:, 2]]
        zg = min(ups) if ups else bz0      # top of the lowest slab, else the model bottom
        top = max(c["max"][2] for c in comps if c["group"] in env_g)
        levels, k = [], 0
        while zg + k * GLB_STOREY_H < top - 1.0 or k == 0:
            levels.append({"id": f"L{k}", "elevation_m": round(zg + k * GLB_STOREY_H, 3)})
            k += 1
        notes.append(f"No levels given (concept model / project.yaml) - z-bands of {GLB_STOREY_H} m ASSUMED from "
                     f"z = {zg:.2f} m: {', '.join(lv['id'] for lv in levels)} (confirm).")
    # storeys too tall = wrong scale
    zs = [lv["elevation_m"] for lv in levels]
    if any(b - a > MAX_STOREY_H_M for a, b in zip(zs, zs[1:])):
        notes.append("REQUIRED INPUT: a storey taller than 50 m in the level list - wrong units/scale; not priced.")
        return levels, [], notes, {}
    # ---- quantities (raster union areas)
    G = _Grid(bx0 - 2, by0 - 2, bx1 + 2, by1 + 2)
    env = [c for c in comps if c["group"] in env_g]
    struct = [c for c in comps if c["group"] == "structure"]
    roofs = [c for c in comps if c["group"] == "roof"]
    slope = np.zeros((G.ny, G.nx))     # true/plan factor per cell (overlapping roof skins counted once)
    for c in roofs:
        pm = c["mesh"]
        sel = (pm.face_normals[:, 2] > 0.2) & (pm.face_normals[:, 2] < 0.95)
        if sel.any():
            G.tris(pm.triangles[sel][:, :, :2], slope, weights=1.0 / pm.face_normals[sel][:, 2])
    pitched_plan = slope > 0
    pitched_m2 = float(slope.sum()) * G.cell * G.cell
    eaves = min((c["min"][2] for c in roofs if (c["mesh"].face_normals[:, 2] < 0.95).any()
                 and (c["mesh"].face_normals[:, 2] > 0.2).any()), default=None)
    n = len(levels)
    floor_rows, F, S = [], [], []
    env_top = max(c["max"][2] for c in env)
    for i, lv in enumerate(levels):
        z = lv["elevation_m"]
        zn = levels[i + 1]["elevation_m"] if i + 1 < n else None
        probe = z + (min(1.0, 0.5 * (zn - z)) if zn else 1.0)
        m = G.empty()
        for c in env:
            if c["min"][2] < probe < c["max"][2]:
                seg = trimesh.intersections.mesh_plane(c["mesh"], [0, 0, 1], [0, 0, probe])
                if len(seg):
                    G.segs(seg[:, :, :2], m)
        if m.any():
            # close 1-cell gaps, fill the enclosed area, undo the dilation (gross area to the outer face)
            m = ndimage.binary_erosion(ndimage.binary_fill_holes(ndimage.binary_dilation(m, iterations=1)),
                                       iterations=1, border_value=0) | m
        lo = -1e9 if i == 0 else z - 0.5
        hi = (zn - 0.5) if zn else z + 2.5
        s = G.empty()
        for c in struct:
            pm = c["mesh"]
            up = pm.face_normals[:, 2] > 0.9
            if not up.any():
                continue
            cz = pm.triangles_center[:, 2]
            sel = up & (cz >= lo) & (cz < hi)
            if sel.any():
                G.tris(pm.triangles[sel][:, :, :2], s)
        F.append(m)
        S.append(s)
    floors, gfa = [], 0.0
    for i, lv in enumerate(levels):
        fa, sa = G.area(F[i]), G.area(S[i])
        if fa <= 0 and sa <= 0:
            floors.append((lv["id"], 0.0, 0.0, "none"))
            continue
        if fa <= 0:
            floors.append((lv["id"], 0.0, sa, "open slab/terrace, no enclosure above - not GFA"))
            continue
        if sa >= 0.5 * fa:
            floors.append((lv["id"], fa, sa, "slab from horizontal structure faces"))
        else:
            floors.append((lv["id"], fa, fa, "no slab modelled - enclosed footprint ASSUMED"))
        gfa += floors[-1][1]
    ground_m2 = floors[0][2] if floors and floors[0][3] != "none" else 0.0
    upper_m2 = sum(f[2] for f in floors[1:])
    roof_mask = G.empty()
    for i in range(n):
        above = F[i + 1] if i + 1 < n else G.empty()
        roof_mask |= F[i] & ~above
    flat_roof = G.area(roof_mask & ~ndimage.binary_dilation(pitched_plan, iterations=2))
    facade_gross = 0.0
    for i, lv in enumerate(levels):
        if not F[i].any():
            continue
        z = lv["elevation_m"]
        h = (levels[i + 1]["elevation_m"] - z) if i + 1 < n else max(0.0, min(env_top - z, 4.0))
        msk = F[i] & ~pitched_plan if (eaves is not None and z >= eaves - 0.5) else F[i]
        facade_gross += G.perimeter(msk) * h
    win = sum(_one_side_area(c["mesh"]) for c in comps if c["group"] == "window")
    pool_mask = G.empty()
    for c in comps:
        if c["group"] == "pool":
            tri, _ = _faces_where(c["mesh"], lambda n_: n_[:, 2] > 0.9)
            if len(tri):
                G.tris(tri[:, :, :2], pool_mask)
    site_paving = site_grass = 0.0
    for c in comps:
        if c["group"] != "site":
            continue
        tri, a = _faces_where(c["mesh"], lambda n_: n_[:, 2] > 0.9)
        if _site_material(c["node"], c["material"]) == "grass":
            site_grass += float(a.sum())
        else:
            site_paving += float(a.sum())
    q = {"ground_slab": ground_m2, "slabs": upper_m2 + flat_roof, "gfa_m2": gfa,
         "facade": max(facade_gross - win, 0.0), "facade_finish": max(facade_gross - win, 0.0), "windows": win,
         "roof": flat_roof, "roof_pitched": pitched_m2, "pool_m2": G.area(pool_mask),
         "external_works:paving": site_paving, "landscaping": site_grass}
    q = {k: round(v, 2) for k, v in q.items() if v > 0.01}
    notes.append("Model quantities (measured on the meshes, plan raster %.2f m): floor area per level - " % G.cell +
                 "; ".join(f"{f[0]} GFA {f[1]:,.0f} / slab {f[2]:,.0f} m2 ({f[3]})" for f in floors) +
                 f". GFA {gfa:,.0f} m2; suspended + roof slabs {upper_m2 + flat_roof:,.0f} m2; facade gross "
                 f"{facade_gross:,.0f} m2 (enclosure perimeter x storey height) less windows {win:,.0f} m2; flat roof "
                 f"{flat_roof:,.0f} m2; pitched roof {pitched_m2:,.0f} m2 (true area); pool water "
                 f"{q.get('pool_m2', 0):,.0f} m2.")
    # ---- model vs levels checks
    tops = sorted({round(float(z), 1) for c in struct for z in
                   c["mesh"].triangles_center[c["mesh"].face_normals[:, 2] > 0.9][:, 2]})
    matched = [lv["id"] for lv in levels if any(abs(t - lv["elevation_m"]) <= 0.3 for t in tops)]
    unmatched = [lv["id"] for lv in levels if lv["id"] not in matched]
    if levels_hint:
        notes.append(f"Levels vs model: horizontal structure found at {', '.join(matched) or 'no level'}"
                     + (f"; none modelled at {', '.join(unmatched)}" if unmatched else "") + ".")
        top_storey = max((lv for lv in levels if not NOT_STOREY_RE.search(lv.get("name", ""))),
                         key=lambda x: x["elevation_m"])
        main_top = max((c["max"][2] for c in env if c["group"] in ("facade", "structure")
                        and c["max"][2] - c["min"][2] > 2.0 and (c["max"][0] - c["min"][0]) *
                        (c["max"][1] - c["min"][1]) > 50.0), default=env_top)
        if main_top < top_storey["elevation_m"] - 1.0:
            notes.append(f"WARNING: model main envelope tops out at +{main_top:.2f} m but the levels list has "
                         f"{top_storey['id']} at +{top_storey['elevation_m']:.2f} m - the 3D model may be an earlier "
                         "design (fewer storeys). Quantities are from the model; confirm which design is current.")
    for k, v in (ref_gfa or {}).items():
        m = LEVEL_ID_RE.search(str(k))
        f = next((x for x in floors if m and x[0] == m.group(1)), None)
        if f and _num(v):
            notes.append(f"Cross-check {f[0]}: model {f[1]:,.0f} m2 vs concept model measured {float(_num(v)):,.0f} m2 "
                         f"({(f[1] / float(_num(v)) - 1) * 100:+.0f}%).")
    # ---- elements
    raw = _mesh_elements(comps, levels, Path(path), notes)
    return levels, raw, notes, q


def _mesh_elements(comps: list, levels: list, path: Path, notes: list) -> list[dict]:
    ground = levels[0]["id"] if levels else None
    trees = [c for c in comps if c["group"] == "tree"]
    rest = [c for c in comps if c["group"] != "tree"]
    # trees: merge trunk + canopy pieces whose plan boxes overlap
    groups: list = []
    for c in sorted(trees, key=lambda c: c["min"][0]):
        for g in groups:
            if c["min"][0] <= g["max"][0] and c["max"][0] >= g["min"][0] and c["min"][1] <= g["max"][1] and \
                    c["max"][1] >= g["min"][1]:
                g["min"] = [min(a, b) for a, b in zip(g["min"], c["min"])]
                g["max"] = [max(a, b) for a, b in zip(g["max"], c["max"])]
                break
        else:
            groups.append({**c, "min": list(c["min"]), "max": list(c["max"]), "mesh": None})
    items = rest + groups
    thr = 0.3
    while True:
        out_items, buckets = [], {}
        for c in items:
            d = [b - a for a, b in zip(c["min"], c["max"])]
            if c["group"] != "tree" and max(d) < thr:
                cell = max(2.0, thr * 4)
                key = (c["node"], _level_for_z(levels, c["min"][2]), int(c["min"][0] // cell),
                       int(c["min"][1] // cell), int(c["min"][2] // cell))
                b = buckets.get(key)
                if b is None:
                    buckets[key] = {**c, "min": list(c["min"]), "max": list(c["max"]), "mesh": None, "merged": 1}
                else:
                    b["min"] = [min(x, y) for x, y in zip(b["min"], c["min"])]
                    b["max"] = [max(x, y) for x, y in zip(b["max"], c["max"])]
                    b["merged"] += 1
            else:
                out_items.append(c)
        out_items += list(buckets.values())
        if len(out_items) <= MESH_MAX_ELEMENTS or thr > 8:
            break
        thr *= 2
    if len(out_items) > MESH_MAX_ELEMENTS:
        out_items = sorted(out_items, key=lambda c: -np.prod([b - a + 0.01 for a, b in zip(c["min"], c["max"])]))[
            :MESH_MAX_ELEMENTS]
        notes.append(f"Element cap {MESH_MAX_ELEMENTS}: smallest components dropped from the 3D view.")
    merged = sum(1 for c in out_items if c.get("merged", 0) > 1)
    if merged:
        notes.append(f"Tiny components (< {thr:.1f} m) merged per node/level into {merged} cluster boxes.")
    # context: keep at most MESH_MAX_SITE (largest plan area first)
    ctx = [c for c in out_items if c["group"] == "context"]
    if len(ctx) > MESH_MAX_SITE:
        keep = set(id(c) for c in sorted(ctx, key=lambda c: -(c["max"][0] - c["min"][0]) *
                                         (c["max"][1] - c["min"][1]))[:MESH_MAX_SITE])
        out_items = [c for c in out_items if c["group"] != "context" or id(c) in keep]
        notes.append(f"Model context reduced to the {MESH_MAX_SITE} largest components.")
    raw, seen, budget, unclassified = [], set(), MESH_MESH_BUDGET, {}
    out_items.sort(key=lambda c: (c["group"] == "context", c["node"], c["min"][2]))
    for c in out_items:
        mn, mx = c["min"], c["max"]
        dx, dy, dz = (mx[0] - mn[0]), (mx[1] - mn[1]), (mx[2] - mn[2])
        grp = c["group"]
        lvl = _level_for_z(levels, mn[2]) if grp not in ("context",) else None
        cat, trade, material, ctxf = None, None, "concrete", False
        if grp == "structure":
            if dz <= 0.6 and dx * dy >= 4.0:
                kind = "slab"
            elif max(dx, dy) <= 1.2 and dz >= 1.5:
                kind, cat = "column", "frame"
            elif dz <= 1.2 and min(dx, dy) <= 1.2 and max(dx, dy) >= 2.0:
                kind, cat = "beam", "frame"
            else:
                kind, cat = "wall", "frame"
            trade = "structure"
        elif grp == "facade":
            kind, cat, trade, material = "facade", "facade", "facade", "render"
        elif grp == "window":
            kind, cat, trade, material = "window", "windows", "facade", "glass"
        elif grp == "roof":
            kind, cat, trade = "roof", "roof", "roof"
        elif grp == "pool":
            kind, cat, trade, material = "pool", "other:pool", "pool", "glass"
        elif grp in ("site", "tree"):
            material = "tree" if grp == "tree" else _site_material(c["node"], c["material"])
            kind, trade = "site", "external"
            cat = "landscaping" if material in ("grass", "tree") else "external_works"
        elif grp == "context":
            kind, trade, material, ctxf = "site", "site", _site_material(c["node"], c["material"]), True
        else:
            kind, trade = "other", "other"
            cat = "other:unclassified" if grp == "unclassified" else "other:ffe"
            if grp == "unclassified":
                unclassified[c["node"]] = unclassified.get(c["node"], 0) + 1
        base = re.sub(r"[^A-Za-z0-9]+", "-", c["node"]).strip("-")[:40] or "mesh"
        eid = f"G-{base}-{c['k']}"
        while eid in seen:
            eid += "x"
        seen.add(eid)
        e = {"id": eid, "kind": kind, "level": lvl, "min": [round(v, 3) for v in mn],
             "max": [round(v, 3) for v in mx], "material": material, "category": cat, "trade": trade,
             "system": None, "colour": None if material == "tree" else c.get("colour"), "source_file": path,
             "context": ctxf, "mesh": None, "node": c["node"]}
        pm = c.get("mesh")
        if pm is not None and len(pm.faces) <= MESH_MESH_FACES and budget >= len(pm.faces) and \
                np.abs(pm.face_normals).max(axis=1).min() < 0.99:
            e["mesh"] = {"vertices": np.round(pm.vertices, 3).tolist(), "faces": pm.faces.tolist()}
            budget -= len(pm.faces)
        raw.append(e)
    if unclassified:
        notes.append("Mesh nodes not recognised by name (kind 'other', not priced, FLAGGED): " +
                     ", ".join(f"{k} x{v}" for k, v in sorted(unclassified.items())[:12]))
    ffe = sorted({c["node"] for c in out_items if c["group"] == "other"})
    if ffe:
        notes.append("Furniture/lighting/FF&E nodes shown as kind 'other' (not priced): " + ", ".join(ffe[:12]) +
                     (f" (+{len(ffe) - 12} more)" if len(ffe) > 12 else ""))
    nctx = sum(1 for e in raw if e["context"])
    if nctx:
        notes.append(f"{nctx} context components (ctx_/context_ nodes: neighbours, streets) shown as site context, "
                     "not priced.")
    return raw


def mep_from_building_model(path: Path) -> tuple[list, dict, list]:
    from engine import route_mep
    bm = json.loads(Path(path).read_text())
    out = []
    for s in bm.get("segments", []):
        b = route_mep.seg_box(s)
        out.append({"id": f"M-{s['id']}", "kind": "mep", "level": s.get("level"), "min": b["min_m"],
                    "max": b["max_m"], "material": "mep", "category": MEP_SYSTEM_CAT.get(s["system"], "mep_electrical"),
                    "trade": f"mep:{s['system']}", "system": s["system"],
                    "colour": route_mep.SYSTEMS.get(s["system"], (None, None, None, "#9E9E9E"))[3]})
    return out, bm, [f"MEP from {Path(path).name} (route-mep): {len(out)} segments; devices/fixtures not drawn."]


# ------------------------------------------------------------------ cost plan reader
COST_COLS = [("source", r"rate source|source|bron"), ("ref", r"^(ref|item|no\.?|nr|post|id|item no)$"),
             ("code", r"^(code|rate code|unit rate code|prijscode)$"), ("element", r"^(cost )?element|^stabu|hoofdstuk"),
             ("desc", r"descr|omschrijving|work item"), ("unit", r"^(unit|eenheid)$"),
             ("qty", r"qty|quantit|hoeveelheid"),
             ("amount", r"amount|^total|^totaal|budget|bedrag|value|^(low|base|basis|mid|high|laag|hoog)?\s*(usd|xcg)$"),
             ("rate", r"rate|tarief|unit price|^prijs"), ("trade", r"trade|discipline"),
             ("levels", r"level"), ("sheets", r"sheet|drawing")]


BASE_WORDS = r"\b(basis|base|mid|most likely|verwacht)\b"


def _header_map(row) -> dict:
    """Column index per key. Where a key matches several columns (e.g. Dutch low/base/high
    'Totaal laag | Totaal basis | Totaal hoog'), the base/mid column wins."""
    hm, base = {}, {}
    for i, c in enumerate(row):
        if c is None:
            continue
        t = str(c).strip().lower()
        for key, pat in COST_COLS:
            if re.search(pat, t):
                if key not in hm:
                    hm[key] = i
                if key not in base and re.search(BASE_WORDS, t):
                    base[key] = i
                break
    hm.update(base)
    return hm


def _sheet_currency(rows) -> str:
    """'XCG' when the sheet header says amounts are in XCG/ANG (bedragen in XCG), else 'USD'."""
    head = " ".join(str(c) for r in rows[:8] for c in r if c is not None).lower()
    return "XCG" if re.search(r"(bedragen|amounts?|prices?|prijzen)[^.]{0,20}\b(xcg|ang|naf)\b|\bin (xcg|ang|naf)\b", head) else "USD"


NON_COST_SHEET_RE = re.compile(r"^(inputs?|parameters?|params|scenarios?|assumptions?|aannames?|rates?|unit ?rates?|"
                               r"prijzen\w*|price ?book|lists?|lookups?|legend|notes?|readme|change ?log)$", re.I)


def _uncached_formulas(path: Path, sheet: str, col: int, first_row: int) -> int:
    """Number of formula cells in a column whose value was never calculated/saved (file written by a script)."""
    try:
        from openpyxl import load_workbook
        wb = load_workbook(path, read_only=True, data_only=False)
        ws = wb[sheet]
        n = sum(1 for r in ws.iter_rows(min_row=first_row, values_only=True)
                if col < len(r) and isinstance(r[col], str) and r[col].startswith("="))
        wb.close()
        return n
    except Exception:
        return 0


def read_cost_plan(path: Path) -> tuple[list, list]:
    """Cost lines from a cost plan Excel/CSV (flexible headers). Returns (lines, notes). Parameter / rate / input
    sheets are skipped; a cost sheet whose amounts are formulas without saved values is reported, not guessed."""
    sheets = _table_rows(path)
    best, notes, problems = [], [], []
    for sname, rows in sheets.items():
        if NON_COST_SHEET_RE.match(str(sname).strip()):
            continue
        hdr_i, hm = None, None
        for i, r in enumerate(rows[:30]):
            h = _header_map(r)
            if "amount" in h and ("element" in h or "desc" in h):
                hdr_i, hm = i, h
                break
        if hdr_i is None:
            continue
        amt_hdr = str(rows[hdr_i][hm["amount"]]).strip().lower()
        if amt_hdr == "value" and "qty" not in hm and "rate" not in hm:
            continue          # key / value parameter table, not a cost plan
        cur = _sheet_currency(rows)
        if re.search(r"\busd\b", amt_hdr):
            cur = "USD"
        elif re.search(r"\b(xcg|ang|naf)\b", amt_hdr):
            cur = "XCG"
        to_usd = (1.0 / fx_rate()) if cur == "XCG" else 1.0
        lines, blank = [], 0
        for i, r in enumerate(rows[hdr_i + 1:], start=hdr_i + 2):
            def g(k):
                return r[hm[k]] if k in hm and hm[k] < len(r) else None
            amt = _num(g("amount"))
            amt = None if amt is None else amt * to_usd
            name = g("element") or g("desc") or g("ref")
            if amt is None and name is not None and (g("qty") is not None or g("code") is not None or
                                                     g("unit") is not None):
                blank += 1
            if amt is None or name is None:
                continue
            label = str(name).strip()
            if re.match(r"^\s*(sub-?total|total|totaal|grand total|direct)\b", label, re.I):
                continue
            ref = g("ref")
            ref = str(ref).strip() if ref is not None and not re.match(r"^(direct|contingency|overhead|profit)$",
                                                                       str(ref), re.I) else f"C{i:03d}"
            lv = [s.strip() for s in re.split(r"[,;]", str(g("levels") or "")) if s.strip()]
            sh = [s.strip() for s in re.split(r"[,;]", str(g("sheets") or "")) if s.strip()]
            lines.append({"id": ref, "element": label, "description": str(g("desc") or label),
                          "code": g("code"), "unit": g("unit"), "qty": _num(g("qty")), "rate_usd": None if _num(g("rate")) is None else round(_num(g("rate")) * to_usd, 4),
                          "budget_usd": round(amt, 2), "rate_source": g("source"), "trade_in": g("trade"),
                          "levels_in": lv, "sheets_in": sh, "row": i, "sheet_name": sname})
        if blank >= 3 and blank > len(lines) and Path(path).suffix.lower() in (".xlsx", ".xlsm"):
            nf = _uncached_formulas(Path(path), sname, hm["amount"], hdr_i + 2)
            if nf:
                problems.append(f"Cost plan {Path(path).name} sheet '{sname}': {nf} amount cells are formulas without "
                                "saved values (workbook written by a script and never recalculated) - open and save it "
                                "in Excel (or supply values); not read, nothing guessed.")
                continue
        if len(lines) > len(best):
            best = lines
            notes = [f"Cost plan {Path(path).name} sheet '{sname}': {len(lines)} lines read (header row {hdr_i + 1})."]
            if cur == "XCG":
                notes.append(f"Amounts in XCG converted to USD at 1 USD = {fx_rate()} XCG (data/exchange_rates.csv).")
    if problems:
        notes = (notes + problems) if best else problems
    ids = set()
    for ln in best:
        if ln["id"] in ids:
            ln["id"] = f"{ln['id']}-{ln['row']}"
        ids.add(ln["id"])
    return best, notes


# ------------------------------------------------------------------ programme readers
def _parse_duration(v) -> float | None:
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().lower()
    m = re.match(r"^pt(\d+(?:\.\d+)?)h(\d+)m", s)
    if m:
        return (float(m.group(1)) + float(m.group(2)) / 60) / 8.0
    m = re.match(r"^(\d+(?:\.\d+)?)\s*(d|days?|wd|edays?|w|wks?|weeks?|mo|months?)?\??$", s)
    if not m:
        return None
    n, u = float(m.group(1)), (m.group(2) or "d")
    return n * 5 if u.startswith("w") else n * 21 if u.startswith("mo") else n


PRED_TOKEN = re.compile(r"^\s*([\w\-.]+?)\s*(FS|SS|FF|SF)?\s*(?:([+-])\s*(\d+(?:\.\d+)?)\s*(d|days?|w|wks?|weeks?)?)?\s*$",
                        re.I)


def _parse_preds(v) -> list[tuple]:
    if v is None or str(v).strip() in ("", "None", "nan"):
        return []
    out = []
    for tok in re.split(r"[,;]", str(v)):
        if not tok.strip():
            continue
        m = PRED_TOKEN.match(tok)
        if not m:
            out.append((tok.strip(), "FS", 0.0))
            continue
        lag = float(m.group(4) or 0) * (5 if (m.group(5) or "d").lower().startswith("w") else 1)
        out.append((m.group(1), (m.group(2) or "FS").upper(), -lag if m.group(3) == "-" else lag))
    return out


PROG_COLS = [("id", r"^(id|activity id|task id|uid|ref|code|act\.? ?id)$"),
             ("name", r"name|activity|task|description|omschrijving"), ("wbs", r"wbs|outline"),
             ("duration", r"dur"), ("preds", r"pred"), ("start", r"start|begin"), ("finish", r"finish|end|eind"),
             ("trade", r"trade|discipline"),
             ("cost_element", r"cost.?element|cost.?line|cost.?ref|kostenpost|budget.?(ref|post)")]


def read_programme(path: Path) -> tuple[list, dt.date | None, list]:
    """(activities, project_start, notes). Activity: id, name, wbs, duration_d, preds [(id, type, lag)],
    start, finish (dates as given), trade_in."""
    path = Path(path)
    if path.suffix.lower() == ".xml":
        return read_mspdi(path)
    sheets = _table_rows(path)
    best, start, notes = [], None, []
    for sname, rows in sheets.items():
        hdr_i, hm = None, {}
        for i, r in enumerate(rows[:30]):
            h = {}
            for j, c in enumerate(r):
                if c is None:
                    continue
                t = str(c).strip().lower()
                for key, pat in PROG_COLS:
                    if key not in h and re.search(pat, t):
                        h[key] = j
                        break
            if "name" in h and ("duration" in h or "start" in h):
                hdr_i, hm = i, h
                break
        if hdr_i is None:
            continue
        acts, pstart = [], None
        for r in rows[:hdr_i]:
            txt = " ".join(str(c) for c in r if c is not None)
            if re.search(r"project start|start date|construction start", txt, re.I):
                for c in r:
                    d = c.date() if isinstance(c, dt.datetime) else c if isinstance(c, dt.date) else None
                    if d is None and isinstance(c, str):
                        mm = re.search(r"(\d{4}-\d{2}-\d{2})", c)
                        d = _d(mm.group(1)) if mm else None
                    if d:
                        pstart = d
        for k, r in enumerate(rows[hdr_i + 1:], start=1):
            def g(key):
                return r[hm[key]] if key in hm and hm[key] < len(r) else None
            name = g("name")
            if name is None or str(name).strip() == "":
                continue
            aid = str(g("id")).strip() if g("id") is not None else f"T{k:03d}"
            aid = aid[:-2] if re.fullmatch(r"\d+\.0", aid) else aid
            acts.append({"id": aid, "row": k, "name": str(name).strip(), "wbs": str(g("wbs") or ""),
                         "duration_d": _parse_duration(g("duration")), "preds": _parse_preds(g("preds")),
                         "start": _d(g("start")), "finish": _d(g("finish")), "trade_in": g("trade"),
                         "cost_element": g("cost_element")})
        if len(acts) > len(best):
            best, start = acts, pstart
            notes = [f"Programme {path.name} sheet '{sname}': {len(acts)} activities read."]
    ids = {a["id"] for a in best}
    by_row = {str(a["row"]): a["id"] for a in best}
    for a in best:  # MS-Project style row-number predecessors
        a["preds"] = [(p if p in ids else by_row.get(p, p), t, lag) for p, t, lag in a["preds"]]
    return best, start, notes


def read_mspdi(path: Path) -> tuple[list, dt.date | None, list]:
    import xml.etree.ElementTree as ET
    root = ET.parse(str(path)).getroot()
    ns = root.tag.split("}")[0] + "}" if root.tag.startswith("{") else ""

    def tx(el, tag):
        x = el.find(ns + tag)
        return x.text if x is not None else None
    mpd = float(tx(root, "MinutesPerDay") or 480)
    pstart = _d(tx(root, "StartDate"))
    acts, summ = [], set()
    tasks = root.find(ns + "Tasks")
    for t in (tasks if tasks is not None else []):
        uid = tx(t, "UID")
        if uid in (None, "0") or tx(t, "IsNull") == "1":
            continue
        if tx(t, "Summary") == "1":
            summ.add(uid)
            continue
        dur = tx(t, "Duration")
        d = None
        if dur:
            m = re.match(r"PT(\d+(?:\.\d+)?)H(\d+(?:\.\d+)?)M", dur)
            d = (float(m.group(1)) * 60 + float(m.group(2))) / mpd if m else None
        preds = []
        for pl in t.findall(ns + "PredecessorLink"):
            typ = {"0": "FF", "1": "FS", "2": "SF", "3": "SS"}.get(tx(pl, "Type") or "1", "FS")
            lag = float(tx(pl, "LinkLag") or 0) / 10.0 / mpd
            preds.append((tx(pl, "PredecessorUID"), typ, lag))
        acts.append({"id": uid, "row": len(acts) + 1, "name": tx(t, "Name") or f"Task {uid}",
                     "wbs": tx(t, "WBS") or tx(t, "OutlineNumber") or "", "duration_d": d, "preds": preds,
                     "start": _d(tx(t, "Start")), "finish": _d(tx(t, "Finish")), "trade_in": None})
    notes = [f"MSPDI programme {path.name}: {len(acts)} tasks (summary tasks skipped: {len(summ)})."]
    for a in acts:
        a["preds"] = [p for p in a["preds"] if p[0] not in summ]
    return acts, pstart, notes


# ------------------------------------------------------------------ CPM (engine/schedule.py)
def run_cpm(acts: list[dict], start: dt.date, snet: dict | None = None) -> dict:
    """CPM via engine.schedule.cpm in working days from `start`. acts: id, name, wbs, duration_d,
    preds [(id, type, lag)] or [id]. snet: {id: date} start-no-earlier-than (modelled as a dummy chain).
    Returns {id: row with ES, EF, start, finish, float_d, critical}, completion, critical_path."""
    start = wd_add(start, 0)
    items, ids = [], {a["id"] for a in acts}
    for a in acts:
        preds = []
        for p in a.get("preds", []):
            pid, _typ, lag = (p, "FS", 0.0) if isinstance(p, str) else p
            if pid not in ids:
                continue
            if lag and lag > 0:
                lid = f"_LAG_{pid}_{a['id']}"
                items.append({"id": lid, "name": "lag", "duration_d": int(math.ceil(lag)), "predecessors": [pid]})
                preds.append(lid)
            else:
                preds.append(pid)
        c = (snet or {}).get(a["id"])
        if c:
            n = wd_index(start, c)
            if n > 0:
                cid = f"_SNET_{a['id']}"
                items.append({"id": cid, "name": "constraint", "duration_d": n, "predecessors": []})
                preds.append(cid)
        items.append({"id": a["id"], "name": a.get("name", a["id"]), "wbs": a.get("wbs", ""),
                      "duration_d": int(math.ceil(a.get("duration_d") or 0)), "predecessors": preds})
    res = _schedule.cpm(items)
    rows = {}
    for r in res.outputs["activities"]:
        if r["id"].startswith("_"):
            continue
        s = wd_add(start, r["ES"])
        f = wd_add(start, r["EF"] - 1) if r["duration_d"] > 0 else s
        rows[r["id"]] = {**r, "start": s, "finish": f, "float_d": int(r["total_float"]), "critical": r["critical"]}
    completion = max(r["finish"] for r in rows.values())
    crit = [r["id"] for r in sorted(rows.values(), key=lambda r: (r["ES"], r["EF"])) if r["critical"]]
    return {"rows": rows, "completion": completion, "critical_path": crit, "start": start,
            "duration_wd": max(r["EF"] for r in rows.values()), "calc": res}


def schedule_programme(acts: list[dict], start: dt.date | None, notes: list) -> tuple[dict, list]:
    """Turn read activities into a CPM run; keeps planner dates later than CPM as SNET constraints."""
    assumptions = []
    given = [a["start"] for a in acts if a.get("start")]
    if start is None:
        start = min(given) if given else None
    if start is None:
        today = dt.date.today()
        start = wd_add(today + dt.timedelta(days=7 - today.weekday()), 0)
        assumptions.append(f"QUESTION: project start date not given - ASSUMED {start} (next Monday).")
    for a in acts:
        if a.get("duration_d") is None and a.get("start") and a.get("finish"):
            a["duration_d"] = wd_index(a["start"], a["finish"] + dt.timedelta(days=1))
        if a.get("duration_d") is None:
            a["duration_d"] = 0
            assumptions.append(f"QUESTION: {a['id']} {a['name']}: no duration - treated as milestone.")
        for p in a["preds"]:
            if p[1] != "FS":
                assumptions.append(f"{a['id']}: {p[1]} link from {p[0]} treated as FS (+lag) - verify.")
    has_logic = any(a["preds"] for a in acts)
    first = run_cpm(acts, start)
    snet = {}
    for a in acts:
        if a.get("start") and a["start"] > first["rows"][a["id"]]["start"]:
            snet[a["id"]] = a["start"]
    if not has_logic:
        assumptions.append("QUESTION: programme has no logic links - planner dates kept as constraints; an update "
                           "cannot re-sequence work. Please supply predecessors.")
    run = run_cpm(acts, start, snet) if snet else first
    for a in acts:
        a["snet"] = _iso(snet.get(a["id"]))
    return run, assumptions


# ------------------------------------------------------------------ programme template (draft + demo)
def programme_template(levels: list[str]) -> list[dict]:
    """Typical RC-frame residential block sequence. Durations are planning placeholders (working days)."""
    half = max(1, math.ceil(len(levels) / 2))
    lo, hi = levels[:half], levels[half:] or levels[:half]

    def rng(ls):
        return ls[0] if len(ls) == 1 else f"{ls[0]}–{ls[-1]}"
    A = []

    def add(i, wbs, name, dur, preds):
        A.append({"id": i, "wbs": wbs, "name": name, "duration_d": dur, "preds": [(p, "FS", 0.0) for p in preds],
                  "start": None, "finish": None, "trade_in": None})
    add("A010", "1.1", "Site establishment & hoarding", 15, [])
    add("A020", "1.2", "Tower crane erection", 5, ["A010"])
    add("A030", "2.1", "Excavation & earthworks", 15, ["A010"])
    add("A040", "2.2", "Pad foundations & ground beams", 20, ["A030"])
    add("A050", "2.3", "Ground floor slab", 10, ["A040"])
    F = []
    for k, lv in enumerate(levels):
        fid = f"A{100 + 10 * k}"
        add(fid, f"3.{k + 1}", f"Frame {lv} – columns, core walls & slab over", 18,
            [F[-1]] if F else ["A050", "A020"])
        F.append(fid)
    f2, f3 = F[min(1, len(F) - 1)], F[min(2, len(F) - 1)]
    add("A200", "1.3", "Material hoist installation", 3, [f3])
    add("A210", "1.4", "Scaffold erection", 10, [f2])
    add("A220", "4.1", f"Facade blockwork {rng(lo)}", 25, [f3, "A210"])
    add("A230", "4.2", f"Facade blockwork {rng(hi)}", 25, ["A220", F[-1]])
    add("A240", "5.1", "Roof steelwork erection (plant deck)", 15, [F[-1]])
    add("A250", "5.2", "Roof waterproofing & finishes", 20, ["A240"])
    add("A260", "5.3", "Roof plant (AC condensers) install", 5, ["A250"])
    add("A270", "4.3", f"Windows {rng(lo)}", 20, ["A220"])
    add("A280", "4.4", f"Windows {rng(hi)}", 20, ["A230", "A270"])
    add("A290", "4.5", "Facade render & paint", 25, ["A280"])
    add("A300", "1.5", "Scaffold strike", 10, ["A290", "A250"])
    add("A310", "1.6", "Tower crane dismantle", 5, ["A260"])
    add("A320", "6.1", f"Internal partitions {rng(lo)}", 20, [f3])
    add("A330", "6.2", f"Internal partitions {rng(hi)}", 20, ["A320", F[-1]])
    add("A340", "7.1", f"MEP 1st fix {rng(lo)}", 25, ["A320"])
    add("A350", "7.2", f"MEP 1st fix {rng(hi)}", 25, ["A330", "A340", "A250"])
    add("A360", "7.5", "Lift installation", 30, [F[-1]])
    add("A370", "8.1", f"Plaster & screed {rng(lo)}", 20, ["A340", "A270"])
    add("A380", "8.2", f"Plaster & screed {rng(hi)}", 20, ["A350", "A280", "A370"])
    add("A390", "8.3", f"Tiling & floor finishes {rng(lo)}", 20, ["A370"])
    add("A400", "8.4", f"Tiling & floor finishes {rng(hi)}", 20, ["A380", "A390"])
    add("A410", "8.5", f"Kitchens & joinery {rng(lo)}", 15, ["A390"])
    add("A420", "8.6", f"Kitchens & joinery {rng(hi)}", 15, ["A400", "A410"])
    add("A430", "7.3", f"MEP 2nd fix {rng(lo)}", 20, ["A410"])
    add("A440", "7.4", f"MEP 2nd fix {rng(hi)}", 20, ["A420", "A430"])
    add("A450", "8.7", "Internal doors & ironmongery", 15, ["A440"])
    add("A460", "8.8", "Painting & decoration", 20, ["A450"])
    add("A470", "1.7", "Hoist removal & make good", 5, ["A400"])
    add("A480", "9.1", "External works – drainage & paving", 30, ["A300", "A470"])
    add("A490", "9.2", "Landscaping & planting", 15, ["A480"])
    add("A500", "10.1", "Testing & commissioning", 15, ["A440", "A360", "A260"])
    add("A510", "10.2", "Snagging & handover", 10, ["A460", "A500", "A490"])
    add("A520", "1.8", "Hoarding & cabins removal", 5, ["A510"])
    return A


def draft_programme(cost_cats: set, level_ids: list[str]) -> list[dict]:
    """Draft programme from the template, keeping activities relevant to what is priced/drawn."""
    acts = programme_template(level_ids)
    needed = {"site_setup", "demob", "handover", "frame", "foundations", "excavation", "ground_slab"}
    for c in cost_cats:
        rule = COST_TO_ACT.get(c)
        if isinstance(rule, list):
            needed |= {g for g, _ in rule}
        elif isinstance(rule, str) and rule.startswith("HAMMOCK:") and ">" in rule:
            needed |= set(rule.split(":")[1].split(">"))
    keep = {a["id"] for a in acts if classify(a["name"], ACT_CATS) in needed}
    by = {a["id"]: a for a in acts}

    def resolve(pid, seen=()):
        if pid in keep:
            return [pid]
        return [q for p, _, _ in by[pid]["preds"] if p not in seen for q in resolve(p, seen + (pid,))]
    out = []
    for a in acts:
        if a["id"] in keep:
            ps = sorted({q for p, _, _ in a["preds"] for q in resolve(p)})
            out.append({**a, "preds": [(p, "FS", 0.0) for p in ps]})
    return out


# ------------------------------------------------------------------ quantities + draft cost plan
def _dims(e):
    mn, mx = e["min"], e["max"]
    return mx[0] - mn[0], mx[1] - mn[1], mx[2] - mn[2]


def element_category(e: dict, building_levels: list[str]) -> str:
    if e.get("category"):
        return e["category"]
    k = e["kind"]
    if k == "slab":
        return "ground_slab" if building_levels and e.get("level") == building_levels[0] else "slabs"
    if k in ("column", "beam") and e.get("material") == "steel":
        return "roof_steel" if e.get("level") == roof_level(building_levels) else "frame"
    if k == "mep":
        return MEP_SYSTEM_CAT.get(e.get("system") or "", "mep_electrical")
    if k == "site":
        return f"other:{re.sub(r'[^a-z0-9]+', '_', e['id'].lower()).strip('_')}"
    return KIND_CAT.get(k, f"other:{k}")


def measure(elements: list[dict], building_levels: list[str], extra: dict | None = None) -> dict:
    """Quantities per category from element boxes (and extra counts). Python does the math."""
    q: dict = {}

    def add(key, v):
        q[key] = q.get(key, 0.0) + v
    win_area = 0.0
    for e in elements:
        c = e.get("_cat") or element_category(e, building_levels)
        dx, dy, dz = _dims(e)
        if c in ("foundations", "frame", "cores"):
            add(c, dx * dy * dz)
        elif c in ("ground_slab", "slabs"):
            add(c, dx * dy)
        elif c == "stairs":
            add(c, 1)
        elif c in ("facade", "partitions"):
            add(c, max(dx, dy) * dz)
        elif c == "windows":
            a = max(dx, dy) * dz
            add(c, a)
            win_area += a
        elif c == "roof":
            if dz < 0.5:
                add("roof", dx * dy)
        elif c == "roof_steel":
            add("roof_steel", max(dx, dy, dz) * STEEL_KG_PER_M / 1000.0)
        elif c in ("external_works", "landscaping"):
            sub = e.get("material", "")
            key = {"paving": "external_works:paving", "asphalt": "external_works:asphalt",
                   "grass": "landscaping"}.get(sub, "external_works:boundary_wall")
            add(key, max(dx, dy) if key.endswith("boundary_wall") else dx * dy)
    if "facade" in q:
        q["facade"] = max(q["facade"] - win_area, 0.0)
        q["facade_finish"] = q["facade"]
    bld = [e for e in elements if e["kind"] in ("slab", "column", "core", "facade", "foundation")]
    if bld:
        x0 = min(e["min"][0] for e in bld) - 1.0
        y0 = min(e["min"][1] for e in bld) - 1.0
        x1 = max(e["max"][0] for e in bld) + 1.0
        y1 = max(e["max"][1] for e in bld) + 1.0
        zf = min(e["min"][2] for e in bld)
        if zf < 0:
            q["excavation"] = (x1 - x0) * (y1 - y0) * -zf
    q["gfa_m2"] = q.get("ground_slab", 0.0) + q.get("slabs", 0.0) - q.get("roof", 0.0) if q.get("roof") else \
        q.get("ground_slab", 0.0) + q.get("slabs", 0.0)
    for k, v in (extra or {}).items():
        q[k] = v
    return {k: round(v, 3) for k, v in q.items()}


# (cost category key, element name, unit, quantity key, unit_rates code or None, demo rate USD or None)
RATE_TABLE = [
    ("excavation", "Excavation & earthworks", "m3", "excavation", "SMP-30.01", None),
    ("foundations", "Foundations - pad footings & core raft", "m3", "foundations", "SMP-R20.04", None),
    ("ground_slab", "Ground floor slab", "m2", "ground_slab", "SMP-31.20", None),
    ("frame", "Frame - in-situ columns", "m3", "frame", "SMP-31.22", None),
    ("slabs", "Upper floor & roof slabs", "m2", "slabs", "SMP-31.21", None),
    ("cores", "Cores - stair & lift shaft walls", "m3", "cores", None, 780.0),
    ("stairs", "Stairs - precast flights & landings", "nr", "stairs", None, 7500.0),
    ("facade", "Facade - external blockwork 8in", "m2", "facade", "SMP-32.03", None),
    ("facade_finish", "Facade render & external paint", "m2", "facade_finish", "SMP-40.01", None),
    ("windows", "Windows - aluminium impact glazing", "m2", "windows", "SMP-34.01", None),
    ("roof_steel", "Roof steelwork - plant deck & sun canopy", "t", "roof_steel", None, 4800.0),
    ("roof", "Roof waterproofing & finishes (flat roof)", "m2", "roof", "SMP-33.03", None),
    ("roof", "Pitched roof - timber structure (per m2 roof surface)", "m2", "roof_pitched", "SMP-33.01", None),
    ("roof", "Pitched roof - ceramic tiles incl. underlay, ridge & verge", "m2", "roof_pitched", "SMP-33.02", None),
    ("pool", "Pool - shell, waterproofing, finishes & equipment (water area)", "m2", "pool_m2", None, None),
    ("partitions", "Internal partitions - blockwork", "m2", "partitions", "SMP-32.01", None),
    ("doors", "Internal doors, frames & ironmongery", "nr", "doors", "SMP-34.03", None),
    ("mep_electrical", "Electrical installation", "unit", "units", "SMP-50.01", None),
    ("mep_plumbing", "Plumbing & drainage (water + DWV)", "unit", "units", "SMP-50.02", None),
    ("sanitary", "Sanitary ware", "unit", "units", "SMP-50.03", None),
    ("mep_hvac", "HVAC - split units, ventilation & exhaust", "unit", "units", "SMP-50.04", None),
    ("mep_fire", "Fire protection - sprinklers, standpipe & fire alarm", "m2", "gfa_m2", None, 38.0),
    ("lifts", "Lift installation (1 no., 7 stops)", "nr", "lifts", None, 95000.0),
    ("screed", "Floor screed 50 mm", "m2", "nfa_m2", "SMP-40.04", None),
    ("finishes_floor", "Floor finishes - porcelain tiling", "m2", "nfa_m2", "SMP-40.02", None),
    ("plaster", "Internal plaster", "m2", "plaster_m2", "SMP-40.01", None),
    ("painting", "Painting & decoration (walls/ceilings)", "m2", "plaster_m2", "SMP-40.05", None),
    ("kitchens", "Kitchens", "unit", "units", "SMP-40.07", None),
    ("external_works", "External works - paving", "m2", "external_works:paving", "SMP-70.01", None),
    ("external_works", "External works - asphalt parking", "m2", "external_works:asphalt", "SMP-70.02", None),
    ("external_works", "External works - boundary wall", "m", "external_works:boundary_wall", "SMP-70.03", None),
    ("landscaping", "Landscaping & planting", "m2", "landscaping", "SMP-70.04", None),
    ("utilities", "Utility connections (power per unit)", "nr", "units", "SMP-50.05", None),
]


def draft_cost_lines(q: dict, demo: bool = False, extras: list | None = None) -> tuple[list, list]:
    """Cost lines from measured quantities x rates. Library rates (data/unit_rates.csv, else the SAMPLE file) always; demo rates
    only when demo=True. Returns (lines, required_inputs)."""
    rates = _cost.load_rates()
    lines, req = [], []
    for n, (cat, name, unit, qkey, code, demo_rate) in enumerate(RATE_TABLE):
        qty = q.get(qkey)
        if not qty:
            continue
        rate, src = None, None
        if code and rates.get(code, {}).get("rate_usd_per_unit") is not None:
            rate = rates[code]["rate_usd_per_unit"]
            src = f"{_cost.rates_label()} {code} ({rates[code].get('date', '')}) - {rates[code]['description'][:60]}"
        elif demo and demo_rate is not None:
            rate, src = demo_rate, "demo rate - replace with QS rate"
        if rate is None:
            req.append(f"rate for '{name}' ({qty:,.1f} {unit}) - not in {_cost.rates_label()}")
            continue
        lines.append({"element": name, "category": cat, "code": code if code and src.startswith("data/") else
                      "DEMO", "unit": unit, "qty": round(qty, 2), "rate_usd": round(rate, 2),
                      "budget_usd": round(qty * rate, 2), "rate_source": src})
    for x in extras or []:
        lines.append(x)
    return lines, req


# ------------------------------------------------------------------ alignment
def _pick_act(cands: list[dict], level: str | None, order: list[str]):
    if not cands:
        return None
    if level:
        cov = [a for a in cands if level in a["levels"]]
        if cov:
            return cov[0]
    nolv = [a for a in cands if not a["levels"]]
    if nolv:
        return nolv[0]
    if level in order:
        i = order.index(level)
        return min(cands, key=lambda a: min(abs(order.index(lv) - i) if lv in order else 99 for lv in a["levels"]))
    return cands[0]


def read_element_map(path: Path) -> list[tuple]:
    """Optional sheet 'ElementMap' (columns: Node pattern | Activity ID | Cost line Ref) in the programme workbook:
    explicit element -> activity / cost line mapping by 3D node name (fnmatch, case-insensitive, first match wins).
    Wins over the keyword mapping. Returns [(pattern, activity_id, cost_line_id)]."""
    path = Path(path)
    if path.suffix.lower() not in (".xlsx", ".xlsm"):
        return []
    out = []
    for sname, rows in _table_rows(path).items():
        if str(sname).strip().lower().replace(" ", "") != "elementmap":
            continue
        hi = next((i for i, r in enumerate(rows[:10]) if r and r[0] and re.search(r"node|pattern|element", str(r[0]), re.I)), None)
        if hi is None:
            continue
        for r in rows[hi + 1:]:
            if r and r[0] and len(r) > 2 and (r[1] or r[2]):
                out.append((str(r[0]).strip(), str(r[1]).strip() if r[1] else None, str(r[2]).strip() if r[2] else None))
    return out


def apply_element_map(elements: list[dict], emap: list[tuple], act_ids: set, line_ids: set) -> tuple[int, list]:
    """Set e['_mapped'] = (activity, cost_line) for elements whose 3D node name matches a pattern. Unknown ids are
    reported, not applied. Returns (n_mapped, problems)."""
    import fnmatch
    n, bad = 0, []
    for e in elements:
        node = str(e.get("node") or "").lower()
        if not node or e.get("context"):
            continue
        for pat, act, ln in emap:
            if fnmatch.fnmatchcase(node, pat.lower()):
                if (act and act not in act_ids) or (ln and ln not in line_ids):
                    bad.append(f"{pat}: unknown activity/cost line ({act}, {ln})")
                else:
                    e["_mapped"] = (act, ln)
                    n += 1
                break
    return n, sorted(set(bad))


def _explicit_cost_links(lines: list[dict], acts: list[dict]) -> dict:
    """Programme rows may name their cost element(s) ('3', '3;5', 'C030', 'Frame'). Returns {line_id: [acts]}."""
    def keys(ln):
        k = {str(ln["id"]).strip().lower(), str(ln.get("code") or "").strip().lower()}
        m = re.match(r"^\s*(\d+)[\s.)-]", str(ln.get("element") or ""))
        if m:
            k.add(m.group(1))
        if re.fullmatch(r"[A-Za-z]*0*(\d+)", str(ln["id"])):
            k.add(str(int(re.fullmatch(r"[A-Za-z]*0*(\d+)", str(ln["id"])).group(1))))
        return {x for x in k if x}
    out: dict = {}
    for a in acts:
        raw = a.get("cost_element")
        if raw in (None, ""):
            continue
        for tok in re.split(r"[;,/|]", str(raw)):
            tok = tok.strip().lower()
            tok = tok[:-2] if re.fullmatch(r"\d+\.0", tok) else tok
            if not tok:
                continue
            hit = [ln for ln in lines if tok in keys(ln)] or \
                  [ln for ln in lines if len(tok) > 3 and tok in str(ln.get("element", "")).lower()]
            for ln in hit:
                out.setdefault(ln["id"], [])
                if a not in out[ln["id"]]:
                    out[ln["id"]].append(a)
    return out


def align(lines: list[dict], acts: list[dict], elements: list[dict], building_levels: list[str],
          sheets: list[dict]) -> dict:
    """Map cost lines -> activities (shares), elements -> activity + cost line; exceptions; hammocks."""
    assumptions, exceptions = [], []
    order = building_levels
    ground = building_levels[0] if building_levels else None
    for a in acts:
        a.setdefault("category", classify(a["name"], ACT_CATS))
        a["levels"] = levels_in_text(a["name"], building_levels, ground)
    by_cat: dict = {}
    for a in sorted(acts, key=lambda a: (a["start"], a["finish"])):
        if not a.get("hammock"):
            by_cat.setdefault(a["category"], []).append(a)
    p_start, p_finish = min(a["start"] for a in acts), max(a["finish"] for a in acts)
    hammocks: dict = {}

    def hammock(key, first, last, name, trade):
        if key in hammocks:
            return hammocks[key]
        s = first["start"] if first else p_start
        f = last["finish"] if last else p_finish
        h = {"id": f"H-{key.upper()}", "wbs": "0", "name": name, "trade": trade, "start": s, "finish": f,
             "duration_d": wd_index(s, f + dt.timedelta(days=1)), "preds": [], "float_d": 0, "critical": False,
             "level": None, "levels": [], "category": f"hammock:{key}", "hammock": True,
             "span": [first["id"] if first else None, last["id"] if last else None], "snet": None}
        hammocks[key] = h
        return h
    for ln in lines:
        ln.setdefault("category", classify(f"{ln['element']} {ln.get('description', '')}", COST_CATS) or "other")
        ln["trade"] = str(ln.get("trade_in") or COST_TRADE.get(ln["category"], "general")).lower()
    lines_by_cat: dict = {}
    for ln in lines:
        lines_by_cat.setdefault(ln["category"], []).append(ln)
    endpoints = set()
    explicit = _explicit_cost_links(lines, [a for a in acts if not a.get("hammock")])
    if explicit:
        assumptions.append(f"Programme column cost_element used for {len(explicit)} cost line(s) "
                           "(explicit mapping wins over keyword categories).")
    for ln in lines:
        cat = ln["category"]
        if ln["id"] in explicit:
            cands = explicit[ln["id"]]
            dsum = sum(max(a["duration_d"] or 0, 0) for a in cands)
            ln["_links"] = [(a, (max(a["duration_d"] or 0, 0) / dsum) if dsum else 1 / len(cands)) for a in cands]
            ln["_how"], ln["time_related"] = "explicit", False
            continue
        rule = COST_TO_ACT.get(cat)
        links, how = [], "direct"
        if rule == "PRORATA":
            continue
        if isinstance(rule, str) and rule.startswith("HAMMOCK:"):
            spec = rule.split(":", 1)[1]
            if spec == "project":
                h = hammock("project", None, None, "Preliminaries - time-related (hammock, whole project)", "prelims")
            else:
                i_cat, r_cat = spec.split(">")
                first = (by_cat.get(i_cat) or [None])[0]
                last = (by_cat.get(r_cat) or [None])[-1]
                if cat == "temp_scaffold" and (first is None or last is None):
                    fac = by_cat.get("facade", []) + by_cat.get("facade_finish", [])
                    first = first or (min(fac, key=lambda a: a["start"]) if fac else None)
                    last = last or (max(fac, key=lambda a: a["finish"]) if fac else None)
                if first is None or last is None:
                    how = "fallback"
                    assumptions.append(f"{ln['id']} {ln['element']}: install/remove activity not found - spread "
                                       f"over {'the project' if not (first or last) else 'available span'}.")
                key = cat.replace("temp_", "")
                h = hammock(key, first, last, f"{ln['element']} - on site (hammock "
                            f"{first['id'] if first else 'start'}→{last['id'] if last else 'finish'})",
                            "temporary")
                endpoints |= {x for x in h["span"] if x}
            links = [(h, 1.0)]
            ln["time_related"] = True
        else:
            groups = []
            for gcat, w in (rule or []):
                cands = by_cat.get(gcat, [])
                if ln.get("levels_in"):
                    sel = [a for a in cands if not a["levels"] or set(a["levels"]) & set(ln["levels_in"])]
                    cands = sel or cands
                if cands:
                    groups.append((cands, w))
            if not groups:
                how = "fallback"
                for fcat in FALLBACK.get(cat, []):
                    if by_cat.get(fcat):
                        groups = [(by_cat[fcat], 1.0)]
                        break
                if groups:
                    prop = (f"No activity for '{ln['element']}' - linked to " +
                            ", ".join(f"{a['id']} {a['name']}" for a in groups[0][0][:3]) + " (proposed)")
                else:
                    h = hammock("project", None, None, "Preliminaries - time-related (hammock, whole project)",
                                "prelims")
                    groups = [([h], 1.0)]
                    prop = f"No activity for '{ln['element']}' - spread evenly over the whole project (proposed)"
                exceptions.append({"type": "priced_not_programmed", "ref": ln["id"], "value_usd": ln["budget_usd"],
                                   "proposed_mapping": prop, "status": "assumed"})
            wsum = sum(w for _, w in groups)
            for cands, w in groups:
                dsum = sum(max(a["duration_d"], 0) for a in cands) or len(cands)
                for a in cands:
                    links.append((a, w / wsum * ((max(a["duration_d"], 0) / dsum) if dsum != len(cands) or
                                                 any(a2["duration_d"] for a2 in cands) else 1 / len(cands))))
            ln["time_related"] = False
        ln["_how"] = how
        ln["_links"] = links
    # contingency / risk pro-rata to the value of all other work per activity
    cont = [ln for ln in lines if COST_TO_ACT.get(ln["category"]) == "PRORATA"]
    weight: dict = {}
    for ln in lines:
        for a, s in ln.get("_links", []):
            weight[a["id"]] = weight.get(a["id"], 0.0) + ln["budget_usd"] * s
    wtot = sum(weight.values())
    all_acts = {a["id"]: a for a in acts}
    all_acts.update({h["id"]: h for h in hammocks.values()})
    for ln in cont:
        ln["_links"] = [(all_acts[k], v / wtot) for k, v in weight.items()] if wtot else \
            [(hammock("project", None, None, "Preliminaries - time-related (hammock, whole project)", "prelims"), 1.0)]
        ln["_how"] = "prorata"
        ln["time_related"] = False
    # finalise shares: round to 9 decimals, last link takes the remainder -> exact sum 1
    for ln in lines:
        merged: dict = {}
        for a, s in ln["_links"]:
            merged[a["id"]] = merged.get(a["id"], 0.0) + s
        items = [(k, v) for k, v in merged.items() if v > 0]
        tot = sum(v for _, v in items) or 1.0
        out, acc = [], 0.0
        for i, (k, v) in enumerate(items):
            sh = round(v / tot, 9) if i < len(items) - 1 else round(1.0 - acc, 9)
            acc += sh
            out.append({"id": k, "share": sh})
        ln["activities"] = out
    # programmed but not priced
    priced = {lk["id"] for ln in lines if COST_TO_ACT.get(ln["category"]) != "PRORATA" for lk in ln["activities"]}
    for a in acts:
        if a.get("hammock") or a["id"] in priced or a["id"] in endpoints:
            continue
        guess = {"commissioning": "assumed included in the MEP trade budgets", "handover":
                 "assumed covered by time-related preliminaries", "roof_plant": "assumed in HVAC budget"}.get(
            a["category"], "confirm whether a cost applies; none assumed")
        exceptions.append({"type": "programmed_not_priced", "ref": a["id"], "value_usd": 0.0,
                           "proposed_mapping": f"{a['name']}: no cost line - {guess}", "status": "assumed"})
    # elements -> cost line + activity
    acts_of_line = {ln["id"]: [all_acts[lk["id"]] for lk in ln["activities"]] for ln in lines}
    drawn_missing: dict = {}
    primary = {c: max(v, key=lambda x: x["budget_usd"]) for c, v in lines_by_cat.items()}
    cont_line = next((ln for ln in cont if ln["category"] == "contingency"), cont[0] if cont else (
        max(lines, key=lambda x: x["budget_usd"]) if lines else None))
    for e in elements:
        if e.get("context") or e["kind"] == "temp":
            continue
        cat = e.get("_cat") or element_category(e, building_levels)
        e["_cat"] = cat
        if e.get("_mapped"):            # explicit ElementMap (programme workbook) wins over keyword mapping
            e["activity"], e["cost_line"] = e["_mapped"]
            continue
        ln = primary.get(cat)
        if ln is None:
            for fc in ELEMENT_COST_FALLBACK.get(cat, []):
                if fc in primary:
                    ln = primary[fc]
                    break
        lvl = e.get("level")
        if cat == "slabs" and lvl in order and order.index(lvl) > 0:
            lvl = order[order.index(lvl) - 1]   # suspended slab at Lk is cast with the frame of L(k-1)
        if ln is not None:
            cands = [a for a in acts_of_line[ln["id"]] if not a.get("hammock")]
            rule = COST_TO_ACT.get(cat)
            if isinstance(rule, list) and rule:
                first_g = [a for a in cands if a["category"] == rule[0][0]]
                cands = first_g or cands
            act = _pick_act(cands, lvl, order) or (acts_of_line[ln["id"]] or [None])[0]
            e["cost_line"], e["activity"] = ln["id"], act["id"] if act else None
            continue
        rule = COST_TO_ACT.get(cat)
        cands = [a for g, _ in rule for a in by_cat.get(g, [])] if isinstance(rule, list) else []
        act = _pick_act(cands, lvl, order)
        if act is None:
            d = drawn_missing.setdefault(cat, {"n": 0, "vol": 0.0, "levels": set(), "ids": []})
            dx, dy, dz = _dims(e)
            d["n"] += 1
            d["vol"] += dx * dy * dz
            d["levels"].add(lvl)
            d["ids"].append(e["id"])
            site_act = (by_cat.get("external_works") or by_cat.get("handover") or
                        [max(acts, key=lambda a: a["finish"])])[0]
            e["activity"] = site_act["id"]
            e["cost_line"] = cont_line["id"] if cont_line else None
        else:
            e["activity"] = act["id"]
            e["cost_line"] = cont_line["id"] if cont_line else None
            assumptions.append(f"Element {e['id']} ({cat}) is programmed but has no cost line - carried in "
                               f"{e['cost_line']} until priced.")
    for cat, d in drawn_missing.items():
        val = round(d["vol"] * INDICATIVE_USD_PER_M3, 2)
        exceptions.append({"type": "drawn_not_in_either", "ref": cat.replace("other:", ""), "value_usd": val,
                           "proposed_mapping": f"{d['n']} drawn element(s) ({', '.join(d['ids'][:3])}) not in cost plan "
                           f"or programme - carried in {cont_line['id'] if cont_line else '-'} (contingency) and "
                           f"built with {elements[0] and next(e['activity'] for e in elements if e['id'] == d['ids'][0])}; "
                           f"value indicative ({INDICATIVE_USD_PER_M3:.0f} USD/m3 x {d['vol']:.1f} m3), to be priced",
                           "status": "assumed"})
    # sheets / levels per cost line
    el_levels: dict = {}
    for e in elements:
        if e.get("cost_line"):
            el_levels.setdefault(e["cost_line"], set()).add(e.get("level"))
    site_cats = {"external_works", "landscaping", "utilities", "prelims_fixed", "excavation", "foundations",
                 "temp_crane", "temp_hoist", "temp_scaffold", "prelims_time"}
    elev_cats = {"facade", "facade_finish", "windows", "roof", "roof_steel", "temp_scaffold"}
    for ln in lines:
        lv = sorted({x for x in el_levels.get(ln["id"], set()) if x},
                    key=lambda x: order.index(x) if x in order else 99)
        if not lv:
            lv = sorted({x for lk in ln["activities"] for x in all_acts[lk["id"]].get("levels", [])},
                        key=lambda x: order.index(x) if x in order else 99)
        ln["levels"] = ln.get("levels_in") or lv
        sh = list(ln.get("sheets_in") or [])
        for s in sheets:
            hit = (s["levels"] and set(s["levels"]) & set(ln["levels"]) and ln["category"] not in site_cats) or \
                  (s.get("dkind") == "elevation" and ln["category"] in elev_cats) or \
                  (s["kind"] == "site_plan" and ln["category"] in site_cats)
            if hit and s["sheet"] not in sh:
                sh.append(s["sheet"])
        ln["sheets"] = sh
    hl = list(hammocks.values())
    return {"lines": lines, "hammocks": hl, "exceptions": exceptions, "assumptions": assumptions,
            "by_cat": by_cat, "lines_by_cat": lines_by_cat}


# ------------------------------------------------------------------ site context + temporary works
def _el(eid, kind, trade, level, mn, mx, material, colour=None, activity=None, cost_line=None, source="S-GEN",
        remove=None, context=False):
    e = {"id": eid, "kind": kind, "trade": trade, "level": level,
         "box": {"min": [round(v, 3) for v in mn], "max": [round(v, 3) for v in mx]}, "mesh": None,
         "material": material, "colour": colour or MAT_COLOUR.get(material), "activity": activity,
         "cost_line": cost_line, "source": source, "remove_activity": remove}
    if context:
        e["context"] = True
    return e


SITE_MARGIN_M = 60.0       # site context only within the building bbox + this margin
MAX_SITE_ELEMENTS = 400


def bound_site(els: list[dict], limit: tuple, cap: int = MAX_SITE_ELEMENTS) -> list[dict]:
    """Keep site-context elements within `limit` (x0, y0, x1, y1): flat ground items are clipped, others kept
    only when their centre is inside; at most `cap` (ground/roads/neighbours before trees and markings)."""
    x0, y0, x1, y1 = limit
    out = []
    for e in els:
        mn, mx = list(e["box"]["min"]), list(e["box"]["max"])
        if mx[0] < x0 or mn[0] > x1 or mx[1] < y0 or mn[1] > y1:
            continue
        if mx[2] - mn[2] < 0.5 and not e.get("mesh"):
            mn[0], mn[1] = max(mn[0], x0), max(mn[1], y0)
            mx[0], mx[1] = min(mx[0], x1), min(mx[1], y1)
        elif not (x0 <= (mn[0] + mx[0]) / 2 <= x1 and y0 <= (mn[1] + mx[1]) / 2 <= y1):
            continue
        out.append({**e, "box": {"min": [round(v, 3) for v in mn], "max": [round(v, 3) for v in mx]}})

    def prio(e):
        i = e["id"]
        return (2 if re.search(r"MARK|ZEBRA", i) else 1 if e.get("material") == "tree" else 0,
                -(e["box"]["max"][0] - e["box"]["min"][0]) * (e["box"]["max"][1] - e["box"]["min"][1]))
    if len(out) > cap:
        out = sorted(out, key=prio)[:cap]
    return out


def site_context(plot: tuple, front: str = "S") -> list[dict]:
    """Neighbour blocks, streets, kerbs, pavements, markings, trees around the plot (generated)."""
    x0, y0, x1, y1 = plot
    out = []
    ctx = dict(context=True)
    out.append(_el("X-GROUND", "site", "site", None, [x0 - 70, y0 - 70, -0.30], [x1 + 70, y1 + 70, -0.20],
                   "grass", "#8DAA6B", **ctx))
    # front street (south) and side street (west)
    pav, road = 3.0, 8.0
    streets = [("S", [x0 - 40, y0 - pav - 0.15 - road], [x1 + 40, y0 - pav - 0.15], "x"),
               ("W", [x0 - pav - 0.15 - road, y0 - pav - 0.15 - road], [x0 - pav - 0.15, y1 + 40], "y")]
    for tag, (rx0, ry0), (rx1, ry1), axis in streets:
        out.append(_el(f"X-ROAD-{tag}", "site", "site", None, [rx0, ry0, -0.20], [rx1, ry1, -0.12], "asphalt", **ctx))
        if axis == "x":
            cy = (ry0 + ry1) / 2
            x = rx0 + 2
            i = 0
            while x + 3 < rx1:
                out.append(_el(f"X-MARK-{tag}-{i}", "site", "site", None, [x, cy - 0.06, -0.12],
                               [x + 3, cy + 0.06, -0.11], "paving", "#FFFFFF", **ctx))
                x += 6
                i += 1
            for side, (py0, py1) in (("N", (ry1, ry1 + 0.15)), ("S", (ry0 - 0.15, ry0))):
                out.append(_el(f"X-KERB-{tag}{side}", "site", "site", None, [rx0, py0, -0.20], [rx1, py1, 0.0],
                               "concrete", "#9C9A94", **ctx))
            for side, (py0, py1) in (("N", (ry1 + 0.15, ry1 + 0.15 + pav)), ("S", (ry0 - 0.15 - pav, ry0 - 0.15))):
                out.append(_el(f"X-PAVE-{tag}{side}", "site", "site", None, [rx0, py0, -0.20], [rx1, py1, -0.02],
                               "paving", "#BDB6A8", **ctx))
            for k in range(6):   # zebra crossing near the corner
                zx = x0 + 2 + k * 1.0
                out.append(_el(f"X-ZEBRA-{tag}-{k}", "site", "site", None, [zx, ry0 + 0.3, -0.12],
                               [zx + 0.5, ry1 - 0.3, -0.11], "paving", "#FFFFFF", **ctx))
            t, xt = 0, rx0 + 6
            while xt < rx1 - 4:
                cyt = ry1 + 0.15 + pav / 2
                out.append(_el(f"X-TREE-{tag}{t}", "site", "site", None, [xt - 1.6, cyt - 1.6, -0.02],
                               [xt + 1.6, cyt + 1.6, 6.5], "tree", **ctx))
                xt += 9
                t += 1
        else:
            cx = (rx0 + rx1) / 2
            y = ry0 + 2
            i = 0
            while y + 3 < ry1:
                out.append(_el(f"X-MARK-{tag}-{i}", "site", "site", None, [cx - 0.06, y, -0.12],
                               [cx + 0.06, y + 3, -0.11], "paving", "#FFFFFF", **ctx))
                y += 6
                i += 1
            for side, (px0, px1) in (("E", (rx1, rx1 + 0.15)), ("W", (rx0 - 0.15, rx0))):
                out.append(_el(f"X-KERB-{tag}{side}", "site", "site", None, [px0, y0 - pav - 0.15, -0.20],
                               [px1, ry1, 0.0], "concrete", "#9C9A94", **ctx))
            for side, (px0, px1) in (("E", (rx1 + 0.15, rx1 + 0.15 + pav)), ("W", (rx0 - 0.15 - pav, rx0 - 0.15))):
                out.append(_el(f"X-PAVE-{tag}{side}", "site", "site", None, [px0, y0 - pav - 0.15, -0.20],
                               [px1, ry1, -0.02], "paving", "#BDB6A8", **ctx))
            t, yt = 0, y0 + 4
            while yt < ry1 - 4:
                cxt = rx1 + 0.15 + pav / 2
                out.append(_el(f"X-TREE-{tag}{t}", "site", "site", None, [cxt - 1.6, yt - 1.6, -0.02],
                               [cxt + 1.6, yt + 1.6, 6.5], "tree", **ctx))
                yt += 9
                t += 1
    greys = ["#D9D3C7", "#CFC8BA", "#E3DCCF", "#D4CDBF", "#DED6C6"]
    blocks = [("E1", [x1 + 3, y0 + 2, 0], [x1 + 17, y0 + 16, 9.6]), ("E2", [x1 + 3, y0 + 19, 0], [x1 + 15, y1 + 6, 15.0]),
              ("N1", [x0 + 2, y1 + 3, 0], [x0 + 14, y1 + 15, 12.0]), ("N2", [x0 + 17, y1 + 3, 0], [x1 - 2, y1 + 13, 6.4]),
              ("SX1", [x0 - 6, y0 - 34, 0], [x0 + 12, y0 - 20, 12.8]),
              ("SX2", [x0 + 16, y0 - 32, 0], [x1 + 6, y0 - 20, 18.0]),
              ("WX1", [x0 - 34, y0 + 2, 0], [x0 - 20, y0 + 20, 9.0]), ("WX2", [x0 - 32, y0 + 24, 0], [x0 - 20, y1 + 8, 6.0])]
    for i, (tag, mn, mx) in enumerate(blocks):
        out.append(_el(f"X-NBR-{tag}", "site", "site", None, mn, mx, "render", greys[i % len(greys)], **ctx))
    return out


def temporary_works(bbox: tuple, plot: tuple, levels: list[dict], building_levels: list[str], by_cat: dict,
                    lines_by_cat: dict, acts_all: list[dict], assumptions: list) -> list[dict]:
    """Hoarding, cabins, scaffold, edge protection, tower crane, hoist linked to install/remove activities."""
    x0, y0, x1, y1, ztop = bbox
    px0, py0, px1, py1 = plot
    first_act = min(acts_all, key=lambda a: a["start"])
    last_act = max(acts_all, key=lambda a: a["finish"])

    def act(*cats, last=False):
        for c in cats:
            if by_cat.get(c):
                return by_cat[c][-1 if last else 0]
        return None

    def line(*cats):
        for c in cats:
            if lines_by_cat.get(c):
                return max(lines_by_cat[c], key=lambda x: x["budget_usd"])["id"]
        return None
    out = []
    a_in, a_out = act("site_setup") or first_act, act("demob", last=True) or last_act
    c_pre = line("prelims_fixed", "prelims_time", "contingency")
    g = 6.0
    segs = [("S1", [px0, py0 - 0.06, 0], [px0 + 2, py0, 2.4]), ("S2", [px0 + 2 + g, py0 - 0.06, 0], [px1, py0, 2.4]),
            ("E", [px1, py0, 0], [px1 + 0.06, py1, 2.4]), ("N", [px0, py1, 0], [px1, py1 + 0.06, 2.4]),
            ("W", [px0 - 0.06, py0, 0], [px0, py1, 2.4])]
    for tag, mn, mx in segs:
        out.append(_el(f"T-HOARD-{tag}", "temp", "temporary", None, mn, mx, "timber", "#2E6B4A", a_in["id"],
                       c_pre, remove=a_out["id"]))
    cx, cy = px1 - 7.0, py0 + 1.0
    for k, (dz, dxo) in enumerate([(0, 0), (2.6, 0), (0, 6.3)]):
        out.append(_el(f"T-CABIN-{k + 1}", "temp", "temporary", None, [cx - dxo, cy, dz],
                       [cx - dxo + 6.0, cy + 2.5, dz + 2.6], "steel", "#E9E4D8", a_in["id"], c_pre, remove=a_out["id"]))
    s_in = act("scaffold_install") or act("facade") or first_act
    s_out = act("scaffold_remove", last=True) or act("facade_finish", "facade", last=True) or last_act
    c_sc = line("temp_scaffold", "prelims_fixed", "prelims_time")
    zs = ztop + 1.0
    for tag, mn, mx in (("S", [x0 - 1.5, y0 - 1.5, 0], [x1 + 1.5, y0 - 0.3, zs]),
                        ("N", [x0 - 1.5, y1 + 0.3, 0], [x1 + 1.5, y1 + 1.5, zs]),
                        ("W", [x0 - 1.5, y0 - 0.3, 0], [x0 - 0.3, y1 + 0.3, zs]),
                        ("E", [x1 + 0.3, y0 - 0.3, 0], [x1 + 1.5, y1 + 0.3, zs])):
        out.append(_el(f"T-SCAF-{tag}", "temp", "temporary", None, mn, mx, "steel", "#C9A227", s_in["id"], c_sc,
                       remove=s_out["id"]))
    c_ed = line("temp_edge", "temp_scaffold", "prelims_fixed")
    frames = by_cat.get("frame", [])
    lvmap = {lv["id"]: lv["elevation_m"] for lv in levels}
    for i, lid in enumerate(building_levels[1:], start=1):
        below = building_levels[i - 1]
        a_i = next((a for a in frames if below in a["levels"]), None) or (frames[min(i - 1, len(frames) - 1)]
                                                                          if frames else first_act)
        a_r = next((a for a in by_cat.get("facade", []) if lid in a["levels"]), None) or \
            (act("roof", last=True) if lid == roof_level(building_levels) else None) or s_out
        z = lvmap.get(lid, 0.0)
        for tag, mn, mx in (("S", [x0 - 0.1, y0 - 0.1, z], [x1 + 0.1, y0 - 0.05, z + 1.1]),
                            ("N", [x0 - 0.1, y1 + 0.05, z], [x1 + 0.1, y1 + 0.1, z + 1.1]),
                            ("W", [x0 - 0.1, y0 - 0.1, z], [x0 - 0.05, y1 + 0.1, z + 1.1]),
                            ("E", [x1 + 0.05, y0 - 0.1, z], [x1 + 0.1, y1 + 0.1, z + 1.1])):
            out.append(_el(f"T-EDGE-{lid}-{tag}", "temp", "temporary", lid, mn, mx, "steel", "#FF7A00", a_i["id"],
                           c_ed, remove=a_r["id"]))
    c_in = act("crane_install") or (frames[0] if frames else first_act)
    c_out = act("crane_remove", last=True) or act("roof_steel", "roof", last=True) or (frames[-1] if frames else last_act)
    c_cr = line("temp_crane", "prelims_time", "prelims_fixed")
    mx_, my_ = (x0 + x1) / 2, y1 + 5.0
    H = ztop + 15.0
    for tag, mn, mx, col in (("BASE", [mx_ - 3, my_ - 3, -1.5], [mx_ + 3, my_ + 3, 0.0], "#8E8A82"),
                             ("MAST", [mx_ - 1, my_ - 1, 0.0], [mx_ + 1, my_ + 1, H], "#F2C200"),
                             ("JIB", [mx_ - 14, my_ - 0.8, H], [mx_ + 45, my_ + 0.8, H + 2.0], "#F2C200"),
                             ("CAB", [mx_ - 1.2, my_ + 1.0, H - 3.0], [mx_ + 1.2, my_ + 3.0, H - 0.5], "#F5F5F0")):
        out.append(_el(f"T-CRANE-{tag}", "temp", "temporary", None, mn, mx, "concrete" if tag == "BASE" else "steel",
                       col, c_in["id"], c_cr, remove=c_out["id"]))
    h_in = act("hoist_install") or (frames[min(2, len(frames) - 1)] if frames else first_act)
    h_out = act("hoist_remove", last=True) or act("finishes_floor", "painting", last=True) or last_act
    c_ho = line("temp_hoist", "prelims_time", "prelims_fixed")
    hx = x0 + 4.0
    for tag, mn, mx in (("MAST", [hx, y1 + 1.6, 0], [hx + 1.6, y1 + 3.2, ztop + 3.0]),
                        ("CAR", [hx + 1.6, y1 + 1.6, 0], [hx + 3.2, y1 + 3.2, 2.3])):
        out.append(_el(f"T-HOIST-{tag}", "temp", "temporary", None, mn, mx, "steel", "#E0A800", h_in["id"], c_ho,
                       remove=h_out["id"]))
    names = {a["id"]: a["name"] for a in acts_all}
    assumptions.append(
        "Temporary works generated: hoarding & cabins " f"{a_in['id']}→{a_out['id']}; scaffold "
        f"{s_in['id']}→{s_out['id']}; tower crane {c_in['id']}→{c_out['id']} "
        f"({names.get(c_out['id'], '')}); hoist {h_in['id']}→{h_out['id']}; edge protection per level from "
        "the frame casting that slab to the facade of that level. Positions schematic (crane north side).")
    return out


# ------------------------------------------------------------------ cash flow
def _parse_dates(acts):
    return {a["id"]: (_d(a["start"]), _d(a["finish"])) for a in acts}


def spend_at(lines: list[dict], dates: dict, d: dt.date, overrides: dict | None = None) -> float:
    tot = 0.0
    for ln in lines:
        b = ln["budget_usd"]
        for lk in ln["activities"]:
            if overrides and lk["id"] in overrides:
                f = overrides[lk["id"]]
            else:
                s, fi = dates[lk["id"]]
                f = frac_complete(s, fi, d)
            tot += b * lk["share"] * f
    return tot


def cashflow(lines: list[dict], acts: list[dict]) -> tuple[list, dict]:
    """Monthly value-earned cash flow (contract spend rule). Returns (rows, per-line monthly cum)."""
    dates = _parse_dates(acts)
    d0 = min(s for s, _ in dates.values())
    d1 = max(f for _, f in dates.values())
    months = month_list(d0, d1)
    total = round(sum(ln["budget_usd"] for ln in lines), 2)
    rows, prev = [], 0.0
    per_line = {ln["id"]: [] for ln in lines}
    for i, (y, m) in enumerate(months):
        me = month_end(y, m)
        cum = round(spend_at(lines, dates, me), 2)
        if i == len(months) - 1:
            cum = total
        rows.append({"month": f"{y:04d}-{m:02d}", "spend_usd": round(cum - prev, 2), "cum_usd": cum})
        prev = cum
        for ln in lines:
            per_line[ln["id"]].append(round(spend_at([ln], dates, me), 2))
    return rows, per_line


def quarters(rows: list[dict]) -> list[dict]:
    q: dict = {}
    for r in rows:
        y, m = int(r["month"][:4]), int(r["month"][5:7])
        k = f"{y}-Q{(m - 1) // 3 + 1}"
        q[k] = round(q.get(k, 0.0) + r["spend_usd"], 2)
    return [{"quarter": k, "spend_usd": v} for k, v in q.items()]


def payments(rows: list[dict], lag: int, ret_pct: float, dlp: int) -> list[dict]:
    """Certified value less retention, paid `lag` months later; retention 50% at completion, 50% after DLP."""
    n = len(rows)
    L = n + lag + dlp + 1
    paid = [0.0] * L
    held = 0.0
    for i, r in enumerate(rows):
        ret = r["spend_usd"] * ret_pct / 100
        held += ret
        paid[i + lag] += r["spend_usd"] - ret
    paid[n - 1 + lag] += held / 2
    paid[n - 1 + lag + dlp] += held - held / 2
    y, m = int(rows[0]["month"][:4]), int(rows[0]["month"][5:7])
    out, cum = [], 0.0
    for i in range(L):
        yy, mm = y + (m - 1 + i) // 12, (m - 1 + i) % 12 + 1
        cum += paid[i]
        if paid[i] or i < n + lag:
            out.append({"month": f"{yy:04d}-{mm:02d}", "certified_usd": rows[i]["spend_usd"] if i < n else 0.0,
                        "paid_usd": round(paid[i], 2), "cum_paid_usd": round(cum, 2)})
    return out


# ------------------------------------------------------------------ Excel helpers
def _wb():
    from openpyxl import Workbook
    wb = Workbook()
    wb.remove(wb.active)
    return wb


def _sheet(wb, title: str, header: list, rows: list, widths: dict | None = None, note: str | None = None,
           money_cols: tuple = ()):
    from openpyxl.styles import Font, PatternFill
    ws = wb.create_sheet(title[:31])
    ws.append([DRAFT_STAMP])
    ws["A1"].font = Font(bold=True, color="C00000")
    ws.append([note or title])
    ws["A2"].font = Font(bold=True, size=12)
    ws.append([])
    ws.append(header)
    for c in ws[4]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="2F4F6F")
    for r in rows:
        ws.append(r)
    for col in money_cols:
        for row in ws.iter_rows(min_row=5, min_col=col, max_col=col):
            for c in row:
                c.number_format = "#,##0.00"
    for k, w in (widths or {}).items():
        ws.column_dimensions[k].width = w
    ws.freeze_panes = "A5"
    return ws


def _assumption_sheet(wb, assumptions: list, required: list | None = None, title="Assumptions"):
    rows = [[i + 1, a] for i, a in enumerate(assumptions)]
    if required:
        rows += [[None, None], [None, "Required inputs / questions"]] + [[None, r] for r in required]
    _sheet(wb, title, ["#", "Assumption"], rows, {"A": 5, "B": 140})


# ------------------------------------------------------------------ writers
def write_alignment_xlsx(data: dict, path: Path) -> Path:
    b = data["baseline"]
    acts = {a["id"]: a for a in b["activities"]}
    wb = _wb()
    rows = []
    for ln in b["cost_lines"]:
        rows.append([ln["id"], ln["element"], ln.get("category"), ln["trade"], ln["budget_usd"],
                     "; ".join(f"{lk['id']} {acts[lk['id']]['name']} ({lk['share'] * 100:.1f}%)" for lk in ln["activities"]),
                     ", ".join(ln["sheets"]), ", ".join(ln["levels"]),
                     sum(1 for e in data["elements"] if e.get("cost_line") == ln["id"]), ln.get("mapping")])
    _sheet(wb, "Alignment", ["Ref", "Cost element", "Category", "Trade", "Budget USD", "Activities (share)",
                             "Sheets", "Levels", "Elements", "Mapping"], rows,
           {"A": 8, "B": 44, "C": 16, "D": 11, "E": 14, "F": 90, "G": 30, "H": 18, "I": 9, "J": 10},
           "Alignment matrix - cost element <-> activities <-> sheets/levels (DRAFT)", money_cols=(5,))
    act_ids = [a["id"] for a in b["activities"]]
    mrows = []
    for ln in b["cost_lines"]:
        sh = {lk["id"]: lk["share"] for lk in ln["activities"]}
        mrows.append([ln["id"], ln["element"]] + [round(sh[a] * 100, 2) if a in sh else None for a in act_ids])
    ws = _sheet(wb, "Matrix", ["Ref", "Cost element"] + act_ids, mrows, {"A": 8, "B": 40},
                "Share of each cost line per activity (%)")
    for i, a in enumerate(act_ids):
        ws.cell(row=3, column=3 + i, value=acts[a]["name"][:30])
    exc = [[x["type"], x["ref"], x["value_usd"], x["proposed_mapping"], x["status"]]
           for x in sorted(data["exceptions"], key=lambda x: -x["value_usd"])]
    _sheet(wb, "Exceptions", ["Type", "Ref", "Value USD", "Proposed mapping assumption", "Status"], exc,
           {"A": 24, "B": 16, "C": 14, "D": 120, "E": 10}, "Exceptions only (priced-not-programmed, "
           "programmed-not-priced, drawn-not-in-either) - confirm or correct", money_cols=(3,))
    erows = [[e["id"], e["kind"], e["trade"], e.get("level"), e.get("activity"), e.get("remove_activity"),
              e.get("cost_line"), e.get("source")] for e in data["elements"]]
    _sheet(wb, "Elements", ["Element", "Kind", "Trade", "Level", "Activity", "Remove activity", "Cost line",
                            "Source"], erows, {"A": 30, "C": 18})
    _sheet(wb, "Sources", ["Id", "File", "Kind", "Sheet", "Notes"],
           [[s["id"], s["file"], s["kind"], s["sheet"], s["notes"]] for s in data["sources"]],
           {"A": 7, "B": 60, "D": 20, "E": 60})
    _assumption_sheet(wb, data["assumptions"], data.get("questions"))
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


def write_cashflow_xlsx(block: dict, per_line: dict, path: Path, judgement: list, assumptions: list,
                        baseline: dict | None = None, title="Cash flow (value earned)") -> Path:
    from openpyxl.chart import BarChart, LineChart, Reference
    from openpyxl.styles import Font
    rate = fx_rate()
    total = block["total_usd"]
    wb = _wb()
    cf = block["cashflow"]
    base_cum = {r["month"]: r["cum_usd"] for r in (baseline or {}).get("cashflow", [])}
    rows = []
    for r in cf:
        y, m = int(r["month"][:4]), int(r["month"][5:7])
        rows.append([r["month"], month_end(y, m), r["spend_usd"], r["cum_usd"], round(r["cum_usd"] * rate, 2),
                     round(r["cum_usd"] / total * 100, 2) if total else 0] +
                    ([base_cum.get(r["month"])] if baseline else []))
    hdr = ["Month", "Month-end", "Spend USD", "Cumulative USD", "Cumulative XCG", "% complete"] + \
        (["Baseline cumulative USD"] if baseline else [])
    ws = _sheet(wb, "Cash flow", hdr, rows, {"A": 10, "B": 12, "C": 16, "D": 18, "E": 18, "F": 11, "G": 22},
                title, money_cols=(3, 4, 5, 7))
    last = 4 + len(rows)
    peak = max(cf, key=lambda r: r["spend_usd"])
    ws.cell(row=last + 2, column=1, value="Total (formula)").font = Font(bold=True)
    ws.cell(row=last + 2, column=3, value=f"=SUM(C5:C{last})").number_format = "#,##0.00"
    ws.cell(row=last + 3, column=1, value="Cost plan total").font = Font(bold=True)
    ws.cell(row=last + 3, column=3, value=total).number_format = "#,##0.00"
    ws.cell(row=last + 4, column=1, value="Difference (must be 0)").font = Font(bold=True)
    ws.cell(row=last + 4, column=3, value=f"=ROUND(C{last + 2}-C{last + 3},2)")
    ws.cell(row=last + 4, column=4, value=round(sum(r["spend_usd"] for r in cf) - total, 2))
    ws.cell(row=last + 4, column=5, value="<- Python check")
    ws.cell(row=last + 5, column=1, value="Peak month").font = Font(bold=True)
    ws.cell(row=last + 5, column=3, value=f"{peak['month']}  ({peak['spend_usd']:,.2f} USD)")
    ch = LineChart()
    ch.title = "S-curve - cumulative value earned (USD)"
    ch.height, ch.width = 9, 22
    ch.add_data(Reference(ws, min_col=4, min_row=4, max_row=last), titles_from_data=True)
    if baseline:
        ch.add_data(Reference(ws, min_col=7, min_row=4, max_row=last), titles_from_data=True)
    ch.set_categories(Reference(ws, min_col=1, min_row=5, max_row=last))
    ws.add_chart(ch, "I4")
    bc = BarChart()
    bc.title = "Monthly spend (USD)"
    bc.height, bc.width = 7, 22
    bc.add_data(Reference(ws, min_col=3, min_row=4, max_row=last), titles_from_data=True)
    bc.set_categories(Reference(ws, min_col=1, min_row=5, max_row=last))
    ws.add_chart(bc, "I24")
    _sheet(wb, "Quarters", ["Quarter", "Spend USD"], [[q["quarter"], q["spend_usd"]] for q in quarters(cf)],
           {"A": 12, "B": 18}, "Spend per calendar quarter", money_cols=(2,))
    months = [r["month"] for r in cf]
    lrows = []
    for ln in block["cost_lines"]:
        cums = per_line.get(ln["id"], [])
        spend = [round(c - (cums[i - 1] if i else 0.0), 2) for i, c in enumerate(cums)]
        lrows.append([ln["id"], ln["element"], ln["budget_usd"]] + spend)
    ws2 = _sheet(wb, "By cost line", ["Ref", "Cost element", "Budget USD"] + months, lrows, {"A": 8, "B": 40, "C": 14},
                 "Monthly spend per cost line (USD)", money_cols=tuple(range(3, 4 + len(months))))
    from openpyxl.utils import get_column_letter
    lr = 4 + len(lrows)
    ws2.cell(row=lr + 1, column=2, value="Total")
    for j in range(3, 4 + len(months)):
        cl = get_column_letter(j)
        ws2.cell(row=lr + 1, column=j, value=f"=SUM({cl}5:{cl}{lr})").number_format = "#,##0.00"
    jl = judgement
    lag = next((x.get("value") for x in jl if x["id"] == "J7"), None) or {}
    pay = payments(cf, int(lag.get("lag_months", DEFAULT_LAG_MONTHS)), float(lag.get("retention_pct", DEFAULT_RETENTION_PCT)),
                   int(lag.get("dlp_months", DEFAULT_DLP_MONTHS)))
    _sheet(wb, "Payments", ["Month", "Certified value USD", "Paid USD", "Cumulative paid USD"],
           [[p["month"], p["certified_usd"], p["paid_usd"], p["cum_paid_usd"]] for p in pay], {"A": 10, "B": 20, "C": 16, "D": 20},
           f"Payment view (optional): lag {lag.get('lag_months', DEFAULT_LAG_MONTHS)} month(s), retention "
           f"{lag.get('retention_pct', DEFAULT_RETENTION_PCT)}% (50% at completion, 50% after "
           f"{lag.get('dlp_months', DEFAULT_DLP_MONTHS)}-month DLP) - parameters in Judgement log", money_cols=(2, 3, 4))
    _sheet(wb, "Judgement log", ["Id", "Topic", "Decision", "Source"],
           [[j["id"], j["topic"], j["decision"], j["source"]] for j in judgement], {"A": 6, "B": 26, "C": 110, "D": 50})
    _assumption_sheet(wb, assumptions)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


def write_cost_plan_input(lines: list[dict], path: Path, project: str, assumptions: list, title: str) -> Path:
    from openpyxl.styles import Font
    wb = _wb()
    rows = [[ln["id"], ln["element"], ln.get("trade", COST_TRADE.get(ln.get("category"), "")), ln.get("code"),
             ln.get("description", ln["element"]), ln.get("unit"), ln.get("qty"), ln.get("rate_usd"), ln["budget_usd"],
             ln.get("rate_source"), ", ".join(ln.get("levels_in", [])), ", ".join(ln.get("sheets_in", []))]
            for ln in lines]
    ws = _sheet(wb, "Cost Plan", ["Ref", "Element", "Trade", "Code", "Description", "Unit", "Qty", "Rate USD",
                                  "Amount USD", "Rate source", "Levels", "Sheets"], rows,
                {"A": 7, "B": 46, "C": 11, "D": 12, "E": 46, "F": 7, "G": 11, "H": 12, "I": 15, "J": 60},
                f"{title} - {project}", money_cols=(7, 8, 9))
    ws.append([])
    ws.append([None, "TOTAL", None, None, None, None, None, None, round(sum(ln["budget_usd"] for ln in lines), 2)])
    ws.cell(row=ws.max_row, column=2).font = Font(bold=True)
    ws.cell(row=ws.max_row, column=9).number_format = "#,##0.00"
    _assumption_sheet(wb, assumptions)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


def write_programme_xlsx(acts: list[dict], path: Path, title: str, start: dt.date | None, assumptions: list,
                         baseline: dict | None = None) -> Path:
    wb = _wb()
    base = {a["id"]: a for a in (baseline or [])}
    rows = []
    for a in acts:
        preds = ", ".join(p if isinstance(p, str) else (p[0] + ("" if p[1] == "FS" and not p[2] else
                                                               f"{p[1]}+{p[2]:g}d")) for p in a.get("preds", []))
        r = [a["id"], a.get("wbs"), a["name"], a.get("trade"), a.get("duration_d"), preds, _d(a.get("start")),
             _d(a.get("finish")), a.get("float_d"), "Y" if a.get("critical") else ""]
        if baseline is not None:
            b = base.get(a["id"])
            r += [_d(b["start"]) if b else None, _d(b["finish"]) if b else None,
                  ((_d(a["finish"]) - _d(b["finish"])).days if b and a.get("finish") else None)]
        rows.append(r)
    hdr = ["ID", "WBS", "Activity", "Trade", "Duration (wd)", "Predecessors", "Start", "Finish", "Total float (wd)",
           "Critical"] + (["Baseline start", "Baseline finish", "Finish variance (cal. days)"] if baseline is not None else [])
    ws = _sheet(wb, "Programme", hdr, rows, {"A": 9, "B": 6, "C": 48, "D": 11, "E": 12, "F": 22, "G": 12, "H": 12,
                                             "K": 14, "L": 14, "M": 14}, title)
    for row in ws.iter_rows(min_row=5):
        for c in row:
            if isinstance(c.value, dt.date):
                c.number_format = "yyyy-mm-dd"
    ws["E2"] = f"Project start: {start.isoformat() if start else 'REQUIRED INPUT'}"
    _assumption_sheet(wb, assumptions)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


# ------------------------------------------------------------------ build
def _judgement(params: dict | None = None) -> list[dict]:
    p = {"lag_months": DEFAULT_LAG_MONTHS, "retention_pct": DEFAULT_RETENTION_PCT, "dlp_months": DEFAULT_DLP_MONTHS,
         **(params or {})}
    return [
        {"id": "J1", "topic": "services split (1st / 2nd fix)",
         "decision": "MEP trade budgets 60% 1st fix / 40% 2nd fix; HVAC 55% 1st fix / 30% 2nd fix / 15% roof plant; "
                     "sanitary ware 100% 2nd fix; within a fix, split over level bands by activity duration.",
         "source": "QS convention (assumption) - confirm against MEP subcontract payment schedule"},
        {"id": "J2", "topic": "prelims spread (time-related)",
         "decision": "Time-related preliminaries spread evenly over the whole programme (hammock H-PROJECT, linear).",
         "source": "Standard QS practice (assumption)"},
        {"id": "J3", "topic": "prelims spread (fixed)",
         "decision": "Fixed preliminaries 70% at site establishment, 30% at demobilisation.",
         "source": "Assumption - confirm with contractor's prelims breakdown"},
        {"id": "J4", "topic": "temporary works hire",
         "decision": "Tower crane, hoist and scaffold budgets spread evenly from install start to removal finish "
                     "(hammocks); they are time-related (extended on delay).",
         "source": "Assumption"},
        {"id": "J5", "topic": "risk / contingency spread",
         "decision": "Contingency spread pro-rata to the value of all other work in each activity (not held back).",
         "source": "Assumption - alternative: hold contingency to the end"},
        {"id": "J6", "topic": "spend definition",
         "decision": "Spend = value earned (work in place); fraction = clamp((d - start + 1) / (finish - start + 1), "
                     "0, 1) in calendar days at the END of day d; month-end = last calendar day.",
         "source": "docs/specs/5d_data_schema.md"},
        {"id": "J7", "topic": "payment lag & retention (optional)",
         "decision": f"Payments view only: lag {p['lag_months']} month(s), retention {p['retention_pct']}% "
                     f"released 50% at completion and 50% after a {p['dlp_months']}-month defects period. "
                     "Not applied to 5d_data.json cashflow.",
         "source": "Assumption - confirm contract payment terms", "value": p},
        {"id": "J8", "topic": "level split & slab casting",
         "decision": "Per-level activities share a cost line by activity duration; a suspended slab at level k is "
                     "cast with the frame activity of level k-1 (roof slab with the top frame).",
         "source": "Assumption"},
    ]


def build(project: Path, source: Path | None = None, quiet: bool = False) -> dict:
    P = Path(project).resolve()
    out = P / OUT_DIR
    out.mkdir(parents=True, exist_ok=True)
    say = (lambda *a: None) if quiet else print
    assumptions = list(BASE_ASSUMPTIONS)
    questions, notices = [], []
    inp = discover(P, source)
    manifest_before = input_manifest(inp, P)
    sources, sid = [], [0]

    def add_src(file, kind, sheet, notes=""):
        sid[0] += 1
        s = {"id": f"S{sid[0]}", "file": file, "kind": kind, "sheet": sheet, "notes": notes}
        sources.append(s)
        return s["id"]
    # ---- elements
    ifc = sorted(inp["ifc"], key=lambda p: (0 if "5d_inputs" in p.parts else 1 if "04_drawings" in p.parts else 2,
                                            p.name.lower() == "model.ifc", p.name))
    levels, raw, el_src, q_model = [], [], None, None
    # optional level list: concept model (02_design/**/concept_model.json) or project.yaml `levels:`
    hint, cm_info = [], {}
    if inp["concept_model"]:
        hint, cm_notes, cm_info = concept_levels(inp["concept_model"])
        assumptions += cm_notes
        if hint:
            lvtxt = ", ".join(f"{lv['id']} +{lv['elevation_m']:.2f}" for lv in hint)
            add_src(_rel(inp["concept_model"], P), "drawing", "concept model",
                    f"concept model v{cm_info.get('version') or '?'} - levels from {cm_info.get('levels_key')}: {lvtxt}")
            assumptions.append(f"Levels from the concept model {inp['concept_model'].name} "
                               f"({cm_info.get('levels_key')}): {lvtxt}.")
    if not hint:
        hint = project_levels(P)
        if hint:
            assumptions.append("Levels from project.yaml: " + ", ".join(f"{lv['id']} +{lv['elevation_m']:.2f}"
                                                                         for lv in hint))

    def _required(notes):
        for nt in notes:
            if nt.startswith("REQUIRED INPUT"):
                questions.append(nt.split(":", 1)[1].strip())
    if ifc:
        levels, raw, notes = elements_from_ifc(ifc[0], skip_mep=inp["building_model"] is not None)
        assumptions += notes
        el_src = add_src(_rel(ifc[0], P), "ifc", ifc[0].stem, f"{len(raw)} elements read (bounding boxes)")
        if len(ifc) > 1:
            assumptions.append(f"Several IFC files found; used {ifc[0].name}; others: " +
                               ", ".join(p.name for p in ifc[1:]))
    elif inp["blueprints"]:
        levels, raw, notes = elements_from_blueprints(inp["blueprints"])
        assumptions += notes
        el_src = add_src(_rel(inp["blueprints"][0].parent, P), "drawing", "blueprint JSON",
                         f"{len(inp['blueprints'])} blueprint JSON file(s)")
    elif inp["mesh"]:
        mesh = sorted(inp["mesh"], key=lambda p: (
            0 if "5d_inputs" in p.parts else 1 if "05_bim" in p.parts else 2 if "04_drawings" in p.parts else 3,
            not re.search(r"massing|model|building|bim|export|hotel|project", p.name, re.I), -p.stat().st_size))
        levels, raw, notes, q_model = elements_from_mesh(mesh[0], hint or None, cm_info.get("gfa_ref"))
        assumptions += notes
        _required(notes)
        el_src = add_src(_rel(mesh[0], P), "drawing", mesh[0].stem,
                         f"3D model export (GLB/glTF/OBJ): {len(raw)} elements (component boxes / small meshes)")
        if len(mesh) > 1:
            assumptions.append(f"Several 3D exports found; used {mesh[0].name}; not used: " +
                               ", ".join(p.name for p in mesh[1:6]) + (" ..." if len(mesh) > 6 else ""))
        if not hint:
            questions.append(f"Levels were not given - z-bands of {GLB_STOREY_H} m assumed for {mesh[0].name}; "
                             "confirm level names and floor-to-floor heights.")
        if any(n.startswith("WARNING: model main envelope") for n in notes):
            questions.append(f"{mesh[0].name} has fewer storeys than the concept model levels - is the 3D model "
                             "current? (quantities and GFA are measured on the model)")
        if inp["dxf"] and raw:   # cross-check footprint against the DXF plan outlines (no geometry taken from it)
            try:
                _, dxf_raw, dxf_notes = elements_from_dxf(inp["dxf"], [])
            except Exception:
                dxf_raw, dxf_notes = [], []
            b = [e for e in raw if e["kind"] in ("slab", "wall", "column", "facade", "window")]
            if dxf_raw and b:
                gx = max(e["max"][0] for e in b) - min(e["min"][0] for e in b)
                gy = max(e["max"][1] for e in b) - min(e["min"][1] for e in b)
                big = max(dxf_raw, key=lambda e: (e["max"][0] - e["min"][0]) * (e["max"][1] - e["min"][1]))
                assumptions.append(f"Cross-check: largest DXF plan outline ({Path(big['source_file']).name}) "
                                   f"{big['max'][0] - big['min'][0]:.1f} x {big['max'][1] - big['min'][1]:.1f} m vs "
                                   f"3D model building {gx:.1f} x {gy:.1f} m (DXF units scaled, sheet frames excluded).")
            assumptions += [n for n in dxf_notes if n.startswith("REQUIRED INPUT")]
    elif inp["dxf"]:
        levels, raw, notes = elements_from_dxf(inp["dxf"], [], hint or None)
        assumptions += notes
        _required(notes)
        if raw:
            el_src = add_src(_rel(inp["dxf"][0].parent, P), "drawing", "DXF", "DXF fallback")
            if not hint:
                questions.append("Storey heights are not in the DXF plans - confirm floor-to-floor heights (3.0 m "
                                 "assumed).")
    if not raw:
        questions.append("No IFC, blueprint JSON or readable DXF plans found - 3D elements cannot be derived; "
                         "supply an IFC or run /blueprint-to-json on the PDFs.")
    level_ids = [lv["id"] for lv in levels]
    building_levels = [lv["id"] for lv in levels if not (lv["elevation_m"] < -0.3 and _level_num(lv["id"]) is None)]
    ground = building_levels[0] if building_levels else None
    elements = []
    for e in raw:
        e["_cat"] = element_category(e, building_levels)
    # ---- drawings
    sheets = []
    for p in inp["pdf"] + inp["dxf"]:
        for s in sheet_infos(p, level_ids, P, ground):
            s["id"] = add_src(s["file"], s["kind"], s["sheet"], s["notes"])
            sheets.append(s)
    if ifc:
        sheets.append({"sheet": ifc[0].stem, "levels": level_ids, "kind": "ifc", "dkind": "model", "id": el_src})
    if not inp["pdf"] and not inp["dxf"] and not ifc and not inp["mesh"]:
        questions.append("No drawings (PDF/DXF/IFC) found in 04_drawings / 05_bim / 5d_inputs.")
    mep, bm = [], None
    if inp["building_model"]:
        mep, bm, notes = mep_from_building_model(inp["building_model"])
        assumptions += notes
        bm_src = add_src(_rel(inp["building_model"], P), "ifc", "building_model.json", "route-mep MEP model")
        for e in mep:
            e["source_id"] = bm_src
    # ---- cost plan
    drafts = out / "drafts"
    if inp["cost_plan"]:
        cp = sorted(inp["cost_plan"], key=lambda p: (not re.search(r"cost.?plan|budget|begroting|raming",
                                                                  p.name, re.I), p.name))
        lines, notes = read_cost_plan(cp[0])
        assumptions += notes
        cp_src = add_src(_rel(cp[0], P), "cost_plan", cp[0].stem, notes[0] if notes else "")
        if len(cp) > 1:
            questions.append(f"Several cost plans found - used {cp[0].name}. Is that the current baseline? "
                             f"(others: {', '.join(p.name for p in cp[1:3])})")
        if not lines:
            why = next((n for n in notes if "without saved values" in n), None)
            questions.append(why or f"Cost plan {cp[0].name} could not be read (no Amount/Description columns).")
    else:
        lines = []
    q = q_model if q_model is not None else measure([e for e in raw if not e.get("context")], building_levels)
    if not lines:
        lines, req = draft_cost_lines(q)
        if q_model is not None:
            req.append("not measurable from a massing model (required inputs): foundations & excavation, frame "
                       "(columns/beams/cores), stairs, lifts, internal partitions & doors, finishes, MEP, FF&E, "
                       "prelims, contingency")
        for i, ln in enumerate(lines):
            ln["id"] = f"D{(i + 1) * 10:03d}"
            ln["description"] = ln["element"]
        notices.append(f"NOTICE: no cost plan found - DRAFTED {len(lines)} lines from model quantities x "
                       f"{_cost.rates_label()} into 5d/drafts/draft-cost-plan.xlsx. Prelims, contingency and items without "
                       "a library rate are NOT included (required inputs)."
                       + (f" {_cost.SAMPLE_NOTE}." if _cost.rates_are_sample() else ""))
        assumptions.append("Cost plan DRAFTED (no input found) - incomplete: " + "; ".join(req[:8]))
        questions.append("No cost plan found - please supply the QS cost plan (draft is incomplete: no prelims, "
                         "contingency or items without a library rate).")
        if lines:
            write_cost_plan_input(lines, drafts / "draft-cost-plan.xlsx", P.name, assumptions[-1:] + req,
                                  "DRAFT cost plan (generated, not an input)")
            cp_src = add_src(_rel(drafts / "draft-cost-plan.xlsx", P), "cost_plan", "draft-cost-plan",
                             "DRAFTED by fived.py")
        else:
            cp_src = None
    # ---- programme
    if inp["programme"]:
        pg = sorted(inp["programme"], key=lambda p: (p.suffix.lower() == ".csv", not re.search(
            r"programme|program|planning|schedule", p.name, re.I), p.name))
        acts_in, start, notes = read_programme(pg[0])
        assumptions += notes
        pg_src = add_src(_rel(pg[0], P), "programme", pg[0].stem, notes[0] if notes else "")
        if len(pg) > 1:
            assumptions.append(f"Several programmes found - used {pg[0].name}.")
    else:
        acts_in, start = [], None
    if not acts_in:
        cats = {ln.get("category") or classify(ln["element"], COST_CATS) for ln in lines} | \
               {e["_cat"] for e in raw}
        acts_in = draft_programme(cats, [lv for lv in building_levels if lv != roof_level(building_levels)]
                                  or ["L1"])
        start = None
        notices.append(f"NOTICE: no programme found - DRAFTED {len(acts_in)} activities from the standard sequence "
                       "(placeholder durations) into 5d/drafts/draft-programme.xlsx.")
        assumptions.append("Programme DRAFTED from engine/fived.py programme_template - durations are placeholders.")
        questions.append("No programme found - please supply the contractor's programme (draft durations are "
                         "placeholders) and the construction start date.")
        pg_src = None
    run, sa = schedule_programme(acts_in, start, notices)
    assumptions += [s.replace("QUESTION: ", "") for s in sa]
    questions += [s.replace("QUESTION: ", "") for s in sa if s.startswith("QUESTION")]
    acts = []
    for a in acts_in:
        r = run["rows"][a["id"]]
        cat = classify(a["name"], ACT_CATS)
        acts.append({"id": a["id"], "wbs": a.get("wbs", ""), "name": a["name"],
                     "trade": str(a.get("trade_in") or ACT_TRADE.get(cat, "general")).lower(),
                     "start": r["start"], "finish": r["finish"], "duration_d": int(r["duration_d"]),
                     "preds": [p[0] for p in a["preds"] if p[0] in run["rows"]], "float_d": r["float_d"],
                     "critical": bool(r["critical"]), "level": None, "category": cat, "snet": a.get("snet"),
                     "cost_element": a.get("cost_element"),
                     "_lags": [list(p) for p in a["preds"] if p[2] or p[1] != "FS"]})
    if pg_src is None:
        write_programme_xlsx([{**a, "start": _iso(a["start"]), "finish": _iso(a["finish"])} for a in acts],
                             drafts / "draft-programme.xlsx", "DRAFT programme (generated, not an input)",
                             run["start"], assumptions[-2:])
        pg_src = add_src(_rel(drafts / "draft-programme.xlsx", P), "programme", "draft-programme", "DRAFTED by fived.py")
    # ---- explicit element map (optional sheet 'ElementMap' in the programme workbook)
    if inp["programme"] and pg_src is not None:
        emap = read_element_map(pg[0])
        if emap:
            n_map, bad = apply_element_map(raw, emap, {a["id"] for a in acts}, {ln["id"] for ln in lines})
            assumptions.append(f"ElementMap in {pg[0].name}: {n_map} of {len(raw)} 3D elements mapped explicitly to "
                               "activity + cost line (wins over keyword mapping).")
            assumptions += [f"ElementMap problem: {b}" for b in bad[:5]]
    # ---- alignment
    al = align(lines, acts, raw + mep, building_levels, sheets)
    assumptions += al["assumptions"]
    for a in acts:
        a["level"] = level_label(a["levels"])
    all_acts = acts + al["hammocks"]
    # ---- elements out
    for e in raw + mep:
        src = e.get("source_id") or el_src
        trade = e.get("trade") or ("external" if e["_cat"] in ("external_works", "landscaping") or
                                   e["_cat"].startswith("other:") else
                                   {"window": "facade", "facade": "facade", "roof": "roof", "wall": "finishes"}.get(
                                       e["kind"], "structure"))
        if e["kind"] in ("column", "beam") and e["material"] == "steel" and e["_cat"] == "roof_steel":
            trade = "roof"
        if e.get("context"):
            elements.append(_el(e["id"], e["kind"], "site", None, e["min"], e["max"], e["material"],
                                e.get("colour") or MAT_COLOUR.get(e["material"]), None, None, src, context=True))
        else:
            elements.append(_el(e["id"], e["kind"], trade, e.get("level"), e["min"], e["max"], e["material"],
                                e.get("colour") or (MAT_COLOUR.get(e["material"])), e.get("activity"),
                                e.get("cost_line"), src))
        if e.get("mesh"):
            elements[-1]["mesh"] = e["mesh"]
    bld = [e for e in raw if e["kind"] not in ("site", "mep") and not e.get("context")]
    if bld:
        bbox = (min(e["min"][0] for e in bld), min(e["min"][1] for e in bld), max(e["max"][0] for e in bld),
                max(e["max"][1] for e in bld), max(e["max"][2] for e in bld))
        plot = None
        if bm and (bm.get("site") or {}).get("plot_polygon_m"):
            pp = bm["site"]["plot_polygon_m"]
            plot = (min(p[0] for p in pp), min(p[1] for p in pp), max(p[0] for p in pp), max(p[1] for p in pp))
        site_own = [e for e in raw if e["kind"] == "site" and not e.get("context") and e.get("material") != "tree"]
        if plot is None and site_own:
            sp = (min(e["min"][0] for e in site_own), min(e["min"][1] for e in site_own),
                  max(e["max"][0] for e in site_own), max(e["max"][1] for e in site_own))
            if sp[0] <= bbox[0] and sp[1] <= bbox[1] and sp[2] >= bbox[2] and sp[3] >= bbox[3]:
                plot = sp     # own site works only define the plot when they surround the building
        if plot is None:
            plot = (bbox[0] - 6, bbox[1] - 8, bbox[2] + 6, bbox[3] + 6)
            assumptions.append("Plot boundary not found - ASSUMED building footprint + 6 m (8 m to the front street).")
            questions.append("Confirm the plot boundary / site plan (generated site context uses footprint + 6 m).")
        temps = temporary_works(bbox, plot, levels, building_levels, al["by_cat"], al["lines_by_cat"], acts, assumptions)
        limit = (bbox[0] - SITE_MARGIN_M, bbox[1] - SITE_MARGIN_M, bbox[2] + SITE_MARGIN_M, bbox[3] + SITE_MARGIN_M)
        model_ctx = [e for e in elements if e.get("context")]
        if max(bbox[2] - bbox[0], bbox[3] - bbox[1]) > MAX_PLAN_DIM_M:
            assumptions.append("Site context NOT generated: building extent fails the sanity limit.")
            elements += temps
        elif model_ctx:
            kept = bound_site(model_ctx, limit)
            elements = [e for e in elements if not e.get("context")] + temps + kept
            assumptions.append(f"Site context taken from the 3D model ({len(kept)} of {len(model_ctx)} context "
                               f"components within the building + {SITE_MARGIN_M:.0f} m); none generated.")
        else:
            gen = site_context(plot)
            kept = bound_site(gen, limit)
            elements += temps + kept
            assumptions.append(f"Site context generated within the building + {SITE_MARGIN_M:.0f} m "
                               f"({len(kept)} elements, cap {MAX_SITE_ELEMENTS}).")
    add_src("(generated by engine/fived.py)", "site_plan", "GEN", "site context + temporary works, schematic")
    for s in sources:
        if s["sheet"] == "GEN":
            for e in elements:
                if e["source"] == "S-GEN":
                    e["source"] = s["id"]
    # ---- cost lines out
    cost_lines = []
    for ln in al["lines"]:
        cost_lines.append({"id": ln["id"], "element": ln["element"], "trade": ln["trade"], "budget_usd": ln["budget_usd"],
                           "activities": ln["activities"], "sheets": ln["sheets"], "levels": ln["levels"],
                           "category": ln["category"], "code": ln.get("code"), "unit": ln.get("unit"),
                           "qty": ln.get("qty"), "rate_usd": ln.get("rate_usd"), "rate_source": ln.get("rate_source"),
                           "time_related": bool(ln.get("time_related")), "mapping": ln.get("_how"),
                           "source": cp_src})
    acts_json = [_act_json(a) for a in all_acts]
    rows, per_line = cashflow(cost_lines, acts_json)
    total = round(sum(c["budget_usd"] for c in cost_lines), 2)
    gfa = float(q.get("gfa_m2") or 0.0)
    if total > 0 and gfa > 0:
        upm = total / gfa
        assumptions.append(f"Cost check: {total:,.0f} USD / GFA {gfa:,.0f} m2 = {upm:,.0f} USD/m2"
                           + (" (draft cost plan: structure/envelope items only)." if q_model is not None and
                              not inp["cost_plan"] else "."))
        if upm > USD_PER_M2_MAX or upm < USD_PER_M2_MIN:
            w = (f"WARNING: cost {upm:,.0f} USD/m2 GFA is outside {USD_PER_M2_MIN:,.0f}-{USD_PER_M2_MAX:,.0f} "
                 f"USD/m2 - check units/scale of the model and the cost plan before using this total.")
            assumptions.append(w)
            notices.append(w)
            questions.insert(0, w.replace("WARNING: ", ""))
    elif total > 0 and not gfa:
        notices.append("WARNING: no GFA measured - USD/m2 sanity check not possible.")
    completion = max(a["finish"] for a in acts)
    judgement = _judgement()
    exceptions = sorted(al["exceptions"], key=lambda x: -x["value_usd"])
    # questions (max 3 printed; all kept)
    top_exc = [x for x in exceptions if x["value_usd"] > 0][:1]
    for x in top_exc:
        questions.append(f"{x['ref']} ({x['type'].replace('_', ' ')}, {x['value_usd']:,.0f} USD): accept the "
                         f"proposed mapping? {x['proposed_mapping']}")
    questions.append("Confirm the services 1st/2nd fix split (60/40) and payment terms (1-month lag, 5% retention).")
    data = {"stamp": DRAFT_STAMP, "project": P.name, "generated": dt.date.today().isoformat(),
            "currency": {"base": "USD", "alt": "XCG", "rate": fx_rate()},
            "assumptions": assumptions, "judgement_log": [{k: v for k, v in j.items() if k != "value"} | (
                {"value": j["value"]} if "value" in j else {}) for j in judgement],
            "sources": sources,
            "baseline": {"activities": acts_json, "cost_lines": cost_lines, "cashflow": rows,
                         "completion": completion.isoformat(), "total_usd": total, "start": run["start"].isoformat(),
                         "critical_path": run["critical_path"],
                         "peak_month": max(rows, key=lambda r: r["spend_usd"])["month"]},
            "current": None, "elements": elements, "developer": None, "exceptions": exceptions,
            "levels": levels, "questions": questions, "notices": notices}
    # keep previous update/developer if the baseline is unchanged; archive the previous file
    prev_path = out / "5d_data.json"
    if prev_path.exists():
        prev = json.loads(prev_path.read_text())
        arch = out / "archive"
        arch.mkdir(exist_ok=True)
        shutil.copy2(prev_path, arch / f"5d_data_{dt.datetime.now():%Y%m%d_%H%M%S}.json")
        if prev.get("baseline", {}).get("total_usd") == total and prev["baseline"].get("completion") == data["baseline"]["completion"]:
            data["current"] = prev.get("current")
            data["developer"] = prev.get("developer")
        elif prev.get("current"):
            notices.append("NOTICE: baseline changed since the last build - previous 5d_data.json archived; run "
                           "update again.")
    prev_path.write_text(json.dumps(data, indent=1, default=str))
    write_alignment_xlsx(data, out / "01-alignment.xlsx")
    write_cashflow_xlsx(data["baseline"], per_line, out / "02-cash-flow.xlsx", judgement, assumptions)
    (out / "inputs_manifest.json").write_text(json.dumps({"stamp": DRAFT_STAMP, "built": dt.datetime.now().isoformat(
        timespec="seconds"), "files": manifest_before}, indent=1))
    assert input_manifest(discover(P, source), P) == manifest_before, "inputs changed during build"
    # ---- chat summary
    say(DRAFT_STAMP)
    for n in notices:
        say(n)
    say(f"5D baseline {P.name}: {len(acts)} activities, {len(cost_lines)} cost lines, {len(elements)} elements")
    kc: dict = {}
    for e in elements:
        k = e["kind"] + (" (context)" if e.get("context") else "")
        kc[k] = kc.get(k, 0) + 1
    say("  elements by kind: " + ", ".join(f"{k} {v}" for k, v in sorted(kc.items(), key=lambda x: -x[1])))
    say(f"  levels: {', '.join(lv['id'] + ' +' + format(lv['elevation_m'], '.2f') for lv in levels) or '-'}; "
        f"GFA {gfa:,.0f} m2" + (f"; {total / gfa:,.0f} USD/m2" if gfa else ""))
    say(f"  total {total:,.2f} USD ({total * fx_rate():,.2f} XCG); completion {completion}; peak month "
        f"{data['baseline']['peak_month']}; reconciliation difference "
        f"{round(sum(r['spend_usd'] for r in rows) - total, 2):.2f}")
    say("Top-3 exceptions by value:")
    for x in exceptions[:3]:
        say(f"  - [{x['type']}] {x['ref']}: {x['value_usd']:,.0f} USD - {x['proposed_mapping']}")
    say("Questions:")
    for qn in questions[:3]:
        say(f"  ? {qn}")
    say(f"Outputs: {out / '01-alignment.xlsx'}, {out / '02-cash-flow.xlsx'}, {out / '5d_data.json'}")
    return data


def _act_json(a: dict) -> dict:
    keys = ["id", "wbs", "name", "trade", "start", "finish", "duration_d", "preds", "float_d", "critical", "level",
            "category", "snet"]
    d = {k: a.get(k) for k in keys}
    d["start"], d["finish"] = _iso(_d(a["start"])), _iso(_d(a["finish"]))
    if a.get("hammock"):
        d["hammock"] = True
        d["span"] = a["span"]
    if a.get("_lags"):
        d["lags"] = a["_lags"]
    return d


# ------------------------------------------------------------------ update
NUM = r"(\d+(?:\.\d+)?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|a|an)"
UNIT = r"(working days?|work days?|business days?|days?|weeks?|wks?|months?)"
SUBJ = r"(?P<what>[A-Za-z][\w\s/&\-']*?)"
DELAY_RES = [
    re.compile(rf"{SUBJ}\s+(?:arrived|arrives|is|was|are|were|came|delivered|running|started|starts|will be|has been|"
               rf"have been|finished|completed)?\s*(?:delayed\s+)?(?:by\s+)?(?P<n>{NUM})\s+(?P<u>{UNIT})\s+"
               rf"(?:late|behind|delay)", re.I),
    re.compile(rf"{SUBJ}\s+(?:is |was |are |were |has been |have been |got |will be )?delayed\s+(?:by\s+)?"
               rf"(?P<n>{NUM})\s+(?P<u>{UNIT})", re.I),
]
LONGER_RE = re.compile(rf"{SUBJ}\s+(?:will take|takes|took|needs|is taking|is going to take)\s+(?P<n>{NUM})\s+"
                       rf"(?P<u>{UNIT})\s+(?:longer|more|extra)", re.I)
PRICE_RE = re.compile(rf"{SUBJ}\s*(?:price|cost|rate)s?\s+(?:has |have |is |are )?(?P<dir>went up|gone up|increased|"
                      r"rose|risen|up|went down|gone down|decreased|fell|dropped|down)\s+(?:by\s+)?(?P<pct>\d+(?:\.\d+)?)\s*%",
                      re.I)
AMOUNT_RE = re.compile(rf"{SUBJ}\s+(?:will cost|costs?|cost us)\s+(?:an\s+)?(?:extra|additional|more)\s+"
                       r"(?P<cur>USD|US\$|\$|XCG|NAf\.?|ANG)?\s?(?P<amt>[\d,]+(?:\.\d+)?)\s*(?P<k>k|USD|XCG)?", re.I)
PROGRESS_RE = re.compile(rf"{SUBJ}\s+(?:is|are|was|at)\s+(?P<pct>\d+(?:\.\d+)?)\s*%\s*(?:complete|done|finished)", re.I)
DATE_RE = re.compile(r"(?:it'?s now|it is now|as at|as of|data date[:\s]|status date[:\s]|today is|date:)\s*"
                     r"(?P<d>[^.\n;]+)", re.I)
PRONOUNS = {"its", "their", "it", "they", "the", "this", "that", ""}


def _clean_subject(s: str) -> str:
    s = re.split(r"\b(?:and|but|while|so|then|also)\b|[,;:]", s)[-1]
    s = re.sub(r"^\s*(the|a|an|our|its|their)\s+", "", s.strip(), flags=re.I)
    return s.strip()


def _to_wd(n: float, unit: str) -> int:
    u = unit.lower()
    if u.startswith(("working", "work", "business")):
        return int(math.ceil(n))
    if u.startswith("w"):
        return int(round(n * 5))
    if u.startswith("month"):
        return int(round(n * 21.7))
    return int(math.ceil(n * 5 / 7))


def parse_update_text(text: str, source: str) -> tuple[list, list]:
    """Events from free text (site update / daily report). Returns (events, unparsed sentences)."""
    events, unparsed = [], []
    m = DATE_RE.search(text)
    if m:
        d = _d(m.group("d"))
        if d:
            events.append({"type": "data_date", "date": d.isoformat(), "source": source, "text": m.group(0)})
    else:
        mm = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", text)
        if mm:
            events.append({"type": "data_date", "date": mm.group(1), "source": source, "text": mm.group(0)})
    for sent in re.split(r"(?<=[.!?])\s+|\n+", text):
        s = sent.strip()
        if not s or s.startswith("#"):
            continue
        last_subj, hit = None, False
        for rx in DELAY_RES:
            for mt in rx.finditer(s):
                subj = _clean_subject(mt.group("what"))
                if subj.lower() in PRONOUNS:
                    continue
                n = _wordnum(mt.group("n"))
                events.append({"type": "delay", "what": subj, "wd": _to_wd(n, mt.group("u")),
                               "text": mt.group(0).strip(), "source": source})
                last_subj, hit = subj, True
            if hit:
                break
        for mt in LONGER_RE.finditer(s):
            subj = _clean_subject(mt.group("what"))
            events.append({"type": "extend", "what": subj, "wd": _to_wd(_wordnum(mt.group("n")), mt.group("u")),
                           "text": mt.group(0).strip(), "source": source})
            last_subj, hit = subj, True
        for mt in PRICE_RE.finditer(s):
            subj = _clean_subject(mt.group("what"))
            if subj.lower() in PRONOUNS or re.fullmatch(r"(its|their)", subj, re.I):
                subj = last_subj or ""
            pct = float(mt.group("pct")) * (-1 if re.search(r"down|decreas|fell|drop", mt.group("dir"), re.I) else 1)
            events.append({"type": "price", "what": subj, "pct": pct, "text": mt.group(0).strip(), "source": source})
            hit = True
        for mt in AMOUNT_RE.finditer(s):
            subj = _clean_subject(mt.group("what"))
            amt = float(mt.group("amt").replace(",", "")) * (1000 if (mt.group("k") or "").lower() == "k" else 1)
            cur = (mt.group("cur") or mt.group("k") or "USD").upper()
            usd = amt / fx_rate() if cur.startswith(("XCG", "NAF", "ANG")) else amt
            events.append({"type": "amount", "what": subj or last_subj or "", "usd": round(usd, 2),
                           "text": mt.group(0).strip(), "source": source})
            hit = True
        for mt in PROGRESS_RE.finditer(s):
            events.append({"type": "progress", "what": _clean_subject(mt.group("what")),
                           "pct": float(mt.group("pct")), "text": mt.group(0).strip(), "source": source})
            hit = True
        if not hit and not DATE_RE.search(s) and len(s) > 3:
            unparsed.append(s)
    return events, unparsed


def parse_update_file(p: Path) -> tuple[list, list]:
    """Daily report (.md/.txt), invoice (.pdf/.xlsx/.csv). Returns (events, could-not-parse list)."""
    p = Path(p)
    suf = p.suffix.lower()
    if suf in (".md", ".txt"):
        ev, un = parse_update_text(p.read_text(errors="replace"), p.name)
        return ev, [f"{p.name}: '{u[:80]}'" for u in un]
    if suf == ".pdf":
        try:
            import pdfplumber
            with pdfplumber.open(str(p)) as pdf:
                text = "\n".join((pg.extract_text() or "") for pg in pdf.pages)
        except Exception as exc:
            return [], [f"{p.name}: PDF not readable ({type(exc).__name__})"]
        if not text.strip():
            return [], [f"{p.name}: scanned PDF without text layer - OCR not run; enter the amount in text"]
        ev = []
        m = re.search(r"(?:total|amount due|totaal|te betalen)[^\d\n]{0,25}(?P<cur>USD|XCG|NAf|ANG|\$)?\s*"
                      r"(?P<amt>[\d.,]+\d)", text, re.I)
        if m:
            amt = _num(m.group("amt")) or 0.0
            cur = (m.group("cur") or ("XCG" if re.search(r"\b(XCG|NAf|ANG)\b", text) else "USD")).upper()
            usd = amt / fx_rate() if cur.startswith(("XCG", "NAF", "ANG")) else amt
            desc = " ".join(text.split()[:60])
            ev.append({"type": "invoice", "what": desc, "usd": round(usd, 2), "text": m.group(0), "source": p.name})
        tev, _ = parse_update_text(text, p.name)
        ev += [e for e in tev if e["type"] != "data_date"]
        return ev, ([] if ev else [f"{p.name}: no total amount found"])
    if suf in (".xlsx", ".xlsm", ".csv"):
        try:
            lines, _ = read_cost_plan(p)
        except Exception as exc:
            return [], [f"{p.name}: not readable ({type(exc).__name__})"]
        ev = [{"type": "invoice", "what": ln["element"], "usd": ln["budget_usd"], "text": f"{ln['element']} "
               f"{ln['budget_usd']:,.2f}", "source": p.name} for ln in lines]
        return ev, ([] if ev else [f"{p.name}: no Description/Amount columns"])
    return [], [f"{p.name}: file type {suf or '?'} not parsed (photos: describe the update in text)"]


def _match_acts(what: str, acts: list[dict], building_levels: list[str]) -> list[dict]:
    cat = classify(what, ACT_CATS)
    cands = [a for a in acts if not a.get("hammock") and cat and a.get("category") == cat]
    if not cands:
        toks = set(re.findall(r"[a-z]{3,}", what.lower()))
        scored = [(len(toks & set(re.findall(r"[a-z]{3,}", a["name"].lower()))), a) for a in acts if not a.get("hammock")]
        best = max((s for s, _ in scored), default=0)
        cands = [a for s, a in scored if s == best and s > 0]
    lv = levels_in_text(what, building_levels)
    if lv:
        cands = [a for a in cands if set(levels_in_text(a["name"], building_levels)) & set(lv)] or cands
    return cands


def _match_lines(what: str, lines: list[dict]) -> list[dict]:
    cat = classify(what, COST_CATS)
    c = [ln for ln in lines if cat and ln.get("category") == cat]
    if c:
        return [max(c, key=lambda x: x["budget_usd"])]
    toks = set(re.findall(r"[a-z]{3,}", what.lower()))
    scored = [(len(toks & set(re.findall(r"[a-z]{3,}", ln["element"].lower()))), ln) for ln in lines]
    best = max((s for s, _ in scored), default=0)
    return [ln for s, ln in scored if s == best and s > 0][:1]


def update(project: Path, text: str | None = None, quiet: bool = False) -> dict:
    P = Path(project).resolve()
    out = P / OUT_DIR
    say = (lambda *a: None) if quiet else print
    data = json.loads((out / "5d_data.json").read_text())
    base = data["baseline"]
    upd = out / "updates"
    upd.mkdir(parents=True, exist_ok=True)
    log_p = upd / "_events.json"
    log = json.loads(log_p.read_text()) if log_p.exists() else {"stamp": DRAFT_STAMP, "entries": []}
    seen = {e["hash"] for e in log["entries"]}
    unparsed = []
    new_inputs = []
    if text:
        tp = Path(text)
        if len(text) < 500 and tp.exists():
            new_inputs.append(("file", tp))
        else:
            new_inputs.append(("text", text))
    for f in sorted(upd.iterdir()):
        if f.is_file() and not f.name.startswith(("_", ".")):
            new_inputs.append(("file", f))
    for kind, v in new_inputs:
        h = hashlib.sha256((v if kind == "text" else Path(v).read_bytes()) if kind == "text" and isinstance(v, bytes)
                           else (v.encode() if kind == "text" else Path(v).read_bytes())).hexdigest()
        if kind == "text":
            ev, un = parse_update_text(v, "chat update")
            un = [f"chat: '{u[:80]}'" for u in un]
        else:
            ev, un = parse_update_file(Path(v))
        unparsed += un
        if h not in seen:
            log["entries"].append({"hash": h, "source": "chat" if kind == "text" else Path(v).name,
                                   "added": dt.date.today().isoformat(), "events": ev})
            seen.add(h)
    log_p.write_text(json.dumps(log, indent=1))
    events = [e for ent in log["entries"] for e in ent["events"]]
    acts_b = base["activities"]
    lines_b = base["cost_lines"]
    building_levels = [lv["id"] for lv in data.get("levels", []) if lv["elevation_m"] > -0.3 or _level_num(lv["id"])]
    start = _d(base["start"])
    data_date = None
    for e in events:
        if e["type"] == "data_date":
            data_date = _d(e["date"])
    changes, assumptions = [], []
    if data_date is None:
        data_date = dt.date.today()
        assumptions.append(f"Data date not given - ASSUMED today {data_date}.")
    snet = {a["id"]: _d(a["snet"]) for a in acts_b if a.get("snet")}
    dur = {a["id"]: a["duration_d"] for a in acts_b}
    price = {}
    extra_amt = {}
    progress = {}
    for e in events:
        if e["type"] in ("delay", "extend", "progress"):
            m = _match_acts(e["what"], acts_b, building_levels)
            if not m:
                unparsed.append(f"{e['source']}: '{e['text']}' - no matching activity")
                continue
            if e["type"] == "progress":
                progress[m[0]["id"]] = e["pct"] / 100
                changes.append(f"{m[0]['id']} {m[0]['name']}: reported {e['pct']:g}% complete at {data_date}")
                continue
            tgt = next((a for a in m if _d(a["finish"]) >= data_date), m[0]) if len(m) > 1 else m[0]
            if e["type"] == "delay":
                nd = wd_add(_d(tgt["start"]), e["wd"])
                snet[tgt["id"]] = max(snet.get(tgt["id"]) or nd, nd)
                changes.append(f"{tgt['id']} {tgt['name']}: start no earlier than {nd} ({e['wd']} wd late) - "
                               f"'{e['text']}'")
            else:
                dur[tgt["id"]] = dur[tgt["id"]] + e["wd"]
                changes.append(f"{tgt['id']} {tgt['name']}: duration +{e['wd']} wd - '{e['text']}'")
        elif e["type"] in ("price", "amount"):
            m = _match_lines(e["what"], lines_b)
            if not m:
                unparsed.append(f"{e['source']}: '{e['text']}' - no matching cost line")
                continue
            if e["type"] == "price":
                price[m[0]["id"]] = price.get(m[0]["id"], 0.0) + e["pct"] / 100
                changes.append(f"{m[0]['id']} {m[0]['element']}: price {e['pct']:+g}% - '{e['text']}'")
            else:
                extra_amt[m[0]["id"]] = extra_amt.get(m[0]["id"], 0.0) + e["usd"]
                changes.append(f"{m[0]['id']} {m[0]['element']}: +{e['usd']:,.2f} USD - '{e['text']}'")
        elif e["type"] == "invoice":
            m = _match_lines(e["what"], lines_b)
            changes.append(f"Invoice {e['source']}: {e['usd']:,.2f} USD" + (f" -> {m[0]['id']} {m[0]['element']} "
                           "(recorded as actual; forecast unchanged)" if m else " - cost line not identified"))
            if not m:
                unparsed.append(f"{e['source']}: invoice of {e['usd']:,.2f} USD - cost line not identified")
    # ---- re-run CPM through the logic links
    real = [a for a in acts_b if not a.get("hammock")]
    cpm_in = [{"id": a["id"], "name": a["name"], "wbs": a["wbs"], "duration_d": dur[a["id"]],
               "preds": [(p, "FS", 0.0) for p in a["preds"]] + [tuple(x) for x in a.get("lags", []) if x[0] not in a["preds"]]}
              for a in real]
    run = run_cpm(cpm_in, start, snet)
    cur_acts = []
    for a in acts_b:
        c = dict(a)
        if not a.get("hammock"):
            r = run["rows"][a["id"]]
            c.update(start=r["start"].isoformat(), finish=r["finish"].isoformat(), duration_d=int(r["duration_d"]),
                     float_d=r["float_d"], critical=bool(r["critical"]))
            if snet.get(a["id"]) and not a.get("snet") or (a.get("snet") and snet.get(a["id"]) != _d(a["snet"])):
                c["snet"] = _iso(snet[a["id"]])
        cur_acts.append(c)
    byid = {a["id"]: a for a in cur_acts}
    p0 = min(_d(a["start"]) for a in cur_acts if not a.get("hammock"))
    p1 = max(_d(a["finish"]) for a in cur_acts if not a.get("hammock"))
    for a in cur_acts:
        if a.get("hammock"):
            f, l = a["span"]
            s = _d(byid[f]["start"]) if f else p0
            fi = _d(byid[l]["finish"]) if l else p1
            a.update(start=s.isoformat(), finish=fi.isoformat(), duration_d=wd_index(s, fi + dt.timedelta(days=1)))
    base_by = {a["id"]: a for a in acts_b}
    # ---- cost: price change + time-related extension
    cur_lines, cost_rows = [], []
    for ln in lines_b:
        b = ln["budget_usd"]
        pc = price.get(ln["id"], 0.0)
        oth = round(extra_amt.get(ln["id"], 0.0), 2)
        basis = ext_wd = 0
        if ln.get("time_related"):
            h = ln["activities"][0]["id"]
            basis = base_by[h]["duration_d"]
            ext_wd = max(0, byid[h]["duration_d"] - basis)
        rate_wd = b / basis if basis else 0.0
        ext = round(rate_wd * ext_wd, 2)
        cur = round(b + b * pc + oth + ext, 2)
        c = dict(ln)
        c["budget_usd"] = cur
        c["baseline_budget_usd"] = b
        cur_lines.append(c)
        cost_rows.append({"id": ln["id"], "element": ln["element"], "category": ln.get("category"), "baseline": b,
                          "pct": pc, "other": oth, "time_related": bool(ln.get("time_related")), "basis_wd": basis,
                          "ext_wd": ext_wd, "price_usd": round(b * pc, 2), "ext_usd": ext, "current": cur})
        if ext:
            changes.append(f"{ln['id']} {ln['element']}: time-related +{ext_wd} wd ({ext_wd / 5:g} wk) = "
                           f"+{ext:,.2f} USD")
    rows, per_line = cashflow(cur_lines, cur_acts)
    total = round(sum(c["budget_usd"] for c in cur_lines), 2)
    dates_c, dates_b = _parse_dates(cur_acts), _parse_dates(acts_b)
    ovr = {k: v for k, v in progress.items()}
    value_done = round(spend_at(cur_lines, dates_c, data_date, ovr), 2)
    planned = round(spend_at(lines_b, dates_b, data_date), 2)
    crit_b = {a["id"] for a in acts_b if a.get("critical")}
    crit_c = {a["id"] for a in cur_acts if a.get("critical")}
    current = {"activities": cur_acts, "cost_lines": cur_lines, "cashflow": rows,
               "completion": run["completion"].isoformat(), "total_usd": total, "start": base["start"],
               "critical_path": run["critical_path"], "peak_month": max(rows, key=lambda r: r["spend_usd"])["month"],
               "data_date": data_date.isoformat(), "value_done_usd": value_done, "planned_value_usd": planned,
               "changes": changes, "unparsed": unparsed, "assumptions": assumptions + [
                   "Progress at the data date assumed per the current programme unless a % complete was reported.",
                   "Delays modelled as start-no-earlier-than = baseline start + delay (working days); logic re-run "
                   "with engine/schedule.py CPM.",
                   "Time-related items (prelims, crane, hoist, scaffold) extended pro-rata to the extra working days "
                   "of their hammock."],
               "critical_added": sorted(crit_c - crit_b), "critical_removed": sorted(crit_b - crit_c)}
    data["current"] = current
    (out / "5d_data.json").write_text(json.dumps(data, indent=1, default=str))
    write_programme_xlsx(cur_acts, out / "current-programme.xlsx", f"Current programme at {data_date} (logic-driven)",
                         start, current["assumptions"] + changes, baseline=acts_b)
    write_current_cost_plan(cost_rows, out / "current-cost-plan.xlsx", data_date, current["assumptions"] + changes)
    write_cashflow_xlsx(current, per_line, out / "current-cash-flow.xlsx", _judgement(), current["assumptions"],
                        baseline=base, title=f"Current cash flow at {data_date} (value earned) vs baseline")
    gres = run["calc"]
    gres.outputs = {**gres.outputs, "activities": [r for r in gres.outputs["activities"] if not r["id"].startswith("_")]}
    _schedule.gantt_png(gres, out / "current-gantt.png")
    # ---- chat summary
    bc, cc = _d(base["completion"]), run["completion"]
    say(DRAFT_STAMP)
    say(f"Update {P.name} at data date {data_date}:")
    say(f"  completion  baseline {bc}  current {cc}  ({(cc - bc).days:+d} calendar days, "
        f"{wd_index(bc, cc) if cc >= bc else -wd_index(cc, bc):+d} wd)")
    say(f"  total cost  baseline {base['total_usd']:,.2f}  current {total:,.2f} USD  ({total - base['total_usd']:+,.2f}; "
        f"{(total - base['total_usd']) * fx_rate():+,.2f} XCG)")
    say(f"  value done to date {value_done:,.2f} vs plan {planned:,.2f} USD ({value_done - planned:+,.2f})")
    ca, cr = current["critical_added"], current["critical_removed"]
    say(f"  critical path: now critical {len(ca)} ({', '.join(ca[:8]) or '-'}{' ...' if len(ca) > 8 else ''}); "
        f"no longer critical {len(cr)} ({', '.join(cr[:8]) or '-'}{' ...' if len(cr) > 8 else ''})")
    say(f"  current critical path: {' -> '.join(run['critical_path'][:14])}{' ...' if len(run['critical_path']) > 14 else ''}")
    for c in changes:
        say(f"  * {c}")
    if unparsed:
        say("Could not parse (please clarify):")
        for u in unparsed[:10]:
            say(f"  ? {u}")
    say(f"Outputs: current-programme.xlsx, current-cost-plan.xlsx, current-cash-flow.xlsx in {out}")
    return data


def write_current_cost_plan(rows: list[dict], path: Path, data_date: dt.date, assumptions: list) -> Path:
    """Current cost plan with LIVE formulas: price change, other change, time-related extension."""
    from openpyxl.styles import Font
    wb = _wb()
    hdr = ["Ref", "Element", "Category", "Baseline budget USD", "Price change %", "Price change USD",
           "Other change USD", "Time-related (Y/N)", "Basis duration (wd)", "Rate per wd USD", "Extra wd",
           "Extra weeks", "Time-related extension USD", "Current budget USD", "Current budget XCG"]
    ws = _sheet(wb, "Current cost plan", hdr, [], {"A": 7, "B": 44, "C": 14, "D": 16, "E": 12, "F": 15, "G": 14,
                                                   "H": 10, "I": 11, "J": 14, "K": 9, "L": 9, "M": 18, "N": 18, "O": 18},
                f"Current cost plan at {data_date} - live formulas (edit yellow cells)")
    ws["G2"] = "USD->XCG"
    ws["H2"] = fx_rate()
    from openpyxl.styles import PatternFill
    yellow = PatternFill("solid", fgColor="FFF2B3")
    for i, r in enumerate(rows, start=5):
        ws.cell(row=i, column=1, value=r["id"])
        ws.cell(row=i, column=2, value=r["element"])
        ws.cell(row=i, column=3, value=r["category"])
        ws.cell(row=i, column=4, value=r["baseline"]).number_format = "#,##0.00"
        c = ws.cell(row=i, column=5, value=r["pct"])
        c.number_format = "0.0%"
        c.fill = yellow
        ws.cell(row=i, column=6, value=f"=D{i}*E{i}").number_format = "#,##0.00"
        ws.cell(row=i, column=7, value=r["other"]).fill = yellow
        ws.cell(row=i, column=8, value="Y" if r["time_related"] else "N")
        ws.cell(row=i, column=9, value=r["basis_wd"])
        ws.cell(row=i, column=10, value=f"=IF(I{i}>0,D{i}/I{i},0)").number_format = "#,##0.00"
        c = ws.cell(row=i, column=11, value=r["ext_wd"])
        c.fill = yellow
        ws.cell(row=i, column=12, value=f"=K{i}/5")
        ws.cell(row=i, column=13, value=f'=IF(H{i}="Y",J{i}*K{i},0)').number_format = "#,##0.00"
        ws.cell(row=i, column=14, value=f"=D{i}+F{i}+G{i}+M{i}").number_format = "#,##0.00"
        ws.cell(row=i, column=15, value=f"=N{i}*$H$2").number_format = "#,##0.00"
    last = 4 + len(rows)
    t = last + 2
    ws.cell(row=t, column=2, value="TOTAL").font = Font(bold=True)
    for col in ("D", "F", "G", "M", "N", "O"):
        ws[f"{col}{t}"] = f"=SUM({col}5:{col}{last})"
        ws[f"{col}{t}"].number_format = "#,##0.00"
        ws[f"{col}{t}"].font = Font(bold=True)
    ws.cell(row=t + 1, column=2, value="Python check: current total USD")
    ws.cell(row=t + 1, column=14, value=round(sum(r["current"] for r in rows), 2)).number_format = "#,##0.00"
    _assumption_sheet(wb, assumptions)
    wb.save(path)
    return path


# ------------------------------------------------------------------ developer view
def irr(cfs) -> float | None:
    """Per-period IRR (numpy): bisection on NPV, np.roots fallback. irr([-100, 110]) = 0.10."""
    c = np.asarray(cfs, dtype=float)
    if not (c < 0).any() or not (c > 0).any():
        return None
    t = np.arange(len(c))

    def npv(r):
        return float(np.sum(c / (1.0 + r) ** t))
    lo, hi = -0.99, 1.0
    flo, fhi = npv(lo), npv(hi)
    while flo * fhi > 0 and hi < 1e4:
        hi *= 2
        fhi = npv(hi)
    if flo * fhi > 0:
        roots = np.roots(c[::-1])
        rs = [1 / x.real - 1 for x in roots if abs(x.imag) < 1e-9 and x.real > 0]
        return min(rs, key=abs) if rs else None
    for _ in range(300):
        mid = (lo + hi) / 2
        fm = npv(mid)
        if abs(fm) < 1e-10:
            break
        if flo * fm < 0:
            hi, fhi = mid, fm
        else:
            lo, flo = mid, fm
    return (lo + hi) / 2


def _add_months(ym: str, k: int) -> str:
    y, m = int(ym[:4]), int(ym[5:7])
    n = y * 12 + m - 1 + k
    return f"{n // 12:04d}-{n % 12 + 1:02d}"


def developer(project: Path, dev: dict, quiet: bool = False) -> dict:
    P = Path(project).resolve()
    out = P / OUT_DIR
    say = (lambda *a: None) if quiet else print
    data = json.loads((out / "5d_data.json").read_text())
    block = data["current"] or data["baseline"]
    rate = fx_rate()
    req = []

    def need(v, name):
        if v is None:
            req.append(name)
            return 0.0
        return float(v)
    land = need(dev.get("land_usd"), "land_usd (land price)")
    soft_pct = need(dev.get("soft_cost_pct"), "soft_cost_pct (% of hard cost)")
    cont_pct = need(dev.get("contingency_pct"), "contingency_pct (developer contingency, % of hard+soft)")
    fin = dev.get("finance") or {}
    fin_rate = need(fin.get("rate_pct"), "finance.rate_pct (annual interest)")
    ltc = need(fin.get("ltc_pct"), "finance.ltc_pct (loan-to-cost %)")
    fee_pct = float(fin.get("arrangement_fee_pct") or 0.0)
    cf = block["cashflow"]
    m0 = _add_months(cf[0]["month"], -1)
    comp_m = block["completion"][:7]
    sales, rental = dev.get("sales") or {}, dev.get("rental") or {}
    income: dict = {}
    if sales:
        gdv = float(sales.get("total_usd") or (float(sales.get("units", 0)) * float(sales.get("price_per_unit_usd", 0))))
        start_k = int(sales.get("months_after_completion", 1))
        n_abs = max(1, int(sales.get("absorption_months", 1)))
        pre = float(sales.get("presales_deposit_pct", 0.0)) / 100
        if pre:
            income[comp_m] = income.get(comp_m, 0.0) + gdv * pre
        for k in range(n_abs):
            mk = _add_months(comp_m, start_k + k)
            income[mk] = income.get(mk, 0.0) + gdv * (1 - pre) / n_abs
    if rental:
        rent, cap = rental.get("annual_net_rent_usd"), rental.get("exit_cap_rate_pct")
        if rent and cap:
            mk = _add_months(comp_m, int(rental.get("sale_months_after_completion", 12)))
            income[mk] = income.get(mk, 0.0) + float(rent) / (float(cap) / 100)
            for k in range(1, int(rental.get("sale_months_after_completion", 12)) + 1):
                mr = _add_months(comp_m, k)
                income[mr] = income.get(mr, 0.0) + float(rent) / 12
        else:
            req.append("rental.annual_net_rent_usd and rental.exit_cap_rate_pct")
    if not sales and not rental:
        req.append("sales (units x price_per_unit_usd, absorption) or rental (rent, exit cap rate) for income/profit")
    months = [m0] + [r["month"] for r in cf]
    last_m = max([months[-1]] + list(income))
    k = 1
    while months[-1] < last_m:
        months.append(_add_months(cf[-1]["month"], k))
        k += 1
    hard = {r["month"]: r["spend_usd"] for r in cf}
    rows, bal, eq_used, interest_tot, fee, draws, cum_d = [], 0.0, 0.0, 0.0, 0.0, [], 0.0
    land_m = dev.get("land_month") or m0
    soft_t = sum(hard.values()) * soft_pct / 100
    cost_ex = land + soft_t + sum(hard.values()) + (sum(hard.values()) + soft_t) * cont_pct / 100
    eq_cap = (1 - ltc / 100) * cost_ex
    facility = ltc / 100 * cost_ex
    unlev = []
    for m in months:
        h = hard.get(m, 0.0)
        s = h * soft_pct / 100
        c = (h + s) * cont_pct / 100
        ld = land if m == land_m else 0.0
        need_m = ld + h + s + c
        interest = bal * fin_rate / 100 / 12
        bal += interest
        interest_tot += interest
        eq = min(need_m, max(eq_cap - eq_used, 0.0))
        eq_used += eq
        draw = need_m - eq
        if draw > 0 and fee == 0.0 and fee_pct:
            fee = facility * fee_pct / 100
            bal += fee
        bal += draw
        inc = income.get(m, 0.0)
        repay = min(bal, inc)
        bal -= repay
        if draw > 0:
            cum_d += draw
            draws.append({"month": m, "amount_usd": round(draw, 2), "cum_usd": round(cum_d, 2)})
        unlev.append(inc - need_m)
        rows.append([m, ld, h, s, c, interest, eq, draw, bal, inc, inc - need_m - interest])
    finance = interest_tot + fee
    hard_t = sum(hard.values())
    cont_t = (hard_t + soft_t) * cont_pct / 100
    tdc = land + hard_t + soft_t + cont_t + finance
    inc_t = sum(income.values())
    profit = inc_t - tdc if inc_t else None
    irr_m = irr(unlev) if inc_t else None
    irr_a = ((1 + irr_m) ** 12 - 1) * 100 if irr_m is not None else None
    spent = None
    if data["current"] and data["current"].get("data_date"):
        dd = data["current"]["data_date"][:7]
        spent = sum(r[1] + r[2] + r[3] + r[4] + r[5] for r in rows if r[0] <= dd) + (fee if any(
            d["month"] <= dd for d in draws) else 0.0)
    ctc = tdc - (spent or 0.0)
    devb = {"land_usd": round(land, 2), "hard_usd": round(hard_t, 2), "soft_usd": round(soft_t, 2),
            "finance_usd": round(finance, 2), "contingency_usd": round(cont_t, 2), "tdc_usd": round(tdc, 2),
            "cost_to_complete_usd": round(ctc, 2), "draws": draws,
            "income": [{"month": m, "amount_usd": round(v, 2)} for m, v in sorted(income.items())],
            "profit_usd": round(profit, 2) if profit is not None else None,
            "margin_pct": round(profit / inc_t * 100, 2) if profit is not None and inc_t else None,
            "profit_on_cost_pct": round(profit / tdc * 100, 2) if profit is not None and tdc else None,
            "irr_pct": round(irr_a, 2) if irr_a is not None else None, "label": DEV_LABEL,
            "xcg": {"rate": rate, "tdc": round(tdc * rate, 2), "cost_to_complete": round(ctc * rate, 2),
                    "profit": round(profit * rate, 2) if profit is not None else None,
                    "land": round(land * rate, 2), "hard": round(hard_t * rate, 2), "soft": round(soft_t * rate, 2),
                    "finance": round(finance * rate, 2), "contingency": round(cont_t * rate, 2)},
            "basis": "current" if data["current"] else "baseline", "required_inputs": req,
            "assumptions": [
                "Hard cost = 5D cash flow (value earned) of the " + ("current" if data["current"] else "baseline") +
                " programme; soft costs and developer contingency spread pro-rata to hard cost.",
                f"Land paid in {land_m}; equity first ({100 - ltc:g}% of cost excl. finance), then bank draws; "
                f"interest {fin_rate:g}% p.a. monthly on the opening balance, rolled up; arrangement fee {fee_pct:g}% "
                "of facility at first draw; loan repaid from income first.",
                "IRR = unlevered project IRR on monthly net cash flow (finance excluded), annualised (1+r)^12-1.",
                "Margin = profit / gross income; profit on cost = profit / TDC. Taxes, sales fees, VAT/OB not "
                "included unless entered as soft cost.", DEV_LABEL]}
    data["developer"] = devb
    (out / "5d_data.json").write_text(json.dumps(data, indent=1, default=str))
    wb = _wb()
    summ = [["Land", land, land * rate], ["Hard cost (construction)", hard_t, hard_t * rate],
            ["Soft costs", soft_t, soft_t * rate], ["Developer contingency", cont_t, cont_t * rate],
            ["Finance (interest + fee)", finance, finance * rate], ["Total development cost (TDC)", tdc, tdc * rate],
            ["Cost to complete", ctc, ctc * rate], ["Income (sales / exit)", inc_t, inc_t * rate],
            ["Profit", profit, (profit or 0) * rate], ["Margin on income %", devb["margin_pct"], None],
            ["Profit on cost %", devb["profit_on_cost_pct"], None], ["IRR (unlevered, annual) %", devb["irr_pct"], None]]
    _sheet(wb, "Summary", ["Item", "USD", "XCG"], summ, {"A": 34, "B": 18, "C": 18}, f"Developer view - {DEV_LABEL}",
           money_cols=(2, 3))
    _sheet(wb, "Monthly", ["Month", "Land", "Hard", "Soft", "Contingency", "Interest", "Equity", "Bank draw",
                           "Loan balance", "Income", "Net cash flow"], [[r[0]] + [round(v, 2) for v in r[1:]] for r in rows],
           {"A": 10}, "Monthly developer cash flow (USD)", money_cols=tuple(range(2, 12)))
    _assumption_sheet(wb, devb["assumptions"], req)
    wb.save(out / "03-developer.xlsx")
    say(DRAFT_STAMP)
    say(f"Developer view ({DEV_LABEL}) - {P.name}, {devb['basis']} programme:")
    say(f"  TDC {tdc:,.0f} USD ({tdc * rate:,.0f} XCG) = land {land:,.0f} + hard {hard_t:,.0f} + soft {soft_t:,.0f} + "
        f"contingency {cont_t:,.0f} + finance {finance:,.0f}")
    say(f"  cost to complete {ctc:,.0f} USD; peak bank balance {max((r[8] for r in rows), default=0):,.0f} USD")
    if profit is not None:
        say(f"  income {inc_t:,.0f}; profit {profit:,.0f} USD ({profit * rate:,.0f} XCG); margin "
            f"{devb['margin_pct']}%; IRR {devb['irr_pct']}%")
    for r in req:
        say(f"  ? required input: {r}")
    return devb


# ------------------------------------------------------------------ demo / sample project
DEMO_UPDATE = "It's now 30 June 2027. The roof steel arrived three weeks late and its price went up 10%."
DEMO_DEV = {"land_usd": 1200000, "soft_cost_pct": 12, "contingency_pct": 5,
            "finance": {"rate_pct": 8.0, "ltc_pct": 65, "arrangement_fee_pct": 1.0},
            "sales": {"units": 24, "price_per_unit_usd": 285000, "months_after_completion": 1, "absorption_months": 6,
                      "presales_deposit_pct": 0},
            "notes": "DEMO developer inputs - not a real deal."}
DEMO_START = dt.date(2026, 10, 19)


def demo_elements(bps: list[dict], site: dict) -> list[dict]:
    """6-storey RC block 24 x 15 m from the route-mep sample plans: foundations, frame, slabs, cores, stairs,
    facade + windows, partitions, roof + roof steel, own external works, substation and bin store."""
    E = []

    def add(eid, cls, kind, level, mn, mx, material, category=None, trade=None):
        E.append({"id": eid, "ifc_class": cls, "kind": kind, "level": level, "min": [round(v, 3) for v in mn],
                  "max": [round(v, 3) for v in mx], "material": material, "category": category, "trade": trade})
    lv = {b["levels"][0]["id"]: float(b["levels"][0]["elevation_m"]) for b in bps}
    ftf = float(bps[0]["levels"][0]["height_m"])
    W, D = 24.0, 15.0
    top = max(lv.values()) + ftf
    xs, ys = [0.2, 4.75, 9.5, 14.5, 19.25, 23.8], [0.2, 6.6, 8.4, 14.8]
    raft = (9.3, -0.2, 14.7, 6.8)
    k = 0
    for x in xs:
        for y in ys:
            if raft[0] <= x <= raft[2] and raft[1] <= y <= raft[3]:
                continue
            k += 1
            add(f"E-FDN-PAD{k:02d}", "IfcFooting", "foundation", "FDN", [x - 0.9, y - 0.9, -1.4], [x + 0.9, y + 0.9, -0.8],
                "concrete")
    add("E-FDN-RAFT", "IfcFooting", "foundation", "FDN", [raft[0], raft[1], -1.4], [raft[2], raft[3], -0.6], "concrete")
    add("E-L1-SLAB", "IfcSlab", "slab", "L1", [0, 0, -0.2], [W, D, 0.0], "concrete")
    for bp in bps:
        lid = bp["levels"][0]["id"]
        e0 = lv[lid]
        if e0 > 0:
            add(f"E-{lid}-SLAB", "IfcSlab", "slab", lid, [0, 0, e0 - 0.2], [W, D, e0], "concrete")
        ci = 0
        for x in xs:
            for y in ys:
                ci += 1
                add(f"E-{lid}-COL{ci:02d}", "IfcColumn", "column", lid, [x - 0.2, y - 0.2, e0], [x + 0.2, y + 0.2, e0 + ftf - 0.2],
                    "concrete")
        for w in bp["walls"]:
            tag = w["id"].split("-", 1)[1]
            mn, mx = _bim.segment_box(w["start_m"], w["end_m"], 0.0, w["thickness_mm"] / 1000.0, 0.0)
            if tag.startswith("EXT"):
                add(f"E-{lid}-FAC-{tag[4:]}", "IfcWall", "facade", lid, mn[:2] + [e0], mx[:2] + [e0 + ftf], "render")
            elif re.match(r"(CORE|STAIR|ELEV)", tag):
                add(f"E-{lid}-CORE-{tag}", "IfcWall", "core", lid, mn[:2] + [e0], mx[:2] + [e0 + ftf - 0.2], "concrete")
            else:
                add(f"E-{lid}-WALL-{tag}", "IfcWall", "wall", lid, mn[:2] + [e0], mx[:2] + [e0 + ftf - 0.2], "render")
        walls = {w["id"]: w for w in bp["walls"]}
        for o in bp["openings"]:
            if o["type"] == "window" and o["wall_id"] in walls:
                mn, mx = _opening_box(walls[o["wall_id"]], o, e0)
                add(f"E-{lid}-WIN-{o['id'].split('-', 1)[1]}", "IfcWindow", "window", lid, mn, mx, "glass")
        st = next(r for r in bp["rooms"] if r.get("type") == "stair")
        sx = [p[0] for p in st["polygon_m"]]
        sy = [p[1] for p in st["polygon_m"]]
        add(f"E-{lid}-STAIR", "IfcStair", "stair", lid, [min(sx) + 0.2, min(sy) + 1.2, e0],
            [(min(sx) + max(sx)) / 2, max(sy) - 1.2, e0 + ftf / 2], "concrete")
    add("E-RF-SLAB", "IfcSlab", "slab", "RF", [0, 0, top - 0.2], [W, D, top], "concrete")
    add("E-RF-ROOF", "IfcCovering", "roof", "RF", [0, 0, top], [W, D, top + 0.15], "concrete")
    for tag, mn, mx in (("S", [0, 0, top], [W, 0.2, top + 1.1]), ("N", [0, D - 0.2, top], [W, D, top + 1.1]),
                        ("W", [0, 0, top], [0.2, D, top + 1.1]), ("E", [W - 0.2, 0, top], [W, D, top + 1.1])):
        add(f"E-RF-PARAPET-{tag}", "IfcWall", "roof", "RF", mn, mx, "render")
    z0, z1 = top + 0.15, top + 2.6
    px, py = [4.0, 9.33, 14.67, 20.0], [3.0, 12.0]
    n = 0
    for x in px:
        for y in py:
            n += 1
            add(f"E-RF-STL-POST{n}", "IfcColumn", "column", "RF", [x - 0.1, y - 0.1, z0], [x + 0.1, y + 0.1, z1 - 0.25],
                "steel", "roof_steel", "roof")
    for i, y in enumerate(py):
        add(f"E-RF-STL-BMX{i + 1}", "IfcBeam", "beam", "RF", [4.0, y - 0.1, z1 - 0.25], [20.0, y + 0.1, z1], "steel",
            "roof_steel", "roof")
    for i, x in enumerate(px):
        add(f"E-RF-STL-BMY{i + 1}", "IfcBeam", "beam", "RF", [x - 0.1, 3.0, z1 - 0.25], [x + 0.1, 12.0, z1], "steel",
            "roof_steel", "roof")
    for i in range(7):
        y = 3.0 + i * 1.5
        add(f"E-RF-STL-PUR{i + 1}", "IfcMember", "beam", "RF", [4.0, y - 0.06, z1], [20.0, y + 0.06, z1 + 0.15], "steel",
            "roof_steel", "roof")
    pp = site["plot_polygon_m"]
    X0, Y0 = min(p[0] for p in pp), min(p[1] for p in pp)
    X1, Y1 = max(p[0] for p in pp), max(p[1] for p in pp)
    ext = [("PATH-S", [-1.5, -1.5], [W + 1.5, 0.0], "paving", "external_works"),
           ("PATH-N", [-1.5, D], [W + 1.5, D + 1.5], "paving", "external_works"),
           ("PATH-W", [-1.5, 0.0], [0.0, D], "paving", "external_works"),
           ("PATH-E", [W, 0.0], [W + 1.5, D], "paving", "external_works"),
           ("FORECOURT", [10.0, Y0], [X1, -1.5], "paving", "external_works"),
           ("PARKING", [X0, Y0], [10.0, -1.5], "asphalt", "external_works"),
           ("GARDEN-N", [X0, D + 1.5], [X1, Y1], "grass", "landscaping"),
           ("GARDEN-W", [X0, -1.5], [-1.5, D + 1.5], "grass", "landscaping"),
           ("GARDEN-E", [W + 1.5, -1.5], [X1, D + 1.5], "grass", "landscaping")]
    for tag, (a0, b0), (a1, b1), mat, cat in ext:
        add(f"E-EXT-{tag}", "IfcBuildingElementProxy", "site", "L1", [a0, b0, -0.15], [a1, b1, -0.02], mat, cat,
            "external")
    for tag, mn, mx in (("E", [X1 - 0.2, Y0, 0], [X1, Y1, 1.5]), ("N", [X0, Y1 - 0.2, 0], [X1, Y1, 1.5]),
                        ("W", [X0, Y0, 0], [X0 + 0.2, Y1, 1.5])):
        add(f"E-EXT-WALL-{tag}", "IfcBuildingElementProxy", "site", "L1", mn, mx, "render", "external_works", "external")
    add("E-EXT-SUBSTATION", "IfcBuildingElementProxy", "site", "L1", [X1 - 5, Y1 - 4.5, 0], [X1 - 2, Y1 - 2.0, 2.6],
        "concrete", "other:substation", "external")
    add("E-EXT-BINSTORE", "IfcBuildingElementProxy", "site", "L1", [X0 + 2, Y1 - 4.5, 0], [X0 + 5, Y1 - 2.0, 2.2],
        "render", "other:bin_store", "external")
    return E


def write_demo_ifc(els: list[dict], levels: list[dict], path: Path, project: str) -> Path:
    import ifcopenshell.api as api
    bim_els = [{"id": e["id"], "ifc_class": e["ifc_class"], "kind": "structure", "system": "", "size_mm": None,
                "min_m": e["min"], "max_m": e["max"]} for e in els]
    f = _bim.build_ifc(bim_els, project, [{"name": lv["id"], "elevation_m": lv["elevation_m"]} for lv in levels],
                       ["DEMO model generated by engine/fived.py sample - schematic boxes, not a design."], path)
    byname = {p.Name: p for p in f.by_type("IfcElement")}
    for e in els:
        p = byname[e["id"]]
        p.ObjectType = e["kind"]
        ps = api.run("pset.add_pset", f, product=p, name="Toolkit_5D")
        props = {"kind": e["kind"], "material": e["material"]}
        if e.get("category"):
            props["category"] = e["category"]
        if e.get("trade"):
            props["trade"] = e["trade"]
        api.run("pset.edit_pset", f, pset=ps, properties=props)
    f.write(str(path))
    return path


def _title(project, sheet, title):
    return [f"{sheet}  {title}", f"Project: {project} (DEMO)", DRAFT_STAMP]


def write_plan_drawing(bp: dict, cols: list, stem: Path, project: str) -> list[Path]:
    import ezdxf
    import matplotlib
    matplotlib.use("Agg")
    matplotlib.rcParams["pdf.fonttype"] = 42
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle
    lid = bp["levels"][0]["id"]
    sheet = bp["walls"][0]["source_sheet"]
    title = f"Level {lid} plan"
    doc = ezdxf.new("R2010")
    for name, c in (("WALLS", 7), ("WINDOWS", 5), ("DOORS", 3), ("TEXT", 2), ("COLUMNS", 1), ("TITLE", 7)):
        doc.layers.add(name, color=c)
    msp = doc.modelspace()
    fig, ax = plt.subplots(figsize=(16.5, 11.7))
    for w in bp["walls"]:
        mn, mx = _bim.segment_box(w["start_m"], w["end_m"], 0, w["thickness_mm"] / 1000, 0)
        pts = [(mn[0], mn[1]), (mx[0], mn[1]), (mx[0], mx[1]), (mn[0], mx[1])]
        msp.add_lwpolyline(pts, close=True, dxfattribs={"layer": "WALLS"})
        ax.add_patch(Rectangle((mn[0], mn[1]), mx[0] - mn[0], mx[1] - mn[1], color="#333333"))
    walls = {w["id"]: w for w in bp["walls"]}
    for o in bp["openings"]:
        w = walls.get(o["wall_id"])
        if not w:
            continue
        cx, cy = o["at_m"]
        h = o["width_m"] / 2
        horiz = abs(w["start_m"][1] - w["end_m"][1]) < 1e-6
        a, b = ((cx - h, cy), (cx + h, cy)) if horiz else ((cx, cy - h), (cx, cy + h))
        layer = "WINDOWS" if o["type"] == "window" else "DOORS"
        msp.add_line(a, b, dxfattribs={"layer": layer})
        ax.plot([a[0], b[0]], [a[1], b[1]], color="#1f77b4" if layer == "WINDOWS" else "#2ca02c", lw=4)
    for r in bp["rooms"]:
        xs = [p[0] for p in r["polygon_m"]]
        ys = [p[1] for p in r["polygon_m"]]
        cx, cy = sum(xs) / len(xs), sum(ys) / len(ys)
        msp.add_text(r["name"], dxfattribs={"height": 0.25, "layer": "TEXT"}).set_placement((cx, cy))
        ax.text(cx, cy, r["name"], fontsize=7, ha="center", va="center")
    for (x, y) in cols:
        msp.add_lwpolyline([(x - .2, y - .2), (x + .2, y - .2), (x + .2, y + .2), (x - .2, y + .2)], close=True,
                           dxfattribs={"layer": "COLUMNS"})
        ax.add_patch(Rectangle((x - .2, y - .2), .4, .4, color="#c0392b"))
    tb = _title(project, sheet, title) + ["Overall 24.0 m x 15.0 m; floor-to-floor 3.2 m"]
    for i, t in enumerate(tb):
        msp.add_text(t, dxfattribs={"height": 0.35, "layer": "TITLE"}).set_placement((0, -3 - 0.6 * i))
    ax.set_aspect("equal")
    ax.set_xlim(-3, 27)
    ax.set_ylim(-6, 17)
    ax.set_title(f"{sheet} - {title} - {project}")
    fig.text(0.02, 0.02, "  |  ".join(tb), fontsize=8, color="red")
    dxf, pdf = stem.with_suffix(".dxf"), stem.with_suffix(".pdf")
    doc.saveas(str(dxf))
    fig.savefig(pdf)
    plt.close(fig)
    return [dxf, pdf]


def write_elevations(els: list[dict], stem: Path, project: str) -> list[Path]:
    import ezdxf
    import matplotlib
    matplotlib.use("Agg")
    matplotlib.rcParams["pdf.fonttype"] = 42
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    fig, axs = plt.subplots(2, 2, figsize=(16.5, 11.7))
    views = [("South", 1, lambda e: e["min"][1] < 0.3, 0), ("North", 1, lambda e: e["max"][1] > 14.7, 1),
             ("West", 0, lambda e: e["min"][0] < 0.3, 2), ("East", 0, lambda e: e["max"][0] > 23.7, 3)]
    for (name, axis_fixed, sel, k), ax in zip(views, axs.flat):
        h = 0 if axis_fixed == 1 else 1
        ox = k * 32.0
        for e in els:
            if e["kind"] not in ("facade", "window", "roof", "column", "beam") or e["min"][2] < -0.5:
                continue
            if e["kind"] in ("facade", "window") and not sel(e):
                continue
            if e["kind"] in ("column", "beam") and e["material"] != "steel":
                continue
            a0, a1 = e["min"][h], e["max"][h]
            z0, z1 = e["min"][2], e["max"][2]
            col = {"window": "#1f77b4", "facade": "#d9cbb0", "roof": "#777777"}.get(e["kind"], "#4f5b66")
            ax.add_patch(Rectangle((a0, z0), a1 - a0, z1 - z0, facecolor=col, edgecolor="#333", lw=0.3))
            msp.add_lwpolyline([(ox + a0, z0), (ox + a1, z0), (ox + a1, z1), (ox + a0, z1)], close=True)
        for i in range(7):
            z = 3.2 * i
            lbl = f"L{i + 1} +{z:.3f}" if i < 6 else f"RF +{z:.3f}"
            ax.axhline(z, color="#999", lw=0.4, ls="--")
            ax.text(-2.5, z + 0.1, lbl, fontsize=6)
            msp.add_text(lbl, dxfattribs={"height": 0.3}).set_placement((ox - 3, z))
        ax.set_title(f"{name} elevation")
        ax.set_aspect("equal")
        ax.set_xlim(-3, 27 if h == 0 else 18)
        ax.set_ylim(-1, 23)
        msp.add_text(f"{name} elevation", dxfattribs={"height": 0.5}).set_placement((ox, -2))
    tb = _title(project, "A-201", "Elevations (all levels)")
    for i, t in enumerate(tb):
        msp.add_text(t, dxfattribs={"height": 0.4}).set_placement((0, -4 - 0.7 * i))
    fig.text(0.02, 0.01, "  |  ".join(tb), fontsize=8, color="red")
    fig.suptitle(f"A-201 - Elevations - {project}")
    dxf, pdf = stem.with_suffix(".dxf"), stem.with_suffix(".pdf")
    doc.saveas(str(dxf))
    fig.savefig(pdf)
    plt.close(fig)
    return [dxf, pdf]


def write_site_plan(els: list[dict], site: dict, stem: Path, project: str) -> list[Path]:
    import ezdxf
    import matplotlib
    matplotlib.use("Agg")
    matplotlib.rcParams["pdf.fonttype"] = 42
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    fig, ax = plt.subplots(figsize=(16.5, 11.7))
    pp = site["plot_polygon_m"]
    msp.add_lwpolyline([tuple(p) for p in pp], close=True, dxfattribs={"layer": "PLOT"})
    ax.add_patch(plt.Polygon(pp, fill=False, ec="red", lw=1.5, ls="-."))
    colours = {"paving": "#c8c1b3", "asphalt": "#555555", "grass": "#9cc27e", "render": "#d9cbb0", "concrete": "#999"}
    for e in els:
        if e["kind"] == "site":
            (a0, b0), (a1, b1) = e["min"][:2], e["max"][:2]
            ax.add_patch(Rectangle((a0, b0), a1 - a0, b1 - b0, color=colours.get(e["material"], "#ccc"), alpha=0.8))
            msp.add_lwpolyline([(a0, b0), (a1, b0), (a1, b1), (a0, b1)], close=True, dxfattribs={"layer": "SITE"})
            if e["id"].endswith(("SUBSTATION", "BINSTORE", "PARKING", "FORECOURT")):
                ax.text((a0 + a1) / 2, (b0 + b1) / 2, e["id"].replace("E-EXT-", ""), fontsize=8, ha="center")
                msp.add_text(e["id"].replace("E-EXT-", ""), dxfattribs={"height": 0.4}).set_placement(((a0 + a1) / 2, (b0 + b1) / 2))
    ax.add_patch(Rectangle((0, 0), 24, 15, color="#444"))
    ax.text(12, 7.5, "6-storey apartment block\n24 apartments", color="white", ha="center", va="center")
    msp.add_lwpolyline([(0, 0), (24, 0), (24, 15), (0, 15)], close=True, dxfattribs={"layer": "BUILDING"})
    x0, y0 = min(p[0] for p in pp), min(p[1] for p in pp)
    ax.text((x0 + 32) / 2, y0 - 7, "STREET (front)", ha="center")
    ax.text(x0 - 7, 7, "SIDE STREET", rotation=90, va="center")
    ax.annotate("N", xy=(36, 22), xytext=(36, 18), arrowprops={"arrowstyle": "->"}, ha="center")
    msp.add_text("STREET (front)", dxfattribs={"height": 0.6}).set_placement((x0 + 10, y0 - 7))
    tb = _title(project, "A-100", "Site plan") + ["DEMO site - not a survey; streets and neighbours indicative"]
    for i, t in enumerate(tb):
        msp.add_text(t, dxfattribs={"height": 0.5}).set_placement((x0, y0 - 12 - 0.8 * i))
    ax.set_aspect("equal")
    ax.set_xlim(x0 - 14, 40)
    ax.set_ylim(y0 - 14, 30)
    ax.set_title(f"A-100 - Site plan - {project}")
    fig.text(0.02, 0.02, "  |  ".join(tb), fontsize=8, color="red")
    dxf, pdf = stem.with_suffix(".dxf"), stem.with_suffix(".pdf")
    doc.saveas(str(dxf))
    fig.savefig(pdf)
    plt.close(fig)
    return [dxf, pdf]


def sample(out: Path, mep: bool = True, run: bool = True, force: bool = False, quiet: bool = False) -> dict:
    """Create the demo 5D project from projects/_TEMPLATE, then (optionally) build + update + developer."""
    from engine import route_mep
    out = Path(out).resolve()
    say = (lambda *a: None) if quiet else print
    if out.exists() and any(out.iterdir()):
        py = out / "project.yaml"
        if not force:
            raise SystemExit(f"{out} exists - use --force to regenerate the demo")
        if not (py.exists() and "demo: true" in py.read_text()):
            raise SystemExit(f"{out} is not a demo project (project.yaml demo: true) - refusing to overwrite")
        shutil.rmtree(out)
    shutil.copytree(ROOT / "projects" / "_TEMPLATE", out)
    slug = out.name
    (out / "project.yaml").write_text(
        f"name: {slug}\ndemo: true\nstatus: DEMO - synthetic 5D example, not a real project\n"
        f"description: 6-storey apartment block 24 x 15 m, 4 x 2-bed units per floor (24 units)\n"
        f"start_date: '{DEMO_START.isoformat()}'\nisland_country: REQUIRED INPUT - ask user\n"
        f"code_family: REQUIRED INPUT - ask user\n")
    dw = out / "04_drawings"
    bp_dir = dw / "blueprint"
    route_mep.sample_plans(bp_dir, {"storeys": 6, "project": slug, "floor_to_floor_m": 3.2})
    bps = [json.loads((bp_dir / f"L{k}_blueprint.json").read_text()) for k in range(1, 7)]
    brief = json.loads((bp_dir / "brief.json").read_text())
    if mep:
        say("route-mep: routing MEP on 6 levels (~15-20 s) ...")
        route_mep.route(bp_dir / "brief.json", out / "05_bim", progress=False)
    els = demo_elements(bps, brief["site"])
    levels = [{"id": "FDN", "elevation_m": -1.5}] + [{"id": f"L{k}", "elevation_m": round(3.2 * (k - 1), 3)}
                                                     for k in range(1, 7)] + [{"id": "RF", "elevation_m": 19.2}]
    write_demo_ifc(els, levels, dw / "A-300_model.ifc", slug)
    xs, ys = [0.2, 4.75, 9.5, 14.5, 19.25, 23.8], [0.2, 6.6, 8.4, 14.8]
    cols = [(x, y) for x in xs for y in ys]
    for k, bp in enumerate(bps, start=1):
        write_plan_drawing(bp, cols, dw / f"A-10{k}_L{k}_plan", slug)
    write_elevations(els, dw / "A-201_elevations", slug)
    write_site_plan(els, brief["site"], dw / "A-100_site_plan", slug)
    # programme
    acts = programme_template([f"L{k}" for k in range(1, 7)])
    runp = run_cpm(acts, DEMO_START)
    trade = {a["id"]: ACT_TRADE.get(classify(a["name"], ACT_CATS), "general") for a in acts}
    prog = [{**a, "trade": trade[a["id"]], "start": runp["rows"][a["id"]]["start"].isoformat(),
             "finish": runp["rows"][a["id"]]["finish"].isoformat(), "float_d": runp["rows"][a["id"]]["float_d"],
             "critical": runp["rows"][a["id"]]["critical"]} for a in acts]
    write_programme_xlsx(prog, out / "08_schedule" / "DEMO_programme.xlsx", f"DEMO programme - {slug}", DEMO_START,
                         ["DEMO programme: durations are illustrative planning values, not a contractor's programme.",
                          "Working days Mon-Fri, no holidays; finish-to-start logic."])
    # cost plan
    bl = [f"L{k}" for k in range(1, 7)] + ["RF"]
    for e in els:
        e["_cat"] = element_category(e, bl)
    units = len({(b["levels"][0]["id"], r["unit"]) for b in bps for r in b["rooms"] if r.get("unit")})
    doors = sum(1 for b in bps for o in b["openings"] if o["type"] == "door")
    nfa = 0.0
    for b in bps:
        for r in b["rooms"]:
            if r.get("type") not in ("stair", "elevator", "shaft"):
                xs_ = [p[0] for p in r["polygon_m"]]
                ys_ = [p[1] for p in r["polygon_m"]]
                nfa += (max(xs_) - min(xs_)) * (max(ys_) - min(ys_))
    q0 = measure(els, bl)
    q = measure(els, bl, {"units": units, "doors": doors, "lifts": 1, "nfa_m2": round(nfa, 1),
                          "plaster_m2": round(q0.get("partitions", 0) * 2 + q0.get("facade", 0), 1)})
    lines, _req = draft_cost_lines(q, demo=True)
    months = (runp["completion"] - DEMO_START).days / 30.4375
    crane_wd = wd_index(runp["rows"]["A020"]["start"], runp["rows"]["A310"]["finish"] + dt.timedelta(days=1))
    hoist_wd = wd_index(runp["rows"]["A200"]["start"], runp["rows"]["A470"]["finish"] + dt.timedelta(days=1))
    fac_m2 = q.get("facade", 0) + q.get("windows", 0)
    rates = _cost.load_rates()
    sc = rates["SMP-R05.01"]
    pre = [
        {"element": "Preliminaries - time-related (site management, supervision, insurances, temp services)",
         "unit": "month", "qty": round(months, 2), "rate_usd": 30000.0, "rate_source": "demo rate - replace with QS rate",
         "code": "DEMO"},
        {"element": "Preliminaries - site set-up, hoarding, cabins & demobilisation", "unit": "item", "qty": 1,
         "rate_usd": 65000.0, "rate_source": "demo rate - replace with QS rate", "code": "DEMO"},
        {"element": "Tower crane - hire incl. operator, erect & dismantle", "unit": "month",
         "qty": round(crane_wd / 21.75, 2), "rate_usd": 12500.0, "rate_source": "demo rate - replace with QS rate",
         "code": "DEMO"},
        {"element": "Material hoist - hire", "unit": "month", "qty": round(hoist_wd / 21.75, 2), "rate_usd": 3500.0,
         "rate_source": "demo rate - replace with QS rate", "code": "DEMO"},
        {"element": "Scaffolding to facades (hire, erect, dismantle, storm ties)", "unit": "m2", "qty": round(fac_m2, 1),
         "rate_usd": round(sc["rate_usd_per_unit"], 2), "rate_source": f"{_cost.rates_label()} SMP-R05.01 ({sc.get('date')})",
         "code": "SMP-R05.01"}]
    for p in pre:
        p["budget_usd"] = round(p["qty"] * p["rate_usd"], 2)
    extra = [{"element": "Signage, mailboxes & unit numbering", "unit": "item", "qty": 1, "rate_usd": 12500.0,
              "budget_usd": 12500.0, "rate_source": "demo rate - replace with QS rate", "code": "DEMO"}]
    all_lines = pre + lines + extra
    sub = round(sum(ln["budget_usd"] for ln in all_lines), 2)
    all_lines.append({"element": "Contingency / risk allowance (5% of works)", "unit": "%", "qty": 5.0, "rate_usd": None,
                      "budget_usd": round(sub * 0.05, 2), "rate_source": "demo allowance - confirm with QS/owner",
                      "code": "DEMO"})
    sheets_for = {"facade": "A-201", "facade_finish": "A-201", "windows": "A-201", "roof": "A-201", "roof_steel": "A-201",
                  "external_works": "A-100", "landscaping": "A-100", "utilities": "A-100"}
    for i, ln in enumerate(all_lines):
        ln["id"] = f"C{(i + 1) * 10:03d}"
        ln["description"] = ln["element"]
        cat = ln.get("category") or classify(ln["element"], COST_CATS)
        ln["trade"] = COST_TRADE.get(cat, "general")
        ln["levels_in"] = []
        ln["sheets_in"] = [sheets_for[cat]] if cat in sheets_for else []
    write_cost_plan_input(all_lines, out / "07_cost" / "DEMO_cost_plan.xlsx", slug,
                          ["DEMO cost plan: quantities measured by Python from the demo model (engine/fived.py measure).",
                           "Rates: data/unit_rates.csv codes where they fit; other rates labelled 'demo rate'. " + _cost.SAMPLE_NOTE + ".",
                           f"Prelims {months:.2f} months; crane {crane_wd} wd; hoist {hoist_wd} wd (from the DEMO programme).",
                           "Roof steel tonnage = member length x 60 kg/m (demo assumption).",
                           "Excludes land, professional fees, permits, finance, OB/VAT, furniture."],
                          "DEMO cost plan")
    (out / "01_brief" / "dev_inputs.json").write_text(json.dumps(DEMO_DEV, indent=2))
    say(f"Demo project created: {out} ({len(els)} model elements, {len(all_lines)} cost lines, {len(acts)} activities)")
    res = {"project": str(out)}
    if run:
        res["build"] = build(out, quiet=quiet)
        res["update"] = update(out, DEMO_UPDATE, quiet=quiet)
        res["developer"] = developer(out, DEMO_DEV, quiet=quiet)
    return res


# ------------------------------------------------------------------ CLI
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Toolkit 5D data (alignment, cash flow, updates, developer view)")
    ap.add_argument("command", choices=["build", "update", "developer", "sample"])
    ap.add_argument("--project")
    ap.add_argument("--source", help="extra READ-ONLY input folder (linked project source)")
    ap.add_argument("--update", help="site update text, or a file (.md/.txt/.pdf/.xlsx)")
    ap.add_argument("--input", help="developer inputs JSON")
    ap.add_argument("--out", help="sample: output project folder")
    ap.add_argument("--no-mep", action="store_true", help="sample: skip route-mep (faster)")
    ap.add_argument("--no-run", action="store_true", help="sample: only create inputs")
    ap.add_argument("--force", action="store_true", help="sample: regenerate an existing DEMO project")
    a = ap.parse_args(argv)
    if a.command == "sample":
        sample(Path(a.out or ROOT / "projects" / "DEMO_5D_apartments"), mep=not a.no_mep, run=not a.no_run,
               force=a.force)
        return 0
    if not a.project:
        ap.error("--project is required")
    if a.command == "build":
        build(Path(a.project), Path(a.source) if a.source else None)
    elif a.command == "update":
        update(Path(a.project), a.update)
    else:
        if not a.input:
            ap.error("developer needs --input dev.json")
        developer(Path(a.project), json.loads(Path(a.input).read_text()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
