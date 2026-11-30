"""DEMO_villa foundation plan DXF (ezdxf). DRAFT — must be reviewed and sealed by a licensed
professional engineer before construction.

No engine command exists for a foundation plan, so ezdxf is used directly. All sizes are read
from the engine outputs in 03_calcs (footing_pad.json, pool_shell.json); geometry from the
input builder. Units: millimetres (drawing 1:1, plotted 1:100).
"""
import json
import sys
from pathlib import Path

import ezdxf
from ezdxf.enums import TextEntityAlignment

HERE = Path(__file__).resolve().parent
PROJ = HERE.parent
sys.path.insert(0, str(PROJ / "03_calcs" / "inputs"))
import build_inputs as bi  # noqa: E402

DRAFT = "DRAFT — must be reviewed and sealed by a licensed professional engineer before construction."
pad = json.loads((PROJ / "03_calcs" / "footing_pad.json").read_text())
pool = json.loads((PROJ / "03_calcs" / "pool_shell.json").read_text())
B = pad["outputs"]["B_m"] * 1000
H = pad["outputs"]["h_mm"]
COL = bi.COL_mm
GB = bi.BEAM_B_mm
xs = [x * 1000 for x in bi.GRID_X_m]
ys = [y * 1000 for y in bi.GRID_Y_m]
# pool placed south of the villa (demo position, not a site layout)
PX0, PY0 = 2000.0, -9000.0
PL, PW = bi.POOL["L"] * 1000, bi.POOL["B"] * 1000
TW = bi.POOL["t_wall"]

doc = ezdxf.new("R2010", setup=True)
doc.units = ezdxf.units.MM
for name, col, lt in [("GRID", 1, "DASHDOT"), ("FOOTING", 3, "CONTINUOUS"), ("COLUMN", 7, "CONTINUOUS"),
                      ("GRADEBEAM", 4, "DASHED"), ("POOL", 5, "CONTINUOUS"), ("DIM", 2, "CONTINUOUS"),
                      ("TEXT", 7, "CONTINUOUS"), ("TITLE", 7, "CONTINUOUS"), ("STAMP", 1, "CONTINUOUS")]:
    doc.layers.add(name, color=col, linetype=lt)
msp = doc.modelspace()
DO = {"dimtxt": 250, "dimasz": 150, "dimexe": 100, "dimexo": 100}


def rect(x0, y0, w, h, layer):
    msp.add_lwpolyline([(x0, y0), (x0 + w, y0), (x0 + w, y0 + h), (x0, y0 + h)], close=True,
                       dxfattribs={"layer": layer})


def text(s, x, y, h=150, layer="TEXT", align=TextEntityAlignment.LEFT):
    msp.add_text(s, height=h, dxfattribs={"layer": layer}).set_placement((x, y), align=align)


# grids
for i, x in enumerate(xs):
    msp.add_line((x, -1500), (x, ys[-1] + 1500), dxfattribs={"layer": "GRID"})
    msp.add_circle((x, ys[-1] + 1900), 350, dxfattribs={"layer": "GRID"})
    text(str(i + 1), x, ys[-1] + 1900, 300, "GRID", TextEntityAlignment.MIDDLE_CENTER)
for j, y in enumerate(ys):
    msp.add_line((-1500, y), (xs[-1] + 1500, y), dxfattribs={"layer": "GRID"})
    msp.add_circle((-1900, y), 350, dxfattribs={"layer": "GRID"})
    text("ABC"[j], -1900, y, 300, "GRID", TextEntityAlignment.MIDDLE_CENTER)
# grade / tie beams
for y in ys:
    rect(xs[0], y - GB / 2, xs[-1] - xs[0], GB, "GRADEBEAM")
for x in xs:
    rect(x - GB / 2, ys[0], GB, ys[-1] - ys[0], "GRADEBEAM")
# footings + columns
for x in xs:
    for y in ys:
        rect(x - B / 2, y - B / 2, B, B, "FOOTING")
        rect(x - COL / 2, y - COL / 2, COL, COL, "COLUMN")
        text("F1", x + B / 2 - 450, y + B / 2 - 250, 150)
# overall dimensions
d = msp.add_linear_dim(base=(0, -2600), p1=(xs[0], 0), p2=(xs[-1], 0), dimstyle="EZDXF", override=DO,
                       dxfattribs={"layer": "DIM"})
d.render()
for a, b in zip(xs, xs[1:]):
    msp.add_linear_dim(base=(0, -2000), p1=(a, 0), p2=(b, 0), dimstyle="EZDXF", override=DO,
                       dxfattribs={"layer": "DIM"}).render()
msp.add_linear_dim(base=(xs[-1] + 2600, 0), p1=(xs[-1], ys[0]), p2=(xs[-1], ys[-1]), angle=90,
                   dimstyle="EZDXF", override=DO, dxfattribs={"layer": "DIM"}).render()
for a, b in zip(ys, ys[1:]):
    msp.add_linear_dim(base=(xs[-1] + 2000, 0), p1=(xs[-1], a), p2=(xs[-1], b), angle=90,
                       dimstyle="EZDXF", override=DO, dxfattribs={"layer": "DIM"}).render()
# pool
rect(PX0, PY0, PL, PW, "POOL")
rect(PX0 - TW, PY0 - TW, PL + 2 * TW, PW + 2 * TW, "POOL")
text(f"POOL {bi.POOL['L']:.0f} x {bi.POOL['B']:.0f} m, water depth {bi.POOL['H']} m", PX0 + 300, PY0 + PW / 2 + 200, 200)
text(f"walls {bi.POOL['t_wall']:.0f} mm, floor {bi.POOL['t_floor']:.0f} mm, H12 @ 150 (pool_shell: "
     f"{pool['verdict']})", PX0 + 300, PY0 + PW / 2 - 200, 150)
text("(demo position only)", PX0 + 300, PY0 + PW / 2 - 500, 150)
msp.add_linear_dim(base=(0, PY0 - 1000), p1=(PX0, PY0), p2=(PX0 + PL, PY0), dimstyle="EZDXF", override=DO,
                   dxfattribs={"layer": "DIM"}).render()
msp.add_linear_dim(base=(PX0 - 1000, 0), p1=(PX0, PY0), p2=(PX0, PY0 + PW), angle=90,
                   dimstyle="EZDXF", override=DO, dxfattribs={"layer": "DIM"}).render()

# notes, schedule, assumptions (right side)
nx, ny = xs[-1] + 4500, ys[-1] + 1500
lines = [
    "FOOTING SCHEDULE",
    f"F1 (x12): {B:.0f} x {B:.0f} x {H:.0f} mm pad, f'c {bi.FC_MPa:.0f} MPa, fy {bi.FY_MPa:.0f} MPa",
    f"   As,req = {pad['outputs']['As_req_mm2_per_m']:.0f} mm2/m each way, bottom (engine footing_pad: {pad['verdict']})",
    f"   cover {bi.COVER_EARTH_mm:.0f} mm (cast against earth); soil over {bi.SOIL_OVER_m} m",
    f"Columns {COL:.0f} x {COL:.0f} mm, 6-H16 (rc_column: CHECK - slender, 2nd order required)",
    f"Grade/tie beams {GB:.0f} wide on all grid lines (size to be designed)",
    "Slab-on-grade 150 mm (not designed in this demo)",
    "",
    "ASSUMPTIONS",
    "- Allowable bearing 150 kPa: PLACEHOLDER — demo only, not site data",
    "- Groundwater 1.0 m below grade: PLACEHOLDER — demo only, not site data",
    "  (founding level ~1.0 m: dewatering likely)",
    "- Marine exposure ACI C2, cover 50 mm: PLACEHOLDER — demo only, not site data",
    "- Wind 60 m/s, Exp. C, RC II; Ss 0.30 g / S1 0.10 g site D: PLACEHOLDER — demo only, not site data",
    "- Soil unit weight 18 kN/m3, Ka 0.33, mu 0.5: ADDITIONAL PLACEHOLDER — demo only, not site data",
    "- Island: Example Island (demo). Grids/sizes are demo trial sizes, not architectural data.",
    "- All dimensions in mm. Do not scale.",
]
for k, s in enumerate(lines):
    text(s, nx, ny - k * 330, 180 if k in (0, 8) else 140)

# title block
tx, ty, tw, th = nx - 200, -9500, 11000, 3200
rect(tx, ty, tw, th, "TITLE")
msp.add_line((tx, ty + 2200), (tx + tw, ty + 2200), dxfattribs={"layer": "TITLE"})
msp.add_line((tx, ty + 1100), (tx + tw, ty + 1100), dxfattribs={"layer": "TITLE"})
text("DEMO_villa — FOUNDATION PLAN", tx + 200, ty + 2550, 300, "TITLE")
text("Project: Toolkit Demo A, 2-storey RC villa + pool, Example Island (demo)", tx + 200, ty + 1500, 180, "TITLE")
text("Drawing: DEMO-S-100 rev P0   Scale 1:100 (A1)   Units: mm   Date: 2026-11-24   Code: ACI 318 / ASCE 7",
     tx + 200, ty + 1250, 150, "TITLE")
text("Drawn: Toolkit (cad, demo)   Checked: —   Approved: — (NOT APPROVED)", tx + 200, ty + 400, 150, "TITLE")
# DRAFT stamp
text("DRAFT", xs[-1] / 2, ys[-1] / 2, 1500, "STAMP", TextEntityAlignment.MIDDLE_CENTER)
text(DRAFT, tx, ty - 500, 200, "STAMP")
text(DRAFT, -2500, ys[-1] + 3000, 200, "STAMP")

out = HERE / "foundation_plan.dxf"
doc.saveas(out)
print(out)
