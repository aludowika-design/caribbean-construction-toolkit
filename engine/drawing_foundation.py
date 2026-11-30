"""drawing_foundation.py - standards-based foundation plan (DXF + PDF/PNG preview + footing schedule).

DRAFT - must be reviewed and sealed by a licensed professional engineer before construction.

  ca run .../engine/drawing_foundation.py extract --project DEMO_villa
        read grid, footing and column data from the legacy 04_drawings/foundation_plan.dxf (ezdxf)
        and 03_calcs/footing_pad.json; write 04_drawings/foundation_plan_std_input.json
  ca run .../engine/drawing_foundation.py plan --project DEMO_villa --input <json> [--out DIR] [--name STEM]
        write <STEM>.dxf/.pdf/.png + foundation_schedule.xlsx + <STEM>_verify.json, then re-open and verify
  ca run .../engine/drawing_foundation.py verify --project DEMO_villa [--name STEM]

Layers, text styles and dim styles come from data/cad_standards.csv via engine/cad_standards.py.
The seal box in the title block stays EMPTY. The legacy foundation_plan.dxf is never overwritten.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
import textwrap
from collections import Counter
from datetime import date
from pathlib import Path

import ezdxf
from ezdxf.enums import TextEntityAlignment as TA

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine import cad_standards as cs  # noqa: E402
from engine.common import DRAFT_STAMP, ROOT  # noqa: E402

PROJECTS = ROOT / "projects"
LEGACY_NAME = "foundation_plan.dxf"
MARK_ATTRIBS = ("MARK", "SIZE", "DEPTH", "REINF")


# ============================================================================= extract
def extract(project: str, dxf_path=None, calc_path=None) -> dict:
    """Build the plan input from the legacy DXF (read with ezdxf) and the footing_pad calc outputs."""
    proj = PROJECTS / project
    dxf_path = Path(dxf_path or proj / "04_drawings" / LEGACY_NAME)
    calc_path = Path(calc_path or proj / "03_calcs" / "footing_pad.json")
    calc = json.loads(calc_path.read_text())
    doc = ezdxf.readfile(dxf_path)
    msp = doc.modelspace()
    xs, ys = set(), set()
    for ln in msp.query('LINE[layer=="GRID"]'):
        s, e = ln.dxf.start, ln.dxf.end
        if abs(s.x - e.x) < 1e-6:
            xs.add(round(s.x, 1))
        elif abs(s.y - e.y) < 1e-6:
            ys.add(round(s.y, 1))
    xs, ys = sorted(xs), sorted(ys)

    def bbox(e):
        pts = [(p[0], p[1]) for p in e.get_points()]
        x0, x1 = min(p[0] for p in pts), max(p[0] for p in pts)
        y0, y1 = min(p[1] for p in pts), max(p[1] for p in pts)
        return x0, y0, x1, y1

    foots = [bbox(e) for e in msp.query('LWPOLYLINE[layer=="FOOTING"]')]
    cols = [bbox(e) for e in msp.query('LWPOLYLINE[layer=="COLUMN"]')]
    beams = [bbox(e) for e in msp.query('LWPOLYLINE[layer=="GRADEBEAM"]')]
    marks = Counter(t.dxf.text for t in msp.query('TEXT[layer=="TEXT"]') if re.fullmatch(r"F\d+", t.dxf.text))
    mark = marks.most_common(1)[0][0] if marks else "F1"
    out, inp = calc["outputs"], calc["inputs"]
    L = {round(b[2] - b[0], 1) for b in foots}
    Bs = {round(b[3] - b[1], 1) for b in foots}
    if len(L) != 1 or len(Bs) != 1:
        raise ValueError(f"legacy DXF has several footing sizes {L} x {Bs}; edit the JSON by hand")
    L_mm, B_mm = L.pop(), Bs.pop()
    if abs(B_mm - out["B_m"] * 1000) > 1:
        raise ValueError(f"legacy DXF footing {B_mm} mm != footing_pad.json B_m {out['B_m']}")
    col = {(round(b[2] - b[0], 1), round(b[3] - b[1], 1)) for b in cols}
    if col != {(inp["cx_mm"], inp["cy_mm"])}:
        raise ValueError(f"legacy column sizes {col} differ from calc cx/cy")
    gb = sorted({round(min(b[2] - b[0], b[3] - b[1]), 1) for b in beams})
    # reinforcement text from As,req and the calc bar diameter (spacing rounded down to 25 mm)
    A_bar = math.pi / 4 * inp["bar_mm"] ** 2
    spacing = int(math.floor(1000 * A_bar / out["As_req_mm2_per_m"] / 25) * 25)
    As_prov = 1000 * A_bar / spacing
    reinf = f"H{inp['bar_mm']}@{spacing} B.W."
    xl = [str(i + 1) for i in range(len(xs))]
    yl = [chr(65 + j) for j in range(len(ys))]
    footings = []
    for b in sorted(foots, key=lambda b: ((b[1] + b[3]) / 2, (b[0] + b[2]) / 2)):
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        ix = min(range(len(xs)), key=lambda i: abs(xs[i] - cx))
        iy = min(range(len(ys)), key=lambda j: abs(ys[j] - cy))
        if abs(xs[ix] - cx) > 1 or abs(ys[iy] - cy) > 1:
            raise ValueError(f"footing at {cx},{cy} is not on a grid intersection")
        footings.append({"mark": mark, "at": f"{yl[iy]}{xl[ix]}"})
    ph = "PLACEHOLDER — demo only, not site data"
    try:
        import yaml
        y = yaml.safe_load((proj / "project.yaml").read_text())
        ph = y.get("placeholder_label", ph)
        title_proj = y.get("description", project)
    except Exception:  # noqa: BLE001
        title_proj = project
    stab = proj / "03_calcs" / "footing_stability.json"
    stab_v = json.loads(stab.read_text())["verdict"] if stab.exists() else "not run"
    return {
        "_draft": DRAFT_STAMP,
        "project": {"name": f"{project} — {title_proj.split(' with ')[0]}"[:70], "title": "FOUNDATION PLAN (CAD STANDARD DEMO)",
                    "drawing_no": "DEMO-S-101", "revision": "P0", "drawn_by": "Toolkit (cad_standards)",
                    "sheet": "A3", "scale": 100},
        "grid": {"x_mm": xs, "y_mm": ys, "x_labels": xl, "y_labels": yl},
        "footing_types": {mark: {"L_mm": L_mm, "B_mm": B_mm, "h_mm": out["h_mm"], "reinf": reinf}},
        "footings": footings,
        "column_mm": [inp["cx_mm"], inp["cy_mm"]],
        "grade_beam_width_mm": gb[0] if gb else None,
        "source": {"legacy_dxf": str(dxf_path), "calc": str(calc_path)},
        "notes": ["ALL DIMENSIONS IN mm. DO NOT SCALE.",
                  f"{mark}: pad footing, bottom mesh B.W. = both ways. Cover {inp['cover_mm']:.0f} mm (cast against earth).",
                  "Grade/tie beams shown from the legacy plan; size to be designed."],
        "assumptions": [
            f"Grid, footing positions/sizes and column size read from legacy {LEGACY_NAME} and {calc_path.name} (no new design).",
            f"Allowable bearing {inp['q_allow_kPa']:.0f} kPa: {ph}.",
            f"f'c {inp['fck_MPa']:.0f} MPa, fy {inp['fy_MPa']:.0f} MPa; soil over footing {inp['soil_over_m']} m: {ph}.",
            f"Reinforcement text derived: As,req {out['As_req_mm2_per_m']:.0f} mm2/m with H{inp['bar_mm']} gives "
            f"spacing {1000 * A_bar / out['As_req_mm2_per_m']:.0f} mm, rounded down to {spacing} mm "
            f"(As,prov {As_prov:.0f} mm2/m); equals BBS F01 in 06_boq/bbs_input.json. Designer to confirm.",
            f"Engine verdicts: footing_pad {calc['verdict']}, footing_stability {stab_v}; not independently checked yet.",
            "Pool, slab-on-grade and grade-beam sizes are outside this sheet.",
            f"Grids and sizes are demo trial sizes, not architectural data ({ph}).",
        ],
    }


# ============================================================================= blocks
def _block_name(base: str, key: str, multi: bool) -> str:
    return f"{base}_{key}" if multi else base


def _footing_block(doc, std, name, L, B, scale):
    if name in doc.blocks:
        return
    u = scale  # 1 paper mm in model mm
    b = doc.blocks.new(name)
    hx, hy = L / 2, B / 2
    b.add_lwpolyline([(-hx, -hy), (hx, -hy), (hx, hy), (-hx, hy)], close=True, dxfattribs={"layer": "S-FOOT"})
    pos = {"MARK": (hy - 4.0 * u, "TXT_35"), "SIZE": (hy - 6.8 * u, "TXT_25"),
           "DEPTH": (-hy + 4.8 * u, "TXT_25"), "REINF": (-hy + 1.4 * u, "TXT_25")}
    for tag, (y, style) in pos.items():
        b.add_attdef(tag, (-hx + 1.2 * u, y), "", dxfattribs={
            "height": cs.text_height(std, style, scale), "layer": "S-ANNO-TAGS", "style": style, "prompt": tag, "width": 0.8})


def _column_block(doc, name, cx, cy):
    if name in doc.blocks:
        return
    b = doc.blocks.new(name)
    pts = [(-cx / 2, -cy / 2), (cx / 2, -cy / 2), (cx / 2, cy / 2), (-cx / 2, cy / 2)]
    b.add_lwpolyline(pts, close=True, dxfattribs={"layer": "S-COLS"})
    h = b.add_hatch(color=7, dxfattribs={"layer": "S-COLS"})
    h.paths.add_polyline_path(pts, is_closed=True)
    h.dxf.color = 256


def _bubble_block(doc, std, scale):
    if "GRID_BUBBLE" in doc.blocks:
        return
    b = doc.blocks.new("GRID_BUBBLE")
    b.add_circle((0, 0), 4.0 * scale, dxfattribs={"layer": "S-GRID", "linetype": "CONTINUOUS"})
    a = b.add_attdef("LABEL", (0, 0), "", dxfattribs={"height": cs.text_height(std, "TXT_35", scale),
                                                       "layer": "S-ANNO-TAGS", "style": "TXT_35", "prompt": "Grid label"})
    a.set_placement((0, 0), align=TA.MIDDLE_CENTER)


# ============================================================================= plan
def build_plan(params: dict, std=None):
    """Return (doc, info) for the foundation plan described by params (see extract())."""
    std = std or cs.load()
    P = params["project"]
    scale = float(P.get("scale", 100))
    sheet = P.get("sheet", "A3")
    sh = std.sheets[sheet]
    dimstyle = P.get("dimstyle", f"DIM_MM_{scale:g}")
    if dimstyle not in std.dim_styles:
        raise ValueError(f"dim style {dimstyle} not in cad_standards.csv")
    k = scale
    xs, ys = params["grid"]["x_mm"], params["grid"]["y_mm"]
    xl, yl = params["grid"]["x_labels"], params["grid"]["y_labels"]
    ftypes = params["footing_types"]
    multi_f = len({(t["L_mm"], t["B_mm"]) for t in ftypes.values()}) > 1
    cxm, cym = params["column_mm"]
    doc = cs.new_document(std, scale)
    msp = doc.modelspace()
    Th = lambda st: cs.text_height(std, st, scale)  # noqa: E731

    # ---- sheet placement (paper mm -> model mm)
    ext_x = max(t["L_mm"] for t in ftypes.values()) / 2
    ext_y = max(t["B_mm"] for t in ftypes.values()) / 2
    xmin_m, xmax_m = xs[0] - 15 * k - 8 * k, xs[-1] + ext_x + 18 * k + 8 * k
    ymin_m, ymax_m = ys[0] - ext_y - 18 * k - 4 * k, ys[-1] + 15 * k + 8 * k + 4 * k
    ox = sh["ml"] + 8 + (-xmin_m) / k                # paper x of grid origin
    frame_h = sh["h"] - 2 * sh["mo"]
    oy = sh["mo"] + (frame_h - (ymax_m - ymin_m) / k) / 2 + (-ymin_m) / k
    SX, SY = -ox * k, -oy * k                        # sheet lower-left in model coords
    rx = ox + xmax_m / k + 6                         # right column start (paper)
    rx_end = sh["w"] - sh["mo"] - 6
    if rx_end - rx < 100:
        raise ValueError("drawing does not fit the sheet: use a larger sheet or a smaller scale")
    pm = lambda px, py: (SX + px * k, SY + py * k)  # noqa: E731

    def text(s, px, py, style="TXT_25", layer="S-ANNO-TEXT", align=TA.LEFT):
        t = msp.add_text(s, height=Th(style), dxfattribs={"layer": layer, "style": style})
        t.set_placement(pm(px, py), align=align)
        return t

    cs.insert_titleblock(msp, sheet, (SX, SY), scale, {
        "PROJECT": P["name"], "DWG_NO": P["drawing_no"], "TITLE": P["title"], "SCALE": f"1:{scale:g}  ({sheet})",
        "DATE": P.get("date", date.today().isoformat()), "REV": P.get("revision", "P0"),
        "DRAWN_BY": P.get("drawn_by", "Toolkit")})

    # ---- grid lines + bubbles
    _bubble_block(doc, std, scale)
    g0y, g1y = ys[0] - 15 * k, ys[-1] + 15 * k
    g0x, g1x = xs[0] - 15 * k, xs[-1] + 15 * k
    for x, lab in zip(xs, xl):
        msp.add_line((x, g0y), (x, g1y), dxfattribs={"layer": "S-GRID"})
        msp.add_blockref("GRID_BUBBLE", (x, g1y + 4 * k), dxfattribs={"layer": "S-GRID"}).add_auto_attribs({"LABEL": lab})
    for y, lab in zip(ys, yl):
        msp.add_line((g0x, y), (g1x, y), dxfattribs={"layer": "S-GRID"})
        msp.add_blockref("GRID_BUBBLE", (g0x - 4 * k, y), dxfattribs={"layer": "S-GRID"}).add_auto_attribs({"LABEL": lab})

    # ---- grade beams
    gb = params.get("grade_beam_width_mm")
    if gb:
        for y in ys:
            msp.add_lwpolyline([(xs[0], y - gb / 2), (xs[-1], y - gb / 2), (xs[-1], y + gb / 2), (xs[0], y + gb / 2)],
                               close=True, dxfattribs={"layer": "S-GRBM"})
        for x in xs:
            msp.add_lwpolyline([(x - gb / 2, ys[0]), (x + gb / 2, ys[0]), (x + gb / 2, ys[-1]), (x - gb / 2, ys[-1])],
                               close=True, dxfattribs={"layer": "S-GRBM"})

    # ---- footings (blocks with attributes) + columns (blocks)
    col_name = f"COLUMN_RC_{cxm:g}x{cym:g}" if False else "COLUMN_RC"
    _column_block(doc, col_name, cxm, cym)
    gx = {l: x for l, x in zip(xl, xs)}
    gy = {l: y for l, y in zip(yl, ys)}
    for f in params["footings"]:
        t = ftypes[f["mark"]]
        bname = _block_name("FOOTING_PAD", f["mark"], multi_f)
        _footing_block(doc, std, bname, t["L_mm"], t["B_mm"], scale)
        m = re.fullmatch(r"([A-Za-z]+)(\d+)", f["at"])
        x, y = gx[m.group(2)], gy[m.group(1)]
        msp.add_blockref(bname, (x, y), dxfattribs={"layer": "S-FOOT"}).add_auto_attribs({
            "MARK": f["mark"], "SIZE": f"{t['L_mm']:.0f}x{t['B_mm']:.0f}", "DEPTH": f"h={t['h_mm']:.0f}",
            "REINF": t["reinf"]})
        msp.add_blockref(col_name, (x, y), dxfattribs={"layer": "S-COLS"})

    # ---- dimension chains (both directions + overall)
    yb = ys[0] - ext_y
    xb = xs[-1] + ext_x
    dl = {"layer": "S-ANNO-DIMS"}
    for a, b in zip(xs, xs[1:]):
        msp.add_linear_dim(base=(0, yb - 10 * k), p1=(a, ys[0]), p2=(b, ys[0]), dimstyle=dimstyle, dxfattribs=dl).render()
    msp.add_linear_dim(base=(0, yb - 18 * k), p1=(xs[0], ys[0]), p2=(xs[-1], ys[0]), dimstyle=dimstyle, dxfattribs=dl).render()
    for a, b in zip(ys, ys[1:]):
        msp.add_linear_dim(base=(xb + 10 * k, 0), p1=(xs[-1], a), p2=(xs[-1], b), angle=90, dimstyle=dimstyle,
                           dxfattribs=dl).render()
    msp.add_linear_dim(base=(xb + 18 * k, 0), p1=(xs[-1], ys[0]), p2=(xs[-1], ys[-1]), angle=90, dimstyle=dimstyle,
                       dxfattribs=dl).render()

    # ---- right column: DRAFT tag, legend, schedule, notes (cursor in paper mm)
    cy_ = sh["h"] - sh["mo"] - 10
    text("DRAFT", rx, cy_ - 4, "TXT_70", cs.DRAFT_LAYER)
    cy_ -= 14
    text("LEGEND", rx, cy_, "TXT_35", "S-ANNO-LEGN")
    cy_ -= 8
    t0 = next(iter(ftypes.values()))
    pw, ph = 9.0, 6.0

    def rect_p(px, py, w, h, layer):
        a, b_, c, d = pm(px, py), pm(px + w, py), pm(px + w, py + h), pm(px, py + h)
        msp.add_lwpolyline([a, b_, c, d], close=True, dxfattribs={"layer": layer})
    rect_p(rx, cy_ - 1, pw, ph, "S-FOOT")
    text("Pad footing, mark / size (mm) / depth / reinforcement from block attributes", rx + 13, cy_ + 1, "TXT_25", "S-ANNO-LEGN")
    cy_ -= 8
    rect_p(rx + 3, cy_ - 0.5, 3, 3, "S-COLS")
    h = msp.add_hatch(color=7, dxfattribs={"layer": "S-COLS"})
    h.paths.add_polyline_path([pm(rx + 3, cy_ - 0.5), pm(rx + 6, cy_ - 0.5), pm(rx + 6, cy_ + 2.5), pm(rx + 3, cy_ + 2.5)],
                              is_closed=True)
    h.dxf.color = 256
    text(f"RC column {cxm:.0f} x {cym:.0f} mm", rx + 13, cy_ + 0.5, "TXT_25", "S-ANNO-LEGN")
    cy_ -= 8
    if gb:
        rect_p(rx, cy_ - 0.5, pw, 3, "S-GRBM")
        text(f"Grade / tie beam {gb:.0f} mm wide (size to be designed)", rx + 13, cy_ + 0.5, "TXT_25", "S-ANNO-LEGN")
        cy_ -= 8
    msp.add_line(pm(rx, cy_ + 1), pm(rx + pw, cy_ + 1), dxfattribs={"layer": "S-GRID"})
    text("Structural grid line; bubble = grid label (1,2,3 / A,B,C)", rx + 13, cy_ + 0.5, "TXT_25", "S-ANNO-LEGN")
    cy_ -= 8
    text("B.W. = bottom mesh, both ways", rx + 13, cy_ + 0.5, "TXT_25", "S-ANNO-LEGN")
    cy_ -= 12

    # schedule table
    groups = Counter()
    for f in params["footings"]:
        t = ftypes[f["mark"]]
        groups[(f["mark"], f"{t['L_mm']:.0f} x {t['B_mm']:.0f}", f"{t['h_mm']:.0f}", t["reinf"])] += 1
    text("FOOTING SCHEDULE", rx, cy_, "TXT_35", "S-ANNO-TABL")
    cy_ -= 4
    cols = [0, 18, 55, 80, 125, 142]  # paper offsets of column edges
    rows = [("MARK", "SIZE (mm)", "h (mm)", "REINFORCEMENT", "QTY")] + [
        (m, s, d, r, str(q)) for (m, s, d, r), q in sorted(groups.items())]
    top = cy_
    for i, row in enumerate(rows):
        for j, cell in enumerate(row):
            text(cell, rx + cols[j] + 1.5, cy_ - 5.2, "TXT_25", "S-ANNO-TABL")
        cy_ -= 6.5
    for i in range(len(rows) + 1):
        y = top - 6.5 * i
        msp.add_line(pm(rx, y), pm(rx + cols[-1], y), dxfattribs={"layer": "S-ANNO-TABL"})
    for c in cols:
        msp.add_line(pm(rx + c, top), pm(rx + c, top - 6.5 * len(rows)), dxfattribs={"layer": "S-ANNO-TABL"})
    cy_ -= 8

    # notes + assumptions (wrapped)
    text("NOTES AND ASSUMPTIONS", rx, cy_, "TXT_35", "S-ANNO-NOTE")
    cy_ -= 5
    width = int((rx_end - rx) / 1.75)
    lines = []
    for n in params.get("notes", []):
        lines += textwrap.wrap(n, width) or [""]
    for i, a in enumerate(params.get("assumptions", []), 1):
        lines += textwrap.wrap(f"A{i}. {a}", width, subsequent_indent="    ")
    floor_y = sh["mo"] + cs.TB_H + 4
    step = 3.6
    avail = int((cy_ - floor_y) / step)
    shown = lines[:avail]
    for ln in shown:
        text(ln, rx, cy_, "TXT_25", "S-ANNO-NOTE")
        cy_ -= step
    if len(lines) > avail:
        text("(more assumptions: see foundation_schedule.xlsx, sheet Assumptions)", rx, cy_, "TXT_25", "S-ANNO-NOTE")

    # DRAFT sentence on every sheet (X-DRAFT), inside the frame, left of the title block
    cs.add_draft_stamp(msp, pm(sh["ml"] + 3, sh["mo"] + 3), Th("TXT_25"))
    info = {"sheet": sheet, "scale": scale, "origin": (SX, SY), "w_mm": sh["w"] * k, "h_mm": sh["h"] * k,
            "dimstyle": dimstyle, "assumptions_shown": len(shown) == len(lines)}
    return doc, info


# ============================================================================= preview + schedule
def render_preview(dxf_path: Path, info: dict, out_stem: Path) -> list:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from ezdxf.addons.drawing import Frontend, RenderContext
    from ezdxf.addons.drawing.config import BackgroundPolicy, Configuration
    from ezdxf.addons.drawing.matplotlib import MatplotlibBackend
    doc = ezdxf.readfile(dxf_path)
    k = info["scale"]
    w_mm, h_mm = info["w_mm"] / k, info["h_mm"] / k
    fig = plt.figure(figsize=(w_mm / 25.4, h_mm / 25.4))
    ax = fig.add_axes([0, 0, 1, 1])
    cfg = Configuration(background_policy=BackgroundPolicy.WHITE)
    Frontend(RenderContext(doc), MatplotlibBackend(ax), config=cfg).draw_layout(doc.modelspace(), finalize=True)
    SX, SY = info["origin"]
    ax.set_xlim(SX, SX + info["w_mm"])
    ax.set_ylim(SY, SY + info["h_mm"])
    ax.set_aspect("equal")
    ax.axis("off")
    outs = []
    for ext, dpi in (("pdf", 300), ("png", 150)):
        p = out_stem.with_suffix(f".{ext}")
        fig.savefig(p, dpi=dpi, facecolor="white")
        outs.append(p)
    plt.close(fig)
    return outs


def read_footing_refs(dxf_path) -> list:
    """FOOTING_PAD block references with their attribute values (re-read from the saved DXF)."""
    doc = ezdxf.readfile(dxf_path)
    refs = []
    for e in doc.modelspace().query("INSERT"):
        if e.dxf.name.startswith("FOOTING_PAD"):
            att = {a.dxf.tag: a.dxf.text for a in e.attribs}
            refs.append({"block": e.dxf.name, "x": e.dxf.insert.x, "y": e.dxf.insert.y, **att})
    return refs


def write_schedule(dxf_path, params: dict, out_xlsx: Path) -> dict:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font
    refs = read_footing_refs(dxf_path)
    groups = Counter()
    for r in refs:
        groups[(r["MARK"], r["SIZE"], int(re.sub(r"\D", "", r["DEPTH"])), r["REINF"])] += 1
    wb = Workbook()
    bold = Font(bold=True)
    ws = wb.active
    ws.title = "Footing schedule"
    ws["A1"] = DRAFT_STAMP
    ws["A1"].font = Font(bold=True, color="C00000")
    ws.append([])
    ws.append(["Mark", "Size (mm)", "Depth h (mm)", "Reinforcement", "Qty"])
    for c in ws[3]:
        c.font = bold
    for (m, s, d, r), q in sorted(groups.items()):
        ws.append([m, s, d, r, q])
    ws.append(["Total", "", "", "", sum(groups.values())])
    ws[ws.max_row][0].font = bold
    ws.append([])
    ws.append(["Source: ATTRIBUTES of the FOOTING_PAD block references read back from the saved DXF "
               f"({Path(dxf_path).name}). B.W. = bottom mesh, both ways."])
    ws2 = wb.create_sheet("Footing list")
    ws2["A1"] = DRAFT_STAMP
    ws2["A1"].font = Font(bold=True, color="C00000")
    ws2.append([])
    ws2.append(["Grid ref", "Mark", "Size (mm)", "Depth h (mm)", "Reinforcement", "x (mm)", "y (mm)"])
    for c in ws2[3]:
        c.font = bold
    gx = {round(x): l for l, x in zip(params["grid"]["x_labels"], params["grid"]["x_mm"])}
    gy = {round(y): l for l, y in zip(params["grid"]["y_labels"], params["grid"]["y_mm"])}
    for r in sorted(refs, key=lambda r: (r["y"], r["x"])):
        ws2.append([gy[round(r["y"])] + gx[round(r["x"])], r["MARK"], r["SIZE"], int(re.sub(r"\D", "", r["DEPTH"])),
                    r["REINF"], r["x"], r["y"]])
    ws3 = wb.create_sheet("Assumptions")
    ws3["A1"] = DRAFT_STAMP
    ws3["A1"].font = Font(bold=True, color="C00000")
    ws3.append([])
    ws3.append(["Assumptions"])
    ws3["A3"].font = bold
    for a in params.get("assumptions", []):
        ws3.append([a])
    ws3.append(["Drawing standard: layers, text and dim styles from data/cad_standards.csv. Colours, lineweights, font, "
                "sheet margins and title-block geometry are typical values - confirm."])
    ws3.append(["The seal box on the drawing is intentionally empty: to be applied by the licensed professional."])
    for w, col in zip((12, 16, 14, 22, 8, 12, 12), "ABCDEFG"):
        ws.column_dimensions[col].width = w
        ws2.column_dimensions[col].width = w
    ws3.column_dimensions["A"].width = 140
    for row in ws3.iter_rows(min_row=4):
        row[0].alignment = Alignment(wrap_text=True, vertical="top")
    wb.save(out_xlsx)
    return {"groups": {f"{m}|{s}|{d}|{r}": q for (m, s, d, r), q in groups.items()}, "rows": len(refs)}


# ============================================================================= verify
def verify(dxf_path, params: dict, std=None) -> dict:
    std = std or cs.load()
    res = cs.audit_dxf(dxf_path, std)
    doc = ezdxf.readfile(dxf_path)
    msp = doc.modelspace()
    refs = read_footing_refs(dxf_path)
    n_exp = len(params["footings"])
    res["footing_refs"] = len(refs)
    res["footing_refs_expected"] = n_exp
    res["footing_attribs_complete"] = all(all(r.get(a) for a in MARK_ATTRIBS) for r in refs)
    n_dim = len(msp.query("DIMENSION"))
    n_dim_exp = (len(params["grid"]["x_mm"]) - 1) + 1 + (len(params["grid"]["y_mm"]) - 1) + 1
    res["dimensions"] = n_dim
    res["dimensions_expected"] = n_dim_exp
    res["columns"] = len([e for e in msp.query("INSERT") if e.dxf.name.startswith("COLUMN_RC")])
    res["grid_bubbles"] = len([e for e in msp.query("INSERT") if e.dxf.name == "GRID_BUBBLE"])
    res["grid_lines"] = len(msp.query('LINE[layer=="S-GRID"]'))
    calc_p = params.get("source", {}).get("calc")
    match = None
    if calc_p and Path(calc_p).exists():
        out = json.loads(Path(calc_p).read_text())["outputs"]
        want_size, want_h = f"{out['B_m'] * 1000:.0f}x{out['B_m'] * 1000:.0f}", f"h={out['h_mm']:.0f}"
        match = all(r["SIZE"] == want_size and r["DEPTH"] == want_h for r in refs)
    res["footing_size_matches_calc"] = match
    text_styles = {e.dxf.style for e in msp.query("TEXT")}
    res["text_styles_in_csv"] = text_styles <= set(std.text_styles)
    res["dim_styles_in_csv"] = {e.dxf.dimstyle for e in msp.query("DIMENSION")} <= set(std.dim_styles)
    ok_keys = ["layers_in_csv", "used_layers_in_csv", "title_block_present", "seal_box_present", "seal_box_empty",
               "draft_stamp_present", "footing_attribs_complete", "text_styles_in_csv", "dim_styles_in_csv"]
    res["PASS"] = (all(res[k] for k in ok_keys) and len(refs) == n_exp and n_dim == n_dim_exp
                   and res["columns"] == n_exp and res["footing_size_matches_calc"] in (True, None))
    return res


# ============================================================================= CLI
def _paths(project, out, name):
    out = Path(out) if out else PROJECTS / project / "04_drawings"
    stem = name or "foundation_plan_std"
    if f"{stem}.dxf" == LEGACY_NAME:
        raise SystemExit(f"refusing to overwrite the legacy {LEGACY_NAME}; choose another --name")
    return out, stem


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Toolkit foundation plan drawing (DRAFT)")
    p.add_argument("command", choices=["extract", "plan", "verify"])
    p.add_argument("--project", required=True)
    p.add_argument("--input")
    p.add_argument("--out")
    p.add_argument("--name")
    p.add_argument("--dxf", help="extract: legacy DXF (default 04_drawings/foundation_plan.dxf)")
    p.add_argument("--calc", help="extract: footing_pad.json (default 03_calcs/footing_pad.json)")
    a = p.parse_args(argv)
    out, stem = _paths(a.project, a.out, a.name)
    if a.command == "extract":
        data = extract(a.project, a.dxf, a.calc)
        dest = Path(a.input) if a.input else out / "foundation_plan_std_input.json"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(data, indent=2, ensure_ascii=False))
        print(f"extracted: {len(data['footings'])} footings, grid {len(data['grid']['x_mm'])}x{len(data['grid']['y_mm'])} -> {dest}")
        return 0
    if not a.input and a.command == "plan":
        p.error("--input required for plan")
    params = json.loads(Path(a.input or out / "foundation_plan_std_input.json").read_text())
    if a.command == "plan":
        out.mkdir(parents=True, exist_ok=True)
        doc, info = build_plan(params)
        dxf = out / f"{stem}.dxf"
        doc.saveas(dxf)
        render_preview(dxf, info, out / stem)
        sched = write_schedule(dxf, params, out / "foundation_schedule.xlsx")
        info_file = out / f"{stem}_info.json"
        info_file.write_text(json.dumps(info, indent=1))
        print(f"wrote {dxf.name}, .pdf, .png, foundation_schedule.xlsx ({sched['rows']} footings)")
    res = verify(out / f"{stem}.dxf", params)
    (out / f"{stem}_verify.json").write_text(json.dumps(res, indent=1, default=str))
    print("VERIFY", "PASS" if res["PASS"] else "FAIL", json.dumps(res, default=str))
    return 0 if res["PASS"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
