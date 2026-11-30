"""Toolkit engine: route_mep — full-building MEP auto-routing from per-level plans + brief.

DRAFT — must be reviewed and sealed by a licensed professional engineer before construction.

CLI:
  python engine/route_mep.py sample-plans --input brief.json(optional {}) --out <dir>
  python engine/route_mep.py route        --input brief.json --out <project>/05_bim

Input brief keys: project, use, storeys, units_per_floor, code_family (US|EC), jurisdiction,
floor_to_floor_m, slab_thickness_mm, plans [paths of per-level blueprint JSON, relative to the brief],
optional site {...}, electrical {V_1ph_V, V_3ph_V}, hvac {cooling_W_per_m2}, sprinkler_hazard.
Plans must be Toolkit blueprint JSON (engine/blueprint.py). PDF / image / DXF plans go through
/blueprint-to-json first; the router lists them under required_inputs and stops.
Rooms carry `type` (bedroom, bathroom, kitchen, living, hall, mechanical, corridor, service, storage,
stair, elevator, shaft) and `unit` (U1..). Cores (stair / elevator / shaft) are rooms of that type.

Method (per unit, per level, all systems):
- A unit frame (a = away from the wet wall, b = along it) is derived from the bathroom that shares a
  wall line with a shaft. Fixtures sit on the wet wall; plumbing runs in lanes parallel to it.
- Every system has its own elevation band in the ceiling plenum (BANDS); vertical drops of one system
  are nudged off horizontal runs of the others before placement. Drains of level k run in the
  ceiling of level k-1 inside the wet zone only.
- Risers use one x,y per shaft for every level (taken from the lowest level where the shaft exists).
- Sizes: engine/mep.py (Hunter curve + DN by velocity, DFU tables, vent rule, equal-friction ducts,
  sprinkler hazard spacing/coverage). Everything else is an assumption listed in the output.
Outputs: building_model.json (docs/specs/building_model_schema.md), model.ifc (bim.py), elements.json,
clash report (clash.py), per-level coordination DXF + PDF, BOQ xlsx (quantities.py), estimate (cost.py).
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import math
import sys
import time
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine import bim, clash, cost, mep, quantities  # noqa: E402
from engine.blueprint import plan_png, validate_blueprint  # noqa: E402
from engine.common import DRAFT_STAMP, UNVERIFIED, check_family  # noqa: E402

# ------------------------------------------------------------------ systems, bands, sizes
SYSTEMS = {  # name: abbreviation, segment kind, DXF ACI colour, RGB, legend label
    "cold_water": ("CW", "pipe", 5, "#1f77b4", "Domestic cold water"),
    "hot_water": ("HW", "pipe", 1, "#d62728", "Domestic hot water"),
    "drainage": ("DR", "pipe", 34, "#8c564b", "Drainage (DWV soil/waste)"),
    "vent": ("V", "pipe", 52, "#9c9c00", "Vent (DWV)"),
    "supply_air": ("SA", "duct", 4, "#17becf", "Supply air"),
    "return_air": ("RA", "duct", 3, "#2ca02c", "Return air"),
    "exhaust": ("EX", "duct", 6, "#9467bd", "Exhaust (bath, hood, dryer)"),
    "sprinkler": ("SP", "pipe", 221, "#e6007e", "Sprinkler"),
    "standpipe": ("SD", "pipe", 14, "#7f0000", "Standpipe / FDC"),
    "electrical": ("EL", "conduit", 30, "#ff7f0e", "Electrical (conduit)"),
    "fire_alarm": ("FA", "conduit", 42, "#b8860b", "Fire alarm"),
}
SEG_IFC = {"pipe": "IfcPipeSegment", "duct": "IfcDuctSegment", "conduit": "IfcCableCarrierSegment"}
DEV_IFC = {"smoke_detector": "IfcSensor", "sprinkler": "IfcFireSuppressionTerminal",
           "pull_station": "IfcAlarm", "receptacle": "IfcOutlet", "light": "IfcLightFixture",
           "switch": "IfcSwitchingDevice", "panel": "IfcElectricDistributionBoard", "hose_valve": "IfcValve",
           "fdc": "IfcFireSuppressionTerminal", "register": "IfcAirTerminal", "exhaust_fan": "IfcFan",
           "submeter": "IfcFlowMeter", "cleanout": "IfcPipeFitting", "hvac_unit": "IfcUnitaryEquipment"}
FIX_IFC = {"wc": "IfcSanitaryTerminal", "basin": "IfcSanitaryTerminal", "tub": "IfcSanitaryTerminal",
           "sink": "IfcSanitaryTerminal", "dishwasher": "IfcElectricAppliance", "washer": "IfcElectricAppliance",
           "dryer": "IfcElectricAppliance", "water_heater": "IfcTank", "shower": "IfcSanitaryTerminal"}
# fixture: (mep wsfu/dfu table key, drain outlet z, CW z, HW z, min trap DN, box w,d,h [m])
FIXTURES = {
    "wc": ("wc_tank", 0.05, 0.25, None, 100, (0.40, 0.70, 0.80)),
    "basin": ("lavatory", 0.45, 0.55, 0.55, 40, (0.50, 0.45, 0.85)),
    "tub": ("bathtub", 0.05, 0.75, 0.75, 40, (0.75, 1.50, 0.55)),
    "sink": ("kitchen_sink", 0.50, 0.60, 0.60, 40, (0.60, 0.50, 0.90)),
    "dishwasher": ("dishwasher", 0.30, None, 0.30, 40, (0.60, 0.60, 0.85)),
    "washer": ("washing_machine", 0.60, 1.00, 1.00, 50, (0.60, 0.60, 0.85)),
    "water_heater": (None, 0.30, 1.50, 1.50, 32, (0.55, 0.55, 1.50)),
    "dryer": (None, None, None, None, None, (0.60, 0.60, 0.85)),
}
VENTED = {"wc", "basin", "tub", "shower", "sink", "dishwasher", "washer"}
# centreline elevation above finished floor (m) per system in the ceiling plenum
BANDS = {"ceiling": 2.40, "head": 2.43, "vent": 2.465, "exhaust": 2.50, "supply": 2.52, "hw": 2.54,
         "cw": 2.60, "fa": 2.645, "el": 2.675, "spk": 2.715, "spk_main": 2.735, "stair_spk": 2.90}
OD_MM = {15: 21.3, 20: 26.9, 25: 33.7, 32: 42.4, 40: 48.3, 50: 60.3, 65: 76.1, 80: 88.9, 100: 114.3,
         125: 139.7, 150: 168.3, 200: 219.1}
HABITABLE = {"living", "bedroom", "kitchen", "dining"}
CORE_TYPES = {"stair", "elevator", "shaft"}
NO_SPRINKLER = {"shaft", "elevator", "exterior"}
CONN_GAP = 0.09   # m: gap left where one system tees into another (riser surface + clearance)
CONDUIT_MM = {"branch": 20, "feeder": 32, "riser": 50, "fa": 20}
ASSUMED_LPS = {"bath_fan": 30.0, "hood": 75.0}

BASE_ASSUMPTIONS = [
    "Concept auto-routing for coordination only: orthogonal runs, no fittings, hangers, insulation or access zones.",
    "Each system has a fixed plenum elevation band above finished floor (m): " +
    ", ".join(f"{k} {v}" for k, v in BANDS.items()) + "; suspended ceiling at 2.40 m.",
    "Drains of level k run in the ceiling of level k-1 inside the wet zone; slab-on-grade drains run below L1 slab.",
    "Drain slope 2% below DN80, 1% at DN80 and above; trap sizes not below the typical minimum per fixture "
    "(WC DN100, washer DN50, others DN40) — verify with the adopted plumbing code (clause to be verified).",
    "Pipe outside diameters from a typical steel OD table (OD_MM); PVC/PEX/copper ODs differ — confirm materials.",
    "Separate cold/hot WSFU taken as 3/4 of the total WSFU for fixtures with both supplies (typical practice).",
    "Water heater per unit (electric storage), drained by its T&P / pan drain; no hot-water riser.",
    "Risers: one x,y per shaft for all levels (from the lowest level where the shaft exists).",
    "DWV stack sized with the building-drain DFU table (2% slope) as a proxy for the stack table; vent stack by "
    "the half-diameter rule (engine/mep.py) — verify.",
    "Sprinkler head spacing/coverage from engine/mep.py HAZARD table for the brief hazard class; branch lines "
    "DN25, unit cross-mains DN32, corridor main DN65, stair lines DN32 (pipe-schedule sizes) — hydraulic "
    "calculation required.",
    "Combined standpipe / sprinkler riser in the stair; one hose valve per level at the stair landing; FDC on "
    "the facade at ground level fed below the L1 slab.",
    "Supply ducts sized by equal friction 1.0 Pa/m (engine/mep.py) with height limited to 200 mm; bath fan "
    f"{ASSUMED_LPS['bath_fan']} L/s, kitchen hood {ASSUMED_LPS['hood']} L/s, dryer duct DN100 to the facade.",
    "Electrical: one panel per unit near the entrance, conduit 20 mm branch / 32 mm feeder / 50 mm riser "
    "bundle; receptacles by the perimeter rule (max 3.6 m apart along walls, typical) — not a load schedule.",
    "Fire alarm: smoke detector in every bedroom and in the space outside each bedroom door; pull station "
    "within 1.5 m of every exit door on every level (typical) — verify with NFPA 72 / local code.",
    "Clash set = walls, slabs, stair landings, all MEP segments and sprinkler heads; fixtures, devices, doors, "
    "windows and stair flights are excluded (connection points / architecture).",
    "MEP crossing a wall or slab through its full thickness is listed as a penetration (sleeve / firestop), "
    "not a clash.",
]


def od_m(dn) -> float:
    return OD_MM.get(int(round(dn)), float(dn) * 1.1) / 1000.0


def r3(v):
    return round(float(v), 3)


# ------------------------------------------------------------------ small geometry helpers
def rect_of(poly):
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    return [min(xs), max(xs), min(ys), max(ys)]


def rect_poly(r):
    x0, x1, y0, y1 = r
    return [[r3(x0), r3(y0)], [r3(x1), r3(y0)], [r3(x1), r3(y1)], [r3(x0), r3(y1)]]


def in_rect(p, r, tol=1e-6):
    return r[0] - tol <= p[0] <= r[1] + tol and r[2] - tol <= p[1] <= r[3] + tol


def rect_tiles(outer, holes):
    """Rectangles covering `outer` minus `holes` (all axis-aligned)."""
    x0, x1, y0, y1 = outer
    xs = sorted({x0, x1} | {v for h in holes for v in h[:2] if x0 < v < x1})
    ys = sorted({y0, y1} | {v for h in holes for v in h[2:] if y0 < v < y1})
    rows = []
    for j in range(len(ys) - 1):
        cy = (ys[j] + ys[j + 1]) / 2
        strips, start = [], None
        for i in range(len(xs) - 1):
            cx = (xs[i] + xs[i + 1]) / 2
            filled = not any(in_rect((cx, cy), h, -1e-9) for h in holes)
            if filled and start is None:
                start = xs[i]
            if not filled and start is not None:
                strips.append((start, xs[i]))
                start = None
        if start is not None:
            strips.append((start, xs[-1]))
        rows.append((ys[j], ys[j + 1], strips))
    tiles, open_ = [], {}
    for ya, yb, strips in rows:
        nxt = {}
        for s in strips:
            if s in open_:
                nxt[s] = (open_[s][0], yb)
            else:
                nxt[s] = (ya, yb)
        for s, (a, b) in open_.items():
            if s not in nxt or nxt[s][0] != a:
                tiles.append([s[0], s[1], a, b])
        open_ = nxt
    tiles += [[s[0], s[1], a, b] for s, (a, b) in open_.items()]
    return tiles


class Frame:
    """Unit frame: a = perpendicular to the wet wall (into the bathroom), b = along it (shaft -> bath)."""

    def __init__(self, ax, origin, sa, sb):
        self.ax, self.o, self.sa, self.sb = ax, origin, sa, sb

    def g(self, a, b):
        p = [0.0, 0.0]
        p[self.ax] = self.o[self.ax] + self.sa * a
        p[1 - self.ax] = self.o[1 - self.ax] + self.sb * b
        return [r3(p[0]), r3(p[1])]

    def l(self, x, y):
        p = (x, y)
        return ((p[self.ax] - self.o[self.ax]) * self.sa, (p[1 - self.ax] - self.o[1 - self.ax]) * self.sb)

    def rect(self, r):
        (a0, b0), (a1, b1) = self.l(r[0], r[2]), self.l(r[1], r[3])
        return [min(a0, a1), max(a0, a1), min(b0, b1), max(b0, b1)]


def frame_from(shaft_r, bath_r):
    """Frame from a shaft and a bathroom sharing a wall line; None if they do not."""
    S = (shaft_r[:2], shaft_r[2:])
    B = (bath_r[:2], bath_r[2:])
    for ax in (0, 1):
        ot = 1 - ax
        for sv in S[ax]:
            for bv in B[ax]:
                if abs(sv - bv) > 0.05:
                    continue
                if abs(B[ot][0] - S[ot][1]) < 0.35 or abs(B[ot][1] - S[ot][0]) < 0.35:
                    sa = 1 if sum(B[ax]) / 2 > sv else -1
                    sb = 1 if sum(B[ot]) / 2 > sum(S[ot]) / 2 else -1
                    o = [0.0, 0.0]
                    o[ax] = sv
                    o[ot] = S[ot][0] if sb > 0 else S[ot][1]
                    return Frame(ax, o, sa, sb)
    return None


class BoxIndex:
    """Uniform 1 m grid over element boxes for quick 'is this spot free' queries."""

    def __init__(self, cell=1.0):
        self.cell, self.grid = cell, {}

    def _keys(self, mn, mx):
        c = self.cell
        for i in range(int(math.floor(mn[0] / c)), int(math.floor(mx[0] / c)) + 1):
            for j in range(int(math.floor(mn[1] / c)), int(math.floor(mx[1] / c)) + 1):
                yield i, j

    def add(self, mn, mx, system, kind):
        rec = (mn, mx, system, kind)
        for k in self._keys(mn, mx):
            self.grid.setdefault(k, []).append(rec)

    def hit(self, mn, mx, system, clr=0.06):
        for k in self._keys(mn, mx):
            for bmn, bmx, s, kind in self.grid.get(k, []):
                if s == system:
                    continue
                c = 0.0 if kind == "structure" else (0.09 if kind in ("duct", "device") else clr)
                if all(min(mx[i] + (c if i < 2 else 0), bmx[i]) - max(mn[i] - (c if i < 2 else 0), bmn[i]) > 1e-6
                       for i in range(3)):
                    return True
        return False


# ------------------------------------------------------------------ sample building
def sample_brief() -> dict:
    return {"project": "DEMO_5storey_apartments", "use": "residential", "storeys": 5, "units_per_floor": 4,
            "code_family": "US", "jurisdiction": "US_generic", "floor_to_floor_m": 3.2,
            "slab_thickness_mm": 200, "sprinkler_hazard": "LH",
            "plans": [f"L{k}_blueprint.json" for k in range(1, 6)],
            "site": {"note": "DEMO site data — not a real plot; replace with survey / meetbrief",
                     "plot_polygon_m": [[-8, -10], [32, -10], [32, 25], [-8, 25]], "front_edge_indices": [0],
                     "lowest_original_ground_m": 0.0, "fire_access_points_m": [[11.0, -8.0]],
                     "pools": [], "outbuildings": []},
            "assumptions": ["Sample brief generated by route_mep.py sample-plans (demo, not a real project)."]}


# unit template in the unit frame (a from the wet wall, b from the corridor), metres
UNIT_ROOMS = [("HALL", "hall", (1.2, 6.4, 0.0, 1.2)), ("BATH", "bathroom", (0.0, 2.2, 1.2, 3.6)),
              ("MECH", "mechanical", (2.2, 3.4, 1.2, 3.6)), ("KIT", "kitchen", (0.0, 3.4, 3.6, 6.6)),
              ("LIV", "living", (3.4, 6.4, 1.2, 6.6)), ("BED1", "bedroom", (6.4, 9.5, 3.3, 6.6)),
              ("BED2", "bedroom", (6.4, 9.5, 0.0, 3.3))]
UNIT_SHAFT = (0.0, 1.2, 0.0, 1.2)
UNIT_WALLS = [("WSH1", (1.2, 0.0), (1.2, 1.2), 150, 1), ("WSH2", (0.0, 1.2), (1.2, 1.2), 150, 1),
              ("WP1", (1.2, 1.2), (6.4, 1.2), 100, 0), ("WP2", (2.2, 1.2), (2.2, 3.6), 100, 0),
              ("WP3", (0.0, 3.6), (3.4, 3.6), 100, 0), ("WP4", (3.4, 1.2), (3.4, 3.6), 100, 0),
              ("WP5", (6.4, 0.0), (6.4, 6.6), 100, 0), ("WP6", (6.4, 3.3), (9.5, 3.3), 100, 0)]
# door: id, wall, (a,b) centre, width m, from room, to room, swing
UNIT_DOORS = [("DBATH", "WP1", (1.7, 1.2), 0.8, "HALL", "BATH", "out"),
              ("DMECH", "WP1", (2.8, 1.2), 0.8, "HALL", "MECH", "out"),
              ("DLIV", "WP1", (4.9, 1.2), 0.9, "HALL", "LIV", "out"),
              ("DBED2", "WP5", (6.4, 0.6), 0.8, "HALL", "BED2", "out"),
              ("DBED1", "WP5", (6.4, 4.05), 0.8, "LIV", "BED1", "out")]   # kitchen open to living (no door)
# window: id, room, (a,b), width, height, sill, egress, which exterior ("b" = far b edge, "a" = far a edge)
UNIT_WINDOWS = [("WBED1", "BED1", (7.95, 6.6), 1.2, 1.2, 0.6, True, "b"),
                ("WBED2", "BED2", (9.5, 1.65), 1.2, 1.2, 0.6, True, "a"),
                ("WLIV", "LIV", (4.9, 6.6), 1.8, 1.5, 0.6, False, "b"),
                ("WKIT", "KIT", (1.3, 6.6), 0.6, 1.0, 1.1, False, "b")]
UNIT_FRAMES = {"U1": (0, [9.5, 6.6], -1, -1), "U2": (0, [9.5, 8.4], -1, 1),
               "U3": (0, [14.5, 8.4], 1, 1), "U4": (0, [14.5, 6.6], 1, -1)}


def sample_plans(out_dir: Path, brief: dict | None = None) -> dict:
    """Write brief.json, L1..L5 blueprint JSON and DRAFT plan PNGs for the 5-storey demo building."""
    brief = {**sample_brief(), **(brief or {})}
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    W, D, ftf = 24.0, 15.0, float(brief["floor_to_floor_m"])
    n = int(brief["storeys"])
    brief["plans"] = [f"L{k}_blueprint.json" for k in range(1, n + 1)]
    files = []
    for k in range(1, n + 1):
        lid, sheet = f"L{k}", f"A-10{k}"
        bp = {"project": brief["project"], "stamp": DRAFT_STAMP, "sheets": [sheet], "uncertain": [],
              "assumptions": ["Demo geometry generated by route_mep.py (not from a real drawing).",
                              "Walls on centrelines: exterior/corridor/core 200 mm, shaft 150 mm, partitions "
                              "100 mm.", "Rooms carry type and unit for MEP routing."],
              "levels": [{"id": lid, "name": lid, "elevation_m": round((k - 1) * ftf, 3), "height_m": ftf,
                          "source_sheet": sheet, "confidence": "high"}],
              "grids": [], "rooms": [], "walls": [], "openings": [], "dimensions": [], "columns": [],
              "beams": [], "notes": [{"id": "N1", "text": "Typical floor, 4 x 2-bed/1-bath units",
                                      "source_sheet": sheet, "confidence": "high"}],
              "slabs": [{"id": f"{lid}-SLAB", "polygon_m": rect_poly((0, W, 0, D)),
                         "thickness_mm": brief["slab_thickness_mm"], "level": lid,
                         "source_sheet": sheet, "confidence": "high"}]}

        def room(rid, name, typ, r, unit=None):
            d = {"id": rid, "name": name, "type": typ, "polygon_m": rect_poly(r), "source_sheet": sheet,
                 "confidence": "high"}
            if unit:
                d["unit"] = unit
            bp["rooms"].append(d)

        def wall(wid, a, b, t, rating=0):
            bp["walls"].append({"id": f"{lid}-{wid}", "start_m": [r3(a[0]), r3(a[1])],
                                "end_m": [r3(b[0]), r3(b[1])], "thickness_mm": t, "height_m": ftf,
                                "level": lid, "fire_rating_h": rating, "source_sheet": sheet,
                                "confidence": "high"})

        def opening(oid, typ, wid, at, width, height, **kw):
            w = next(x for x in bp["walls"] if x["id"] == f"{lid}-{wid}") if wid else None
            off = None
            if w:
                off = r3(math.dist(w["start_m"], at))
            bp["openings"].append({"id": f"{lid}-{oid}", "type": typ, "wall_id": w["id"] if w else None,
                                   "offset_m": off, "at_m": [r3(at[0]), r3(at[1])], "width_m": width,
                                   "height_m": height, "source_sheet": sheet, "confidence": "high", **kw})

        for wid, a, b in (("EXT-S", (0, 0), (W, 0)), ("EXT-E", (W, 0), (W, D)), ("EXT-N", (W, D), (0, D)),
                          ("EXT-W", (0, D), (0, 0))):
            wall(wid, a, b, 200, 0)
        wall("CORR-S", (0, 6.6), (W, 6.6), 200, 1)
        wall("CORR-N", (0, 8.4), (W, 8.4), 200, 1)
        wall("CORE-W1", (9.5, 0), (9.5, 6.6), 200, 2)
        wall("CORE-W2", (9.5, 8.4), (9.5, D), 200, 1)
        wall("CORE-E1", (14.5, 0), (14.5, 6.6), 200, 2)
        wall("CORE-E2", (14.5, 8.4), (14.5, D), 200, 1)
        wall("STAIR-E", (12.1, 0), (12.1, 6.6), 200, 2)
        wall("ELEV-S", (12.1, 4.2), (14.5, 4.2), 200, 2)
        room("CORR", "Corridor", "corridor", (0, W, 6.6, 8.4))
        room("SERV", "Services / storage", "service", (9.5, 14.5, 8.4, D))
        room("STAIR1", "Stair 1", "stair", (9.5, 12.1, 0, 6.6))
        room("ELEV1", "Elevator", "elevator", (12.1, 14.5, 4.2, 6.6))
        room("SH-C", "Spare services shaft", "shaft", (12.1, 14.5, 0, 4.2))
        opening("DSTAIR", "door", "CORR-S", (10.8, 6.6), 1.0, 2.1, from_room="CORR", to_room="STAIR1",
                swing="out", exit=True)
        opening("DELEV", "door", "CORR-S", (13.3, 6.6), 1.0, 2.1, from_room="CORR", to_room="ELEV1",
                swing="in", exit=False)
        opening("DSERV", "door", "CORR-N", (12.0, 8.4), 1.0, 2.1, from_room="CORR", to_room="SERV",
                swing="out", exit=False)
        if k == 1:
            opening("DEXW", "door", "EXT-W", (0, 7.5), 1.0, 2.1, from_room="CORR", to_room="EXTERIOR",
                    swing="out", exit=True)
            opening("DEXE", "door", "EXT-E", (W, 7.5), 1.0, 2.1, from_room="CORR", to_room="EXTERIOR",
                    swing="out", exit=True)
        for u, (ax, o, sa, sb) in UNIT_FRAMES.items():
            fr = Frame(ax, o, sa, sb)
            room(f"SH-{u}", f"Shaft {u}", "shaft", rect_of([fr.g(*UNIT_SHAFT[0::2]), fr.g(*UNIT_SHAFT[1::2])]))
            for rid, typ, r in UNIT_ROOMS:
                room(f"{u}-{rid}", f"{u} {rid.title()}", typ,
                     rect_of([fr.g(r[0], r[2]), fr.g(r[1], r[3])]), unit=u)
            for wid, a, b, t, rating in UNIT_WALLS:
                wall(f"{u}-{wid}", fr.g(*a), fr.g(*b), t, rating)
            corr_wall = "CORR-S" if sb < 0 else "CORR-N"
            opening(f"{u}-DENTRY", "door", corr_wall, fr.g(1.9, 0.0), 0.95, 2.1, from_room=f"{u}-HALL",
                    to_room="CORR", swing="in", exit=False)
            for did, wid, ab, wdt, f_, t_, sw in UNIT_DOORS:
                opening(f"{u}-{did}", "door", f"{u}-{wid}" if wid else None, fr.g(*ab), wdt, 2.1,
                        from_room=f"{u}-{f_}", to_room=f"{u}-{t_}", swing=sw, exit=False)
            for wiid, rid, ab, wdt, hgt, sill, egress, side in UNIT_WINDOWS:
                p = fr.g(*ab)
                if side == "b":
                    ext = "EXT-S" if p[1] < 1e-6 else "EXT-N"
                else:
                    ext = "EXT-W" if p[0] < 1e-6 else "EXT-E"
                opening(f"{u}-{wiid}", "window", ext, p, wdt, hgt, room=f"{u}-{rid}", sill_m=sill,
                        egress=egress, openable_area_m2=round(wdt * hgt * 0.5, 3))
        rep = validate_blueprint(bp)
        if not rep["valid"]:
            raise ValueError(f"sample blueprint invalid: {rep['errors'][:5]}")
        p = out_dir / f"{lid}_blueprint.json"
        p.write_text(json.dumps(bp, indent=2))
        plan_png(bp, out_dir / f"{lid}_plan.png", level=lid)
        files += [p.name, f"{lid}_plan.png"]
    (out_dir / "brief.json").write_text(json.dumps(brief, indent=2))
    return {"stamp": DRAFT_STAMP, "brief": str(out_dir / "brief.json"), "files": files + ["brief.json"]}


# ------------------------------------------------------------------ the router
class Router:
    def __init__(self, brief: dict, plans: list[dict], progress=True):
        self.brief = brief
        self.family = check_family(brief.get("code_family", "US"))
        self.progress = progress
        self.assumptions = list(BASE_ASSUMPTIONS) + list(brief.get("assumptions", []))
        self.required = []
        self.segments, self.devices, self.fixtures = [], [], []
        self.conn: dict = {}
        self.ids: set = set()
        self.counter: dict = {}
        self.index = BoxIndex()
        self.riser_xy = {}
        self.slab_t = float(brief.get("slab_thickness_mm", 200)) / 1000.0
        self._load_architecture(plans)
        haz = brief.get("sprinkler_hazard", "LH")
        if haz not in mep.HAZARD[self.family]:
            self.required.append(f"sprinkler_hazard (one of {list(mep.HAZARD[self.family])})")
            haz = "LH"
        _, _, self.spk_cov, self.spk_S, _ = mep.HAZARD[self.family][haz]
        self.hazard = haz

    # ---------------------------------------------------------------- ids and elements
    def nid(self, prefix):
        n = self.counter.get(prefix, 0) + 1
        self.counter[prefix] = n
        sid = f"{prefix}-{n:03d}"
        while sid in self.ids:
            n += 1
            self.counter[prefix] = n
            sid = f"{prefix}-{n:03d}"
        self.ids.add(sid)
        return sid

    def seg(self, system, role, a, b, size, level, frm=None, to=None, slope=None, prefix=None, sid=None,
            props=None):
        abbr, kind = SYSTEMS[system][:2]
        sid = sid or self.nid(prefix or f"{abbr}-{level}")
        self.ids.add(sid)
        s = {"id": sid, "system": system, "kind": kind, "role": role, "start_m": [r3(v) for v in a],
             "end_m": [r3(v) for v in b], "size_mm": size, "from": frm, "to": to, "level": level}
        if slope is not None:
            s["slope_pct"] = slope
        if props:
            s["props"] = props
        self.segments.append(s)
        box = seg_box(s)
        self.index.add(box["min_m"], box["max_m"], system, kind)
        return sid

    def path(self, system, role, pts, size, level, frm=None, to=None, prefix=None, props=None):
        """Chain of orthogonal segments through 3D points; returns ids (from/to chained)."""
        pts = [list(p) for p in pts]
        fixed = [pts[0]]
        for p in pts[1:]:
            q = fixed[-1]
            diff = [abs(p[i] - q[i]) > 1e-6 for i in range(3)]
            if sum(diff) > 1:
                if diff[2]:
                    fixed.append([q[0], q[1], p[2]])
                    q = fixed[-1]
                if abs(p[0] - q[0]) > 1e-6 and abs(p[1] - q[1]) > 1e-6:
                    fixed.append([p[0], q[1], q[2]])
            fixed.append(p)
        ids, prev = [], frm
        legs = [(p, q) for p, q in zip(fixed[:-1], fixed[1:]) if math.dist(p, q) > 1e-6]
        for i, (p, q) in enumerate(legs):
            sz = size
            sid = self.seg(system, role, p, q, sz, level, frm=prev, prefix=prefix, props=props)
            if ids:
                self.set_to(ids[-1], sid)
            ids.append(sid)
            prev = sid
        if ids:
            self.set_to(ids[-1], to)
        return ids

    def set_to(self, sid, target):
        if sid is None:
            return
        for s in reversed(self.segments):
            if s["id"] == sid:
                s["to"] = target
                return

    def device(self, typ, system, level, at, props=None, space=None, did=None, box=(0.12, 0.12, 0.08)):
        did = did or self.nid(f"{SYSTEMS[system][0]}-{level}-{typ[:3].upper()}")
        self.ids.add(did)
        d = {"id": did, "level": level, "space": space or self.locate(level, at), "type": typ,
             "system": system, "at_m": [r3(v) for v in at], "props": props or {}}
        d["props"].setdefault("box_m", list(box))
        self.devices.append(d)
        if typ in ("light", "smoke_detector", "register", "sprinkler", "exhaust_fan"):
            w, dd, h = box
            self.index.add([at[0] - w / 2, at[1] - dd / 2, at[2] - h / 2],
                           [at[0] + w / 2, at[1] + dd / 2, at[2] + h / 2], f"dev-{system}", "device")
        return did

    def fixture(self, typ, level, unit, at, space, z):
        key = FIXTURES[typ][0]
        wsfu = mep.table_str("wsfu").get(key, 0.0) if key else 0.0
        dfu = mep.table_str("dfu").get(key, 0.0) if key else 0.0
        spec = FIXTURES[typ]
        both = spec[2] is not None and spec[3] is not None
        cold = wsfu * 0.75 if both else (wsfu if spec[2] is not None else 0.0)
        hot = wsfu * 0.75 if both else (wsfu if spec[3] is not None else 0.0)
        fid = f"{level}-{unit}-{typ.upper()}"
        self.ids.add(fid)
        self.fixtures.append({"id": fid, "level": level, "space": space, "type": typ,
                              "at_m": [r3(at[0]), r3(at[1])], "dfu": dfu, "wsfu_cold": round(cold, 3),
                              "wsfu_hot": round(hot, 3), "z_m": r3(z), "unit": unit})
        self.conn[fid] = {"fixture": fid, "supply": []}
        return fid

    def locate(self, level, at):
        best = None
        for s in self.spaces_by_level.get(level, []):
            r = s["_rect"]
            if in_rect(at, r, 1e-6):
                a = (r[1] - r[0]) * (r[3] - r[2])
                if best is None or a < best[0]:
                    best = (a, s["id"])
        return best[1] if best else None

    def free_drop(self, level, xy, z0, z1, r, system, cands, region=None):
        """First candidate xy (list of offsets) whose vertical drop box is clear of other systems."""
        for dx, dy in cands:
            p = (xy[0] + dx, xy[1] + dy)
            if region and not in_rect(p, region):
                continue
            mn = [p[0] - r, p[1] - r, min(z0, z1)]
            mx = [p[0] + r, p[1] + r, max(z0, z1)]
            if not self.index.hit(mn, mx, system):
                return [r3(p[0]), r3(p[1])]
        self.nudge_fail = getattr(self, "nudge_fail", 0) + 1
        return [r3(xy[0]), r3(xy[1])]

    # ---------------------------------------------------------------- architecture
    def _load_architecture(self, plans):
        self.levels, self.spaces, self.walls, self.doors, self.windows = [], [], [], [], []
        self.spaces_by_level, cores, self.slab_src = {}, {}, {}
        for bp in sorted(plans, key=lambda b: b["levels"][0]["elevation_m"]):
            lv = bp["levels"][0]
            lid = lv.get("id") or lv["name"]
            self.levels.append({"id": lid, "name": lv.get("name", lid), "elevation_m": float(lv["elevation_m"]),
                                "height_m": float(lv.get("height_m") or self.brief.get("floor_to_floor_m") or 0)})
            if not lv.get("height_m") and not self.brief.get("floor_to_floor_m"):
                self.required.append(f"{lid}: level height_m / brief floor_to_floor_m")
            for rm in bp.get("rooms", []):
                typ = (rm.get("type") or guess_type(rm.get("name", ""))).lower()
                r = rect_of(rm["polygon_m"])
                if len(rm["polygon_m"]) != 4:
                    self.assumptions.append(f"{lid}-{rm['id']}: non-rectangular room approximated by its bbox")
                if typ in CORE_TYPES:
                    c = cores.setdefault(rm["id"], {"id": rm["id"], "type": typ, "polygon_m": rect_poly(r),
                                                    "levels": [], "enclosure_rating_h": None, "_rect": r})
                    c["levels"].append(lid)
                    if typ == "stair":
                        self._add_space(lid, rm, typ, r)
                    continue
                self._add_space(lid, rm, typ, r)
            for w in bp.get("walls", []):
                self.walls.append({"id": w["id"], "level": lid, "start_m": w["start_m"], "end_m": w["end_m"],
                                   "thickness_mm": w["thickness_mm"], "height_m": w["height_m"],
                                   "fire_rating_h": w.get("fire_rating_h", 0)})
            for o in bp.get("openings", []):
                at = o.get("at_m") or self._opening_at(bp, o)
                if o["type"] == "door":
                    fs = self._sid(lid, o.get("from_room"))
                    ts = self._sid(lid, o.get("to_room"))
                    self.doors.append({"id": o["id"], "level": lid, "wall": o.get("wall_id"), "at_m": at,
                                       "width_mm": round(o["width_m"] * 1000), "swing": o.get("swing"),
                                       "from_space": fs, "to_space": ts, "exit": bool(o.get("exit"))})
                elif o["type"] == "window":
                    self.windows.append({"id": o["id"], "level": lid, "space": self._sid(lid, o.get("room")),
                                         "at_m": at, "width_mm": round(o["width_m"] * 1000),
                                         "height_mm": round(o["height_m"] * 1000),
                                         "sill_mm": round(o["sill_m"] * 1000) if o.get("sill_m") is not None
                                         else None, "openable_area_m2": o.get("openable_area_m2"),
                                         "egress": bool(o.get("egress"))})
            self.slab_src[lid] = [rect_of(s["polygon_m"]) for s in bp.get("slabs", [])]
        for c in cores.values():
            walls = [w for w in self.walls if w["level"] == c["levels"][0]]
            ratings = [w.get("fire_rating_h", 0) for w in walls if seg_on_rect(w, c["_rect"])]
            c["enclosure_rating_h"] = max(ratings) if ratings else None
            if c["enclosure_rating_h"] is None:
                self.required.append(f"core {c['id']}: enclosure fire rating")
        self.cores = list(cores.values())
        self.level_ids = [lv["id"] for lv in self.levels]
        self.elev = {lv["id"]: lv["elevation_m"] for lv in self.levels}
        self.height = {lv["id"]: lv["height_m"] for lv in self.levels}
        n_brief = self.brief.get("storeys")
        if n_brief and int(n_brief) != len(self.levels):
            self.required.append(f"plans for all {n_brief} storeys (got {len(self.levels)} level plans)")

    def _sid(self, lid, rid):
        if rid in (None, "EXTERIOR"):
            return rid
        return f"{lid}-{rid}"

    def _opening_at(self, bp, o):
        w = next((x for x in bp["walls"] if x["id"] == o.get("wall_id")), None)
        if not w or o.get("offset_m") is None:
            return None
        (x0, y0), (x1, y1) = w["start_m"], w["end_m"]
        L = math.dist((x0, y0), (x1, y1)) or 1.0
        t = o["offset_m"] / L
        return [r3(x0 + (x1 - x0) * t), r3(y0 + (y1 - y0) * t)]

    def _add_space(self, lid, rm, typ, r):
        s = {"id": f"{lid}-{rm['id']}", "level": lid, "unit": rm.get("unit"), "type": typ,
             "name": rm.get("name", rm["id"]), "polygon_m": rect_poly(r),
             "area_m2": round((r[1] - r[0]) * (r[3] - r[2]), 2), "_rect": r, "_rid": rm["id"]}
        self.spaces.append(s)
        self.spaces_by_level.setdefault(lid, []).append(s)

    def z(self, lid, rel):
        return self.elev[lid] + rel

    def top_m(self):
        lv = self.levels[-1]
        return lv["elevation_m"] + lv["height_m"]

    # ---------------------------------------------------------------- unit frames
    def build_units(self):
        """Per level, per unit: frame, local room rects, shaft core."""
        self.units = []
        shafts = [c for c in self.cores if c["type"] == "shaft"]
        for lid in self.level_ids:
            by_unit: dict = {}
            for s in self.spaces_by_level.get(lid, []):
                if s.get("unit"):
                    by_unit.setdefault(s["unit"], []).append(s)
            for u, rooms in sorted(by_unit.items()):
                bath = next((s for s in rooms if s["type"] in ("bathroom", "bath")), None)
                if bath is None:
                    self.required.append(f"{lid}-{u}: no bathroom found — unit not routed")
                    continue
                fr, sh = None, None
                for c in shafts:
                    if lid not in c["levels"]:
                        continue
                    fr = frame_from(c["_rect"], bath["_rect"])
                    if fr:
                        sh = c
                        break
                if fr is None:
                    self.required.append(f"{lid}-{u}: no shaft sharing a wall line with the bathroom — "
                                         "confirm wet-wall / shaft position (unit not routed)")
                    continue
                loc = {s["_rid"].split("-", 1)[-1]: dict(s, local=fr.rect(s["_rect"])) for s in rooms}
                bytype: dict = {}
                for s in loc.values():
                    bytype.setdefault(s["type"], []).append(s)
                entry = next((d for d in self.doors if d["level"] == lid and d.get("to_space")
                              and d.get("from_space") in {s["id"] for s in rooms}
                              and d["to_space"] not in {s["id"] for s in rooms}), None)
                self.units.append({"level": lid, "unit": u, "frame": fr, "shaft": sh, "rooms": loc,
                                   "bytype": bytype, "S": fr.rect(sh["_rect"]), "entry": entry,
                                   "spaces": {s["id"] for s in rooms}})
        # risers: one frame per shaft (lowest level)
        self.shaft_frame = {}
        for U in self.units:
            self.shaft_frame.setdefault(U["shaft"]["id"], U)

    # ---------------------------------------------------------------- per-unit placement (local coords)
    def unit_points(self, U):
        """Fixture / equipment positions in the unit frame."""
        B = U["bytype"]["bathroom"][0]["local"] if "bathroom" in U["bytype"] else U["bytype"]["bath"][0]["local"]
        K = U["bytype"].get("kitchen", [None])[0]
        M = (U["bytype"].get("mechanical") or U["bytype"].get("laundry") or U["bytype"].get("hall") or [None])[0]
        if K is None:
            self.required.append(f"{U['level']}-{U['unit']}: no kitchen — kitchen fixtures not placed")
        if not U["bytype"].get("mechanical"):
            self.assumptions.append(f"{U['level']}-{U['unit']}: no mechanical/laundry room — AHU and water "
                                    "heater placed in the hall")
        a0 = B[0]
        pts = {"wc": (a0 + 0.42, B[2] + 0.55, B), "basin": (a0 + 0.42, B[2] + 1.25, B),
               "tub": (a0 + 0.42, B[3] - 0.40, B)}
        if K is not None:
            k = K["local"]
            pts.update({"sink": (k[0] + 1.2, k[2] + 0.35, k), "dishwasher": (k[0] + 1.75, k[2] + 0.35, k),
                        "washer": (a0 + 0.42, k[3] - 0.45, k), "range": (min(k[0] + 2.6, k[1] - 0.5),
                                                                       k[3] - 0.35, k)})
        if M is not None:
            m = M["local"]
            pts.update({"water_heater": (m[0] + 0.6, m[2] + 0.55, m), "ahu": (m[0] + 0.6, m[3] - 0.7, m)})
        return pts, B, K, M

    # ---------------------------------------------------------------- systems
    def route_all(self):
        t0 = time.time()
        self.build_units()
        self.cw_riser, self.dr_stack, self.v_stack, self.el_riser, self.fa_riser = {}, {}, {}, {}, {}
        self.route_risers()
        for U in self.units:
            self.route_dwv(U)
        for U in self.units:
            self.route_water(U)
        for U in self.units:
            self.route_hvac(U)
        self.route_fire_alarm()
        self.route_electrical()
        self.route_sprinklers()
        self.route_standpipe()
        self.route_services()
        self.check_connectivity()
        self.runtime_route_s = round(time.time() - t0, 2)

    # risers --------------------------------------------------------------------------------
    def route_risers(self):
        n = len(self.level_ids)
        wsfu_unit, dfu_unit = self.unit_loads()
        for sh_id, U in self.shaft_frame.items():
            fr, S = U["frame"], U["S"]
            served = [x for x in self.units if x["shaft"]["id"] == sh_id]
            lv_served = {x["level"] for x in served}
            pos = {"dr": fr.g(S[0] + 0.42, S[3] - 0.40), "v": fr.g(S[0] + 0.20, S[3] - 0.40),
                   "cw": fr.g(S[0] + 0.80, S[3] - 0.40), "el": fr.g(S[0] + 0.95, S[2] + 0.30),
                   "fa": fr.g(S[0] + 0.60, S[2] + 0.30)}
            self.riser_xy[sh_id] = pos
            top = self.top_m()
            for i, lid in enumerate(self.level_ids):
                e = self.elev[lid]
                above = [x for x in served if self.level_ids.index(x["level"]) >= i]
                last = i == n - 1
                # CW riser: band of this level to band of next (none on the top level)
                if not last:
                    w = sum(wsfu_unit for _ in above)
                    dn = size_supply(w)
                    self.cw_riser[(sh_id, lid)] = self.seg(
                        "cold_water", "riser", pos["cw"] + [e + BANDS["cw"]],
                        pos["cw"] + [self.elev[self.level_ids[i + 1]] + BANDS["cw"]], dn, lid,
                        sid=f"CW-R-{sh_id}-{lid}", props={"riser": f"CW-{sh_id}", "wsfu": round(w, 1)})
                    self.el_riser[(sh_id, lid)] = self.seg(
                        "electrical", "riser", pos["el"] + [e + BANDS["el"]],
                        pos["el"] + [self.elev[self.level_ids[i + 1]] + BANDS["el"]], CONDUIT_MM["riser"], lid,
                        sid=f"EL-R-{sh_id}-{lid}", props={"riser": f"EL-{sh_id}"})
                # DWV stack and vent stack
                d = sum(dfu_unit for _ in above)
                dn = max(100, mep.size_drain(d, 2.0, horizontal_branch=False)) if d else 100
                z0 = -0.9 if i == 0 else e - 0.6
                z1 = top + 0.5 if last else self.elev[self.level_ids[i + 1]] - 0.6
                self.dr_stack[(sh_id, lid)] = self.seg(
                    "drainage", "riser", pos["dr"] + [z0], pos["dr"] + [z1], dn, lid, sid=f"DR-STK-{sh_id}-{lid}",
                    props={"riser": f"DR-{sh_id}", "dfu": d, "stack_vent_through_roof": last})
                vz0 = -0.6 if i == 0 else e
                vz1 = top + 0.5 if last else self.elev[self.level_ids[i + 1]]
                self.v_stack[(sh_id, lid)] = self.seg(
                    "vent", "riser", pos["v"] + [vz0], pos["v"] + [vz1], mep.vent_size(dn), lid,
                    sid=f"V-STK-{sh_id}-{lid}", props={"riser": f"V-{sh_id}"})
                # cleanout at the stack on every level (+ base)
                self.device("cleanout", "drainage", lid, pos["dr"] + [e + 0.45 if i else -0.75],
                            props={"stack": f"DR-{sh_id}", "connected_to": self.dr_stack[(sh_id, lid)]},
                            did=f"CO-{sh_id}-{lid}", space=None)
            l1 = self.level_ids[0]
            vend = [pos["dr"][k] + (pos["v"][k] - pos["dr"][k]) / max(math.dist(pos["v"], pos["dr"]), 1e-6) * CONN_GAP * 1.3
                    for k in range(2)]
            self.seg("vent", "branch", pos["v"] + [-0.6], vend + [-0.6], mep.vent_size(100), l1,
                     frm=self.v_stack[(sh_id, l1)], to=self.dr_stack[(sh_id, l1)], prefix=f"V-{l1}-BASE")
            # building drain from stack base to 1.5 m outside the facade (far b side of the unit)
            ub = max(r["local"][3] for r in U["rooms"].values())
            total = sum(dfu_unit for _ in served)
            dn = max(100, mep.size_drain(total, 1.0, horizontal_branch=False))
            p0 = pos["dr"] + [-0.9]
            p1 = fr.g(S[0] + 0.42, ub + 1.5) + [-0.9 - 0.01 * (ub + 1.5 - (S[3] - 0.40))]
            self.seg("drainage", "main", p0, p1, dn, l1, frm=self.dr_stack[(sh_id, l1)],
                     to=f"SEWER-{sh_id}", slope=1.0, prefix=f"DR-{l1}-BLDG")
            self.required.append(f"sewer / septic connection point and invert for building drain from {sh_id} "
                                 "(site data)")
            if lv_served != set(self.level_ids):
                self.assumptions.append(f"shaft {sh_id} serves units on {sorted(lv_served)} only")

    def unit_loads(self):
        wt, dt = mep.table_str("wsfu"), mep.table_str("dfu")
        w = sum(wt[FIXTURES[t][0]] for t in FIXTURES if FIXTURES[t][0])
        d = sum(dt[FIXTURES[t][0]] for t in FIXTURES if FIXTURES[t][0])
        return w, d

    # DWV per unit ----------------------------------------------------------------------------
    def route_dwv(self, U):
        lid, u, fr, S = U["level"], U["unit"], U["frame"], U["S"]
        e = self.elev[lid]
        pts, B, K, M = self.unit_points(U)
        sh = U["shaft"]["id"]
        lane_d, lane_v = S[0] + 0.42, S[0] + 0.20
        stack_b = S[3] - 0.40
        fx = {}
        for typ in ("wc", "basin", "tub", "sink", "dishwasher", "washer", "water_heater"):
            if typ not in pts:
                continue
            a, b, _ = pts[typ]
            fx[typ] = self.fixture(typ, lid, u, fr.g(a, b), self.locate(lid, fr.g(a, b)),
                                   e + (FIXTURES[typ][1] or 0))
        if "washer" in pts:
            a, b, _ = pts["washer"]
            fx["dryer"] = self.fixture("dryer", lid, u, fr.g(a, b), self.locate(lid, fr.g(a, b)), e + 1.2)
        U["fx"], U["pts"] = fx, pts
        dt = mep.table_str("dfu")
        drained = [t for t in fx if t != "dryer"]
        nodes = [(t, pts[t][0], pts[t][1], dt.get(FIXTURES[t][0], 0.0) if FIXTURES[t][0] else 1.0) for t in drained]
        edges = tree_edges(lane_d, stack_b, nodes)
        for ed in edges:
            dn = mep.size_drain(ed["load"], None, horizontal_branch=True) if ed["load"] else 40
            dn = max(dn, 40, *[FIXTURES[k][4] for k in ed["keys"]])
            if "wc" in ed["keys"]:
                dn = max(dn, 100)
            ed["dn"], ed["slope"] = dn, (2.0 if dn < 80 else 1.0)
        zrel = {round_pt((lane_d, stack_b)): 0.0}
        for ed in sorted(edges, key=lambda x: x["depth"]):
            zrel[round_pt(ed["u"])] = zrel[round_pt(ed["d"])] + ed["slope"] / 100 * math.dist(ed["u"], ed["d"])
        top = max(zrel[round_pt(ed["u"])] + od_m(ed["dn"]) / 2 for ed in edges)
        shift = (e - self.slab_t - 0.03) - top
        zab = {k: v + shift for k, v in zrel.items()}
        low = min(zab[round_pt(ed["d"])] - od_m(ed["dn"]) / 2 for ed in edges)
        idx = self.level_ids.index(lid)
        if idx > 0:
            limit = self.elev[self.level_ids[idx - 1]] + BANDS["spk"] + od_m(25) / 2 + 0.025
            if low < limit - 1e-6:
                self.assumptions.append(f"{lid}-{u}: drainage reaches below the sprinkler band of the level below "
                                        f"({low:.3f} < {limit:.3f} m) — check plenum depth")
        eid = {id(ed): self.nid(f"DR-{lid}-{u}") for ed in edges}
        by_u = {round_pt(ed["u"]): ed for ed in edges}
        by_d: dict = {}
        for ed in edges:
            by_d.setdefault(round_pt(ed["d"]), []).append(ed)
        ta_id = {t: self.nid(f"DR-{lid}-{u}-TA") for t in drained}
        fx_at = {round_pt((pts[t][0], pts[t][1])): t for t in drained}
        for ed in edges:
            nxt = by_u.get(round_pt(ed["d"]))
            to = eid[id(nxt)] if nxt else self.dr_stack[(sh, lid)]
            t_here = fx_at.get(round_pt(ed["u"]))
            ups = by_d.get(round_pt(ed["u"]), [])
            frm = ta_id[t_here] if t_here else (eid[id(ups[0])] if ups else None)
            self.seg("drainage", "branch", fr.g(*ed["u"]) + [zab[round_pt(ed["u"])]],
                     fr.g(*ed["d"]) + [zab[round_pt(ed["d"])]], ed["dn"], lid, frm=frm, to=to, slope=ed["slope"],
                     sid=eid[id(ed)], props={"dfu": ed["load"]})
        vt_nodes = []
        for t in drained:
            fid = fx[t]
            a, b, _ = pts[t]
            ed = by_u.get(round_pt((a, b)))
            dn = FIXTURES[t][4]
            ta = self.seg("drainage", "trap_arm", fr.g(a, b) + [e + FIXTURES[t][1]],
                          fr.g(a, b) + [zab[round_pt((a, b))]], dn, lid, frm=fid,
                          to=eid[id(ed)] if ed else self.dr_stack[(sh, lid)], sid=ta_id[t])
            self.conn[fid]["drain"] = ta
            if t not in VENTED:
                continue
            on_lane = abs(a - lane_d) < 0.05
            va, vb = (lane_v, b) if on_lane else (a, b - 0.20)
            vz = e + max(FIXTURES[t][1], 0.2) + 0.1
            vc = self.seg("vent", "branch", fr.g(a, b) + [vz], fr.g(va, vb) + [vz], mep.vent_size(dn), lid,
                          frm=ta, prefix=f"V-{lid}-{u}")
            vr = self.seg("vent", "branch", fr.g(va, vb) + [vz], fr.g(va, vb) + [e + BANDS["vent"]],
                          mep.vent_size(dn), lid, frm=vc, prefix=f"V-{lid}-{u}")
            self.set_to(vc, vr)
            self.conn[fid]["vent"] = vc
            vt_nodes.append((t, va, vb, dn, vr))
        vedges = tree_edges(lane_v, stack_b, [(t, va, vb, dn) for t, va, vb, dn, _ in vt_nodes], load_max=True)
        vids = {id(ed): self.nid(f"V-{lid}-{u}") for ed in vedges}
        vby_u = {round_pt(ed["u"]): ed for ed in vedges}
        vby_d: dict = {}
        for ed in vedges:
            vby_d.setdefault(round_pt(ed["d"]), []).append(ed)
        riser_at = {round_pt((va, vb)): vr for _, va, vb, _, vr in vt_nodes}
        for ed in vedges:
            nxt = vby_u.get(round_pt(ed["d"]))
            ups = vby_d.get(round_pt(ed["u"]), [])
            frm = riser_at.get(round_pt(ed["u"])) or (vids[id(ups[0])] if ups else None)
            self.seg("vent", "branch", fr.g(*ed["u"]) + [e + BANDS["vent"]], fr.g(*ed["d"]) + [e + BANDS["vent"]],
                     mep.vent_size(ed["load"]), lid, frm=frm,
                     to=vids[id(nxt)] if nxt else self.v_stack[(sh, lid)], sid=vids[id(ed)])
        for _, va, vb, _, vr in vt_nodes:
            ed = vby_u.get(round_pt((va, vb)))
            self.set_to(vr, vids[id(ed)] if ed else self.v_stack[(sh, lid)])

    # CW / HW per unit -------------------------------------------------------------------------
    def route_water(self, U):
        lid, u, fr, S = U["level"], U["unit"], U["frame"], U["S"]
        e = self.elev[lid]
        pts, fx, sh = U["pts"], U["fx"], U["shaft"]["id"]
        lane_c, lane_h = S[0] + 0.60, S[0] + 0.70
        zc, zh = e + BANDS["cw"], e + BANDS["hw"]
        riser = self.cw_riser.get((sh, lid)) or self.cw_riser.get((sh, self.level_ids[self.level_ids.index(lid) - 1]))
        rp = (S[0] + 0.80, S[3] - 0.40)
        fixt = {f["id"]: f for f in self.fixtures}
        w_cold = sum(fixt[f]["wsfu_cold"] for f in fx.values())
        w_hot = sum(fixt[f]["wsfu_hot"] for f in fx.values())
        dn_unit = size_supply(w_cold + w_hot)
        sm_ab = (rp[0], S[3] - 0.20)
        t1 = self.seg("cold_water", "branch", fr.g(*rp) + [zc], fr.g(*sm_ab) + [zc], dn_unit, lid, frm=riser,
                      prefix=f"CW-{lid}-{u}")
        sm = self.device("submeter", "cold_water", lid, fr.g(*sm_ab) + [zc], space=None,
                         props={"unit": u, "connected_to": t1, "wsfu": round(w_cold + w_hot, 2)},
                         did=f"SM-{lid}-{u}")
        self.set_to(t1, sm)
        m0 = (rp[0], S[3] + 0.15)
        t2 = self.seg("cold_water", "branch", fr.g(*sm_ab) + [zc], fr.g(*m0) + [zc], dn_unit, lid, frm=sm,
                      prefix=f"CW-{lid}-{u}")
        # water heater feed
        wh = pts.get("water_heater")
        cw_nodes, hw_nodes = [], []
        for t, fid in fx.items():
            if t in ("dryer", "water_heater"):
                continue
            a, b, _ = pts[t]
            on_lane = abs(a - (S[0] + 0.42)) < 0.05
            f = fixt[fid]
            if f["wsfu_cold"] > 0:
                cw_nodes.append((fid, lane_c if on_lane else a - 0.12, b if on_lane else b - 0.10, f["wsfu_cold"]))
            if f["wsfu_hot"] > 0:
                hw_nodes.append((fid, lane_h if on_lane else a + 0.05, b if on_lane else b + 0.10, f["wsfu_hot"]))
        lane0 = self.seg("cold_water", "branch", fr.g(*m0) + [zc], fr.g(lane_c, m0[1]) + [zc], dn_unit, lid,
                         frm=t2, prefix=f"CW-{lid}-{u}")
        self.set_to(t2, lane0)
        self._supply_tree("cold_water", U, lane_c, m0[1], cw_nodes, zc, lane0)
        if wh:
            wa, wb, _ = wh
            whid = fx["water_heater"]
            p = [fr.g(*m0) + [zc], fr.g(wa - 0.05, m0[1]) + [zc], fr.g(wa - 0.05, wb - 0.10) + [zc],
                 fr.g(wa - 0.05, wb - 0.10) + [e + FIXTURES["water_heater"][2]]]
            ids = self.path("cold_water", "branch", p, size_supply(w_hot), lid, frm=t2, to=whid,
                            prefix=f"CW-{lid}-{u}")
            self.conn[whid]["supply"].append(ids[-1])
            hp = [fr.g(wa + 0.05, wb - 0.10) + [e + FIXTURES["water_heater"][3]], fr.g(wa + 0.05, wb - 0.10) + [zh],
                  fr.g(wa + 0.05, m0[1] + 0.10) + [zh], fr.g(lane_h, m0[1] + 0.10) + [zh]]
            hids = self.path("hot_water", "branch", hp, size_supply(w_hot), lid, frm=whid,
                             prefix=f"HW-{lid}-{u}")
            self._supply_tree("hot_water", U, lane_h, m0[1] + 0.10, hw_nodes, zh, hids[-1])
        elif hw_nodes:
            self.required.append(f"{lid}-{u}: no water heater location — hot water not routed")

    def _supply_tree(self, system, U, lane_a, src_b, nodes, zb, src_id):
        lid, u, fr = U["level"], U["unit"], U["frame"]
        e = self.elev[lid]
        if not nodes:
            return
        edges = tree_edges(lane_a, src_b, [(k, a, b, w) for k, a, b, w in nodes])
        abbr = SYSTEMS[system][0]
        ids = {id(ed): self.nid(f"{abbr}-{lid}-{u}") for ed in edges}
        by_u = {round_pt(ed["u"]): ed for ed in edges}
        for ed in edges:
            src = by_u.get(round_pt(ed["d"]))
            self.seg(system, "branch", fr.g(*ed["d"]) + [zb], fr.g(*ed["u"]) + [zb], size_supply(ed["load"]),
                     lid, frm=ids[id(src)] if src else src_id, sid=ids[id(ed)], props={"wsfu": round(ed["load"], 2)})
        children: dict = {}
        for ed in edges:
            src = by_u.get(round_pt(ed["d"]))
            if src:
                children.setdefault(ids[id(src)], ids[id(ed)])
        for ed in edges:
            if ids[id(ed)] in children:
                self.set_to(ids[id(ed)], children[ids[id(ed)]])
        fixt = {f["id"]: f for f in self.fixtures}
        for fid, a, b, w in nodes:
            typ = fixt[fid]["type"]
            zf = e + (FIXTURES[typ][2] if system == "cold_water" else FIXTURES[typ][3])
            ed = by_u.get(round_pt((a, b)))
            d = self.seg(system, "branch", fr.g(a, b) + [zb], fr.g(a, b) + [zf], size_supply(w), lid,
                         frm=ids[id(ed)] if ed else src_id, to=fid, prefix=f"{abbr}-{lid}-{u}-DROP")
            if ed:
                self.set_to(ids[id(ed)], d) if ids[id(ed)] not in children else None
            self.conn[fid]["supply"].append(d)

    # HVAC per unit -------------------------------------------------------------------------
    def route_hvac(self, U):
        lid, u, fr = U["level"], U["unit"], U["frame"]
        e = self.elev[lid]
        pts = U["pts"]
        if "ahu" not in pts:
            self.required.append(f"{lid}-{u}: no location for the air handler — HVAC not routed")
            return
        wpm2 = (self.brief.get("hvac") or {}).get("cooling_W_per_m2")
        if wpm2 is None:
            wpm2 = 120.0
            if not getattr(self, "_hvac_note", False):
                self._hvac_note = True
                self.assumptions.append("HVAC airflow placeholder 120 W/m2 sensible, supply dT 11 K until the "
                                        "cooling load is calculated (/hvac-cooling-load)")
                self.required.append("cooling loads per unit (/hvac-cooling-load: U-values, glazing, design "
                                     "conditions) — duct sizes are placeholders")
                self.required.append("condensing unit location per unit (roof / balcony) and refrigerant + "
                                     "condensate routes (not modelled)")
        rooms = [r for r in U["rooms"].values() if r["type"] in HABITABLE]
        q = {r["id"]: r["area_m2"] * wpm2 / (1.2 * 1.005 * 11.0) for r in rooms}   # L/s
        Q = sum(q.values())
        aa, ab, _ = pts["ahu"]
        ahu = self.device("hvac_unit", "supply_air", lid, fr.g(aa, ab) + [e + 1.1],
                          props={"airflow_l_s": round(Q, 1), "cooling_kW_placeholder": round(Q * 1.2 * 1.005 * 11 / 1000, 2),
                                 "unit": u}, did=f"AHU-{lid}-{u}", box=(0.6, 0.6, 2.2))
        zs = e + BANDS["supply"]
        regs = []
        for r in rooms:
            L = r["local"]
            ia = (L[0] + 0.6, L[1] - 0.6)
            ib = (L[2] + 0.6, L[3] - 0.6)
            ra = min(max(aa, ia[0]), ia[1])
            rb = min(max(ab, ib[0]), ib[1])
            if abs(rb - ab) < 0.3:
                rb = min(max(ab + (0.5 if (L[2] + L[3]) / 2 > ab else -0.5), ib[0]), ib[1])
            regs.append((r, ra, rb))
        a_end = max(ra for _, ra, _ in regs)
        taps = sorted({round(ra, 3) for _, ra, _ in regs if ra > aa + 0.05})
        d_tr = duct_rect(Q)
        r0 = self.seg("supply_air", "branch", fr.g(aa, ab) + [e + 2.2], fr.g(aa, ab) + [zs], d_tr, lid, frm=ahu,
                      prefix=f"SA-{lid}-{u}")
        trunk = {round(aa, 3): r0}
        prev, prev_a = r0, aa
        for ta in taps:
            downstream = sum(q[r["id"]] for r, ra, _ in regs if ra >= ta - 1e-6)
            sid = self.seg("supply_air", "main", fr.g(prev_a, ab) + [zs], fr.g(ta, ab) + [zs], duct_rect(downstream),
                           lid, frm=prev, prefix=f"SA-{lid}-{u}")
            self.set_to(prev, sid)
            trunk[ta] = sid
            prev, prev_a = sid, ta
        for r, ra, rb in regs:
            t_id = trunk[round(ra, 3)] if round(ra, 3) in trunk else r0
            rq = q[r["id"]]
            reg_xy = fr.g(ra, rb)
            reg = self.device("register", "supply_air", lid, reg_xy + [e + BANDS["ceiling"]], space=r["id"],
                              props={"role": "supply", "airflow_l_s": round(rq, 1)}, box=(0.3, 0.3, 0.05))
            pth = [fr.g(ra, ab) + [zs], fr.g(ra, rb) + [zs]]
            if math.dist(pth[0], pth[1]) < 0.05:
                pth[1] = fr.g(ra, rb + 0.4) + [zs]
            self.path("supply_air", "branch", pth, duct_rect(rq), lid, frm=t_id, to=reg, prefix=f"SA-{lid}-{u}")
        # return: high-wall grille through the mechanical closet wall into the living room
        M = U["bytype"].get("mechanical", [None])[0]
        if M is not None:
            ga = M["local"][1] + 0.1
            grille = self.device("register", "return_air", lid, fr.g(ga, ab) + [e + 2.0],
                                 space=self.locate(lid, fr.g(ga, ab)), props={"role": "return", "airflow_l_s": round(Q, 1)},
                                 box=(0.05, 0.4, 0.3))
            self.seg("return_air", "branch", fr.g(ga, ab) + [e + 2.0], fr.g(aa + 0.3, ab) + [e + 2.0],
                     duct_rect(Q, h_max=0.3), lid, frm=grille, to=ahu, prefix=f"RA-{lid}-{u}")
        # exhausts
        ub = max(r["local"][3] for r in U["rooms"].values())
        Bl = (U["bytype"].get("bathroom") or U["bytype"].get("bath"))[0]
        B = Bl["local"]
        fa, fb = B[1] - 0.19, B[2] + 1.0
        fan = self.device("exhaust_fan", "exhaust", lid, fr.g(fa, fb) + [e + BANDS["ceiling"]], space=Bl["id"],
                          props={"service": "bath", "airflow_l_s": ASSUMED_LPS["bath_fan"]})
        dn = round_duct(mep.duct_diameter_m(ASSUMED_LPS["bath_fan"] / 1000, 1.0))
        self.path("exhaust", "branch", [fr.g(fa, fb) + [e + BANDS["ceiling"]], fr.g(fa, fb) + [e + BANDS["exhaust"]],
                                        fr.g(fa, ub + 0.25) + [e + BANDS["exhaust"]]], dn, lid, frm=fan,
                  to="EXTERIOR", prefix=f"EX-{lid}-{u}")
        if "range" in pts:
            ha, hb, _ = pts["range"]
            K = U["bytype"]["kitchen"][0]
            hood = self.device("exhaust_fan", "exhaust", lid, fr.g(ha, hb) + [e + 1.7], space=K["id"],
                               props={"service": "kitchen_hood", "airflow_l_s": ASSUMED_LPS["hood"]},
                               box=(0.6, 0.5, 0.3))
            dn = round_duct(mep.duct_diameter_m(ASSUMED_LPS["hood"] / 1000, 1.0))
            self.path("exhaust", "branch", [fr.g(ha, hb) + [e + 1.85], fr.g(ha, hb) + [e + BANDS["exhaust"]],
                                            fr.g(ha, ub + 0.25) + [e + BANDS["exhaust"]]], dn, lid, frm=hood,
                      to="EXTERIOR", prefix=f"EX-{lid}-{u}")
        if "dryer" in U["fx"]:
            da, db, _ = pts["washer"]
            did = U["fx"]["dryer"]
            ids = self.path("exhaust", "branch", [fr.g(da, db) + [e + 1.7], fr.g(da, db) + [e + BANDS["exhaust"]],
                                                  fr.g(da, ub + 0.25) + [e + BANDS["exhaust"]]], 100, lid, frm=did,
                            to="EXTERIOR", prefix=f"EX-{lid}-{u}-DRY")
            L = sum(math.dist(s["start_m"], s["end_m"]) for s in self.segments if s["id"] in ids)
            for s in self.segments:
                if s["id"] in ids:
                    s.setdefault("props", {}).update({"dryer_duct_length_m": round(L, 2), "elbows_90": len(ids) - 1})
            self.conn[did]["exhaust"] = ids[0]
            self.conn[did]["supply"] = []

    # fire alarm --------------------------------------------------------------------------------
    def corridor(self, lid):
        return next((s for s in self.spaces_by_level.get(lid, []) if s["type"] == "corridor"), None)

    def route_fire_alarm(self):
        l1 = self.level_ids[0]
        fa_shaft = sorted(self.shaft_frame)[0] if self.shaft_frame else None
        if fa_shaft is None:
            return
        pos = self.riser_xy[fa_shaft]["fa"]
        serv = next((s for s in self.spaces_by_level.get(l1, []) if s["type"] in ("service", "storage")), None)
        for i, lid in enumerate(self.level_ids[:-1]):
            self.fa_riser[lid] = self.seg("fire_alarm", "riser", pos + [self.z(lid, BANDS["fa"])],
                                          pos + [self.z(self.level_ids[i + 1], BANDS["fa"])], CONDUIT_MM["riser"],
                                          lid, sid=f"FA-R-{fa_shaft}-{lid}", props={"riser": f"FA-{fa_shaft}"})
        for i, lid in enumerate(self.level_ids):
            e = self.elev[lid]
            C = self.corridor(lid)
            if C is None:
                self.required.append(f"{lid}: corridor space (type corridor) for FA / sprinkler mains")
                continue
            cr = C["_rect"]
            y_fa = cr[2] + 0.4 if (cr[3] - cr[2]) < (cr[1] - cr[0]) else None
            riser_id = self.fa_riser.get(lid) or self.fa_riser.get(self.level_ids[i - 1])
            zf = e + BANDS["fa"]
            if i == 0 and serv:
                sr = serv["_rect"]
                pan = self.device("panel", "fire_alarm", l1, [sr[0] + 1.5, sr[3] - 0.2, 1.5], space=serv["id"],
                                  props={"role": "FACP"}, did="FACP-1", box=(0.5, 0.2, 0.7))
                self.path("fire_alarm", "branch", [[sr[0] + 1.5, sr[3] - 0.2, 1.5], [sr[0] + 1.5, sr[3] - 0.2, zf],
                                                   [sr[0] + 1.5, y_fa, zf], [pos[0], y_fa, zf], pos + [zf]],
                          CONDUIT_MM["fa"], l1, frm=pan, to=riser_id, prefix=f"FA-{l1}")
            # corridor trunk both directions from riser
            t0 = self.seg("fire_alarm", "branch", pos + [zf], [pos[0], y_fa, zf], CONDUIT_MM["fa"], lid,
                          frm=riser_id, prefix=f"FA-{lid}")
            taps = []   # (x, target list)
            for d in [d for d in self.doors if d["level"] == lid and d.get("exit") and d.get("at_m")]:
                ps = self.pull_station_point(d, lid)
                if ps:
                    taps.append((ps[0], ("ps", d, ps)))
            for U in [x for x in self.units if x["level"] == lid]:
                if U["entry"]:
                    ex = U["entry"]["at_m"]
                    fr = U["frame"]
                    ea, eb = fr.l(*ex)
                    Hl = (U["bytype"].get("hall") or list(U["rooms"].values()))[0]["local"]
                    taps.append((fr.g(ea + 0.6, 0)[0], ("unit", U, (ea + 0.6, (Hl[2] + Hl[3]) / 2))))
            tap_ids = self.trunk_x("fire_alarm", lid, pos[0], y_fa, zf, sorted({t[0] for t in taps}), t0,
                                   CONDUIT_MM["fa"])
            for x, (kind, obj, data) in taps:
                src = tap_ids[round(x, 3)]
                if kind == "ps":
                    d, ps = obj, data
                    dev = self.device("pull_station", "fire_alarm", lid, ps + [e + 1.2], space=self.locate(lid, ps),
                                      props={"exit_door": d["id"]})
                    self.path("fire_alarm", "branch", [[x, y_fa, zf], [ps[0], y_fa, zf], ps + [zf], ps + [e + 1.2]],
                              CONDUIT_MM["fa"], lid, frm=src, to=dev, prefix=f"FA-{lid}")
                else:
                    self.route_unit_fa(obj, src, [x, y_fa, zf], data)

    def pull_station_point(self, d, lid):
        """Point on the from-side of an exit door, 0.75 m along the wall, 0.15 m off the wall line."""
        w = next((x for x in self.walls if x["id"] == d.get("wall")), None)
        if not w:
            return None
        (x0, y0), (x1, y1) = w["start_m"], w["end_m"]
        ux, uy = (x1 - x0), (y1 - y0)
        L = math.hypot(ux, uy) or 1
        ux, uy = ux / L, uy / L
        nx, ny = -uy, ux
        fs = next((s for s in self.spaces if s["id"] == d.get("from_space")), None)
        if fs:
            c = ((fs["_rect"][0] + fs["_rect"][1]) / 2, (fs["_rect"][2] + fs["_rect"][3]) / 2)
            if (c[0] - d["at_m"][0]) * nx + (c[1] - d["at_m"][1]) * ny < 0:
                nx, ny = -nx, -ny
        for s in (0.75, -0.75):
            p = [r3(d["at_m"][0] + ux * s + nx * 0.15), r3(d["at_m"][1] + uy * s + ny * 0.15)]
            if fs and in_rect(p, [fs["_rect"][0] + 0.14, fs["_rect"][1] - 0.14, fs["_rect"][2] + 0.14,
                                  fs["_rect"][3] - 0.14]):
                return p
        return [r3(d["at_m"][0] + nx * 0.15), r3(d["at_m"][1] + ny * 0.15)]

    def trunk_x(self, system, lid, x_src, y, z, xs, first_id, size):
        """Trunk along x at (y, z) from x_src both ways through tap xs; returns {x: segment id ending at x}."""
        out = {}
        for side in (1, -1):
            sel = sorted([x for x in xs if (x - x_src) * side > 1e-6], key=lambda v: abs(v - x_src))
            prev, px = first_id, x_src
            for x in sel:
                sid = self.seg(system, "main", [px, y, z], [x, y, z], size, lid, frm=prev,
                               prefix=f"{SYSTEMS[system][0]}-{lid}")
                out[round(x, 3)] = sid
                prev, px = sid, x
        for x in xs:
            if abs(x - x_src) <= 1e-6:
                out[round(x, 3)] = first_id
        return out

    def route_unit_fa(self, U, src, start3, entry_ab):
        lid, u, fr = U["level"], U["unit"], U["frame"]
        e = self.elev[lid]
        zf = e + BANDS["fa"]
        targets = []
        beds = U["bytype"].get("bedroom", [])
        for b in beds:
            L = b["local"]
            c = ((L[0] + L[1]) / 2, (L[2] + L[3]) / 2)
            targets.append((c, b, "bedroom"))
            for d in self.doors:
                if d["level"] != lid or b["id"] not in (d["from_space"], d["to_space"]):
                    continue
                other = d["to_space"] if d["from_space"] == b["id"] else d["from_space"]
                orm = next((r for r in U["rooms"].values() if r["id"] == other), None)
                if not orm or orm["type"] in ("bedroom", "bathroom", "closet"):
                    continue
                da, db = fr.l(*d["at_m"])
                oc = ((orm["local"][0] + orm["local"][1]) / 2, (orm["local"][2] + orm["local"][3]) / 2)
                v = (oc[0] - da, oc[1] - db)
                n = math.hypot(*v) or 1
                p = (da + v[0] / n * 0.8, db + v[1] / n * 0.8)
                if not any(t[1]["id"] == orm["id"] and math.dist(t[0], p) < 3.0 for t in targets):
                    targets.append((p, orm, "outside_sleeping"))
        prev_pt, prev_id = start3, src
        first = True
        cur = entry_ab
        for c, rm, role in targets:
            L = rm["local"]
            region = (L[0] + 0.3, L[1] - 0.3, L[2] + 0.3, L[3] - 0.3)
            cand_ab = self.free_local(U, c, e + BANDS["ceiling"], zf, 0.0125, "fire_alarm", region)
            xy = fr.g(*cand_ab)
            sd = self.device("smoke_detector", "fire_alarm", lid, xy + [e + BANDS["ceiling"] + 0.03],
                             space=rm["id"], props={"coverage_m2": 84.0, "role": role}, box=(0.12, 0.12, 0.05))
            pts = [prev_pt]
            if first:
                pts.append(fr.g(*cur) + [zf])
                first = False
            pts += self.lpath_local(U, pts[-1], cand_ab, zf) + [xy + [zf], xy + [e + BANDS["ceiling"] + 0.05]]
            ids = self.path("fire_alarm", "branch", pts, CONDUIT_MM["fa"], lid, frm=prev_id, to=sd,
                            prefix=f"FA-{lid}-{u}")
            prev_pt, prev_id = xy + [zf], ids[-2] if len(ids) > 1 else ids[-1]

    def free_local(self, U, ab, z0, z1, r, system, region, wall_axis=None):
        fr = U["frame"]
        if wall_axis is None:
            steps = [(0, 0)] + [(i * 0.15 * sx, j * 0.15 * sy) for k in range(1, 7) for i in range(-k, k + 1)
                                for j in range(-k, k + 1) if max(abs(i), abs(j)) == k for sx in (1,) for sy in (1,)]
        else:
            steps = [(0, 0)] + [((s * k * 0.15) if wall_axis == "a" else 0, (s * k * 0.15) if wall_axis == "b" else 0)
                                for k in range(1, 9) for s in (1, -1)]
        for da, db in steps:
            p = (ab[0] + da, ab[1] + db)
            if region and not in_rect(p, region):
                continue
            xy = fr.g(*p)
            if not self.index.hit([xy[0] - r, xy[1] - r, min(z0, z1)], [xy[0] + r, xy[1] + r, max(z0, z1)], system):
                return p
        self.nudge_fail = getattr(self, "nudge_fail", 0) + 1
        return ab

    def lpath_local(self, U, p3, ab, z):
        """Intermediate corners (global 3D) from p3 to local ab: avoid the unit shaft and running inside walls."""
        fr, S = U["frame"], U["S"]
        pa, pb = fr.l(p3[0], p3[1])
        walls = self.walls_on(U["level"])
        options = [[(ab[0], pb)], [(pa, ab[1])]]
        for d in (0.3, -0.3, 0.6, -0.6, 0.9, -0.9):
            options.append([(pa, pb + d), (ab[0], pb + d)])
            options.append([(pa + d, pb), (pa + d, ab[1])])
        for corners in options:
            chain = [(pa, pb)] + corners + [tuple(ab)]
            if any(seg_hits_rect(p, q, S) for p, q in zip(chain[:-1], chain[1:])):
                continue
            g = [fr.g(*c) for c in chain]
            if any(leg_in_wall(p, q, walls) for p, q in zip(g[:-1], g[1:])):
                continue
            return [fr.g(*c) + [z] for c in corners]
        return [fr.g(ab[0], pb) + [z]]

    def walls_on(self, lid):
        cache = self.__dict__.setdefault("_walls_by_level", {})
        if lid not in cache:
            cache[lid] = [w for w in self.walls if w["level"] == lid]
        return cache[lid]

    # electrical ----------------------------------------------------------------------------
    def route_electrical(self):
        for U in self.units:
            self.route_unit_el(U)
        l1 = self.level_ids[0]
        serv = next((s for s in self.spaces_by_level.get(l1, []) if s["type"] in ("service", "storage")), None)
        if serv is None:
            self.required.append("main electrical room (space type service) for the main switchboard")
            return
        sr = serv["_rect"]
        mb_xy = [sr[0] + 2.5, sr[3] - 0.2]
        mb = self.device("panel", "electrical", l1, mb_xy + [1.5], space=serv["id"],
                         props={"role": "main switchboard / meter bank"}, did="MSB-1", box=(1.2, 0.4, 2.0))
        self.required.append("electrical supply: utility voltage/phases/frequency, transformer and meter location "
                             "(local utility) — panels and feeders not sized")
        ze = self.z(l1, BANDS["el"])
        C = self.corridor(l1)
        y_el = C["_rect"][2] + 0.55 if C else mb_xy[1] - 1
        for sh, pos in self.riser_xy.items():
            rid = self.el_riser.get((sh, l1))
            self.path("electrical", "branch", [mb_xy + [1.5], mb_xy + [ze], [mb_xy[0], y_el, ze],
                                               [pos["el"][0], y_el, ze], pos["el"] + [ze]], CONDUIT_MM["feeder"],
                      l1, frm=mb, to=rid, prefix=f"EL-{l1}-FDR")
        # corridor / service lighting each level from the first shaft's riser
        sh0 = sorted(self.riser_xy)[0]
        for i, lid in enumerate(self.level_ids):
            C = self.corridor(lid)
            if C is None:
                continue
            e = self.elev[lid]
            ze = e + BANDS["el"]
            cr = C["_rect"]
            pos = self.riser_xy[sh0]["el"]
            rid = self.el_riser.get((sh0, lid)) or self.el_riser.get((sh0, self.level_ids[i - 1]))
            y = cr[2] + 0.55
            t0 = self.seg("electrical", "branch", pos + [ze], [pos[0], y, ze], CONDUIT_MM["branch"], lid, frm=rid,
                          prefix=f"EL-{lid}-H")
            n = max(2, math.ceil((cr[1] - cr[0]) / 6.0))
            xs = [r3(cr[0] + (k + 0.5) * (cr[1] - cr[0]) / n) for k in range(n)]
            taps = self.trunk_x("electrical", lid, pos[0], y, ze, xs, t0, CONDUIT_MM["branch"])
            for x in xs:
                xy = self.free_drop(lid, [x, y], e + BANDS["ceiling"], ze, 0.0125, "electrical",
                                    [(dx, 0) for dx in (0, 0.3, -0.3, 0.6, -0.6)])
                lt = self.device("light", "electrical", lid, xy + [e + BANDS["ceiling"]], space=C["id"],
                                 props={"circuit": f"{lid}-HOUSE-L"})
                self.path("electrical", "branch", [[x, y, ze], xy + [ze], xy + [e + BANDS["ceiling"] + 0.03]],
                          CONDUIT_MM["branch"], lid, frm=taps[round(x, 3)], to=lt, prefix=f"EL-{lid}-H")

    def route_unit_el(self, U):
        lid, u, fr, S = U["level"], U["unit"], U["frame"], U["S"]
        e = self.elev[lid]
        ze = e + BANDS["el"]
        sh = U["shaft"]["id"]
        i = self.level_ids.index(lid)
        riser = self.el_riser.get((sh, lid)) or self.el_riser.get((sh, self.level_ids[i - 1]))
        H = (U["bytype"].get("hall") or list(U["rooms"].values()))[0]
        ea = fr.l(*U["entry"]["at_m"])[0] if U["entry"] else H["local"][0] + 0.8
        pa, pb = ea + 1.1, H["local"][2] + 0.25
        pxy = fr.g(pa, pb)
        panel = self.device("panel", "electrical", lid, pxy + [e + 1.5], space=H["id"],
                            props={"role": "unit panel", "unit": u}, did=f"PNL-{lid}-{u}", box=(0.4, 0.12, 0.6))
        eb = S[2] + 0.30
        self.path("electrical", "branch", [fr.g(S[0] + 0.95, eb) + [ze], fr.g(pa, eb) + [ze], pxy + [ze],
                                           pxy + [e + 1.8]], CONDUIT_MM["feeder"], lid, frm=riser, to=panel,
                  prefix=f"EL-{lid}-{u}-FDR")
        node = pxy + [ze]
        circuits: dict = {}
        pts = U["pts"]
        for r in U["rooms"].values():
            L = r["local"]
            typ = r["type"]
            # lights
            n_l = 2 if r["area_m2"] > 14 else 1
            long_a = (L[1] - L[0]) >= (L[3] - L[2])
            for k in range(n_l):
                c = ((L[0] + (L[1] - L[0]) * (k + 1) / (n_l + 1), (L[2] + L[3]) / 2) if long_a else
                     ((L[0] + L[1]) / 2, L[2] + (L[3] - L[2]) * (k + 1) / (n_l + 1)))
                circuits.setdefault("lighting", []).append(("light", c, r, None, BANDS["ceiling"]))
            # switch by the first door of the room
            for d in self.doors:
                if d["level"] == lid and r["id"] in (d["from_space"], d["to_space"]) and d.get("wall"):
                    da, db = fr.l(*d["at_m"])
                    w = d["width_mm"] / 1000
                    on_a = abs(da - L[0]) < 0.06 or abs(da - L[1]) < 0.06
                    if on_a:
                        side = 0.15 if abs(da - L[0]) < 0.06 else -0.15
                        sp = (da + side, db + w / 2 + 0.2 if db + w / 2 + 0.3 < L[3] else db - w / 2 - 0.2)
                        axis = "b"
                    else:
                        side = 0.15 if abs(db - L[2]) < 0.06 else -0.15
                        sp = (da + w / 2 + 0.2 if da + w / 2 + 0.3 < L[1] else da - w / 2 - 0.2, db + side)
                        axis = "a"
                    circuits.setdefault("lighting", []).append(("switch", sp, r, axis, 1.2))
                    break
            # receptacles
            if typ in ("bathroom", "bath"):
                recs = [((L[1] - 0.15, L[2] + 0.6), "b")]
            elif typ in ("mechanical", "laundry"):
                recs = [((L[1] - 0.15, (L[2] + L[3]) / 2), "b")]
            elif typ == "kitchen":
                recs = [((L[0] + 2.5, L[2] + 0.15), "a"), ((L[1] - 0.15, L[2] + 1.0), "b"),
                        ((L[1] - 0.15, L[3] - 1.2), "b")]
            else:
                recs = perimeter_points(L, 3.6)
            for p, axis in recs:
                cname = {"bedroom": "rec-bed", "kitchen": "kitchen", "bathroom": "bath"}.get(typ, "rec-gen")
                circuits.setdefault(cname, []).append(("receptacle", p, r, axis, 0.3))
        for app, (dz, kw) in {"range": (0.3, "range"), "washer": (1.1, "washer"), "dishwasher": (0.3, "dishwasher"),
                              "water_heater": (1.6, "water_heater"), "ahu": (1.8, "ahu")}.items():
            if app in pts:
                a, b, _ = pts[app]
                r = next((x for x in U["rooms"].values() if in_rect((a, b), x["local"])), None)
                if r is None:
                    continue
                off = 0.35 if a + 0.35 < r["local"][1] - 0.1 else -0.35
                circuits.setdefault(f"ded-{kw}", []).append(("receptacle", (a + off, b), r, "a", dz))
        if "dryer" in U["fx"]:
            a, b, _ = pts["washer"]
            r = next((x for x in U["rooms"].values() if in_rect((a, b), x["local"])), None)
            circuits.setdefault("ded-dryer", []).append(("receptacle", (a + 0.35, b - 0.1), r, "a", 1.4))
        for cname, items in circuits.items():
            prev_pt, prev_id = node, None
            ordered = order_nn(items, fr.l(node[0], node[1]))
            for typ, p, r, axis, zrel in ordered:
                L = r["local"]
                region = (L[0] + 0.1, L[1] - 0.1, L[2] + 0.1, L[3] - 0.1)
                ab = self.free_local(U, p, e + zrel, ze, 0.0125, "electrical", region, wall_axis=axis)
                xy = fr.g(*ab)
                props = {"circuit": f"{lid}-{u}-{cname}"}
                if cname.startswith("ded-"):
                    props["dedicated"] = cname[4:]
                if typ in ("receptacle",) and r["type"] in ("bathroom", "kitchen", "mechanical"):
                    props["gfci"] = True
                dev = self.device(typ, "electrical", lid, xy + [e + zrel], space=r["id"], props=props)
                pts3 = [prev_pt] + self.lpath_local(U, prev_pt, ab, ze) + [xy + [ze],
                                                                          xy + [e + zrel + (0.03 if zrel > 2 else 0.05)]]
                ids = self.path("electrical", "branch", pts3, CONDUIT_MM["branch"], lid,
                                frm=prev_id or panel, to=dev, prefix=f"EL-{lid}-{u}")
                prev_pt, prev_id = xy + [ze], ids[-2] if len(ids) > 1 else ids[-1]

    # sprinklers ------------------------------------------------------------------------------
    def heads_for(self, r):
        """Grid of head positions for a rectangle using hazard spacing/coverage (engine/mep.py)."""
        x0, x1, y0, y1 = r
        Lx, Ly = x1 - x0, y1 - y0
        nx, ny = math.ceil(Lx / self.spk_S), math.ceil(Ly / self.spk_S)
        need = mep.heads_in_room(Lx, Ly, self.spk_S, min(self.spk_cov, 18.6 if self.family == "US" else self.spk_cov))
        while nx * ny < need:
            if Lx / nx >= Ly / ny:
                nx += 1
            else:
                ny += 1
        return [((x0 + (i + 0.5) * Lx / nx), (y0 + (j + 0.5) * Ly / ny)) for i in range(nx) for j in range(ny)]

    def place_head(self, lid, xy, region, space):
        e = self.elev[lid]
        steps = [(0, 0)] + [(i * 0.15, j * 0.15) for k in range(1, 7) for i in range(-k, k + 1)
                            for j in range(-k, k + 1) if max(abs(i), abs(j)) == k]
        p = self.free_drop(lid, xy, e + BANDS["ceiling"] - 0.01, e + BANDS["spk_main"] + 0.04, 0.03, "sprinkler",
                           steps, region)
        h = self.device("sprinkler", "sprinkler", lid, p + [e + BANDS["head"]], space=space,
                        props={"coverage_m2": self.spk_cov, "max_spacing_m": self.spk_S, "hazard": self.hazard,
                               "k_factor": None}, box=(0.05, 0.05, 0.05))
        return h, p

    def route_sprinklers(self):
        self.required.append("water supply for sprinklers/standpipe: flow test (static/residual pressure, flow), "
                             "fire pump / tank need, sprinkler K-factor and listing — hydraulic calc required")
        self.main_ids = {}
        for lid in self.level_ids:
            e = self.elev[lid]
            C = self.corridor(lid)
            st = next((c for c in self.cores if c["type"] == "stair" and lid in c["levels"]), None)
            if C is None or st is None:
                self.required.append(f"{lid}: stair core and corridor needed for the standpipe/sprinkler main")
                continue
            sp_xy = self.standpipe_xy(st)
            cr = C["_rect"]
            y_m = (cr[2] + cr[3]) / 2
            zm = e + BANDS["spk_main"]
            sp_id = f"SD-R-{st['id']}-{lid}"
            gy = CONN_GAP * (1 if y_m > sp_xy[1] else -1)
            t0 = self.seg("sprinkler", "main", [sp_xy[0], sp_xy[1] + gy, zm], [sp_xy[0], y_m, zm], 65, lid, frm=sp_id,
                          prefix=f"SP-{lid}", props={"floor_control_valve": True})
            taps = []
            for U in [x for x in self.units if x["level"] == lid and x["entry"]]:
                ea = U["frame"].l(*U["entry"]["at_m"])[0]
                taps.append((r3(U["frame"].g(ea + 0.5, 0)[0]), ("unit", U, ea + 0.5)))
            for hx, hy in self.heads_for(cr):
                taps.append((r3(hx), ("head", C, (hx, y_m))))
            others = [s for s in self.spaces_by_level[lid] if not s.get("unit") and s["type"] not in
                      NO_SPRINKLER | {"corridor", "stair"}]
            for s in others:
                for hx, hy in self.heads_for(s["_rect"]):
                    taps.append((r3(hx), ("room", s, (hx, hy))))
            ids = self.trunk_x("sprinkler", lid, sp_xy[0], y_m, zm, sorted({t[0] for t in taps}), t0, 65)
            for x, (kind, obj, data) in sorted(taps, key=lambda t: t[0]):
                src = ids[round(x, 3)]
                if kind == "unit":
                    self.route_unit_spk(obj, src, [x, y_m, zm], data)
                elif kind == "head":
                    h, p = self.place_head(lid, [data[0], data[1]], (cr[0] + 0.3, cr[1] - 0.3, cr[2] + 0.3,
                                                                     cr[3] - 0.3), C["id"])
                    self.path("sprinkler", "branch", [[x, y_m, zm], p + [zm], p + [e + BANDS["head"] + 0.025]], 25,
                              lid, frm=src, to=h, prefix=f"SP-{lid}")
                else:
                    r = obj["_rect"]
                    h, p = self.place_head(lid, list(data), (r[0] + 0.3, r[1] - 0.3, r[2] + 0.3, r[3] - 0.3), obj["id"])
                    self.path("sprinkler", "branch", [[x, y_m, zm], [x, y_m, e + BANDS["spk"]],
                                                      [x, p[1], e + BANDS["spk"]], p + [e + BANDS["spk"]],
                                                      p + [e + BANDS["head"] + 0.025]], 25, lid, frm=src, to=h,
                              prefix=f"SP-{lid}")
            self.route_stair_spk(st, lid, sp_xy, sp_id)

    def route_unit_spk(self, U, src, tap3, ea):
        lid, u, fr = U["level"], U["unit"], U["frame"]
        e = self.elev[lid]
        zu = e + BANDS["spk"]
        H = (U["bytype"].get("hall") or list(U["rooms"].values()))[0]["local"]
        bm = (H[2] + H[3]) / 2
        heads = []
        for r in U["rooms"].values():
            L = r["local"]
            g = self.heads_for(r["_rect"])
            for hx, hy in g:
                heads.append((fr.l(hx, hy), r))
        p_in = fr.g(ea, bm)
        ids = self.path("sprinkler", "branch", [tap3, tap3[:2] + [zu], p_in + [zu]], 32, lid, frm=src,
                        prefix=f"SP-{lid}-{u}")
        src_in = ids[-1]
        placed = []
        for (ha, hb), r in heads:
            L = r["local"]
            region_g = [L[0] + 0.3, L[1] - 0.3, L[2] + 0.3, L[3] - 0.3]
            steps = [(0, 0)] + [(i * 0.15, j * 0.15) for k in range(1, 7) for i in range(-k, k + 1)
                                for j in range(-k, k + 1) if max(abs(i), abs(j)) == k]
            ab = (ha, hb)
            for da, db in steps:
                q = (ha + da, hb + db)
                if not in_rect(q, region_g):
                    continue
                xy = fr.g(*q)
                if not self.index.hit([xy[0] - 0.03, xy[1] - 0.03, e + BANDS["ceiling"] - 0.01],
                                      [xy[0] + 0.03, xy[1] + 0.03, zu + 0.02], "sprinkler"):
                    ab = q
                    break
            else:
                self.nudge_fail = getattr(self, "nudge_fail", 0) + 1
            xy = fr.g(*ab)
            h = self.device("sprinkler", "sprinkler", lid, xy + [e + BANDS["head"]], space=r["id"],
                            props={"coverage_m2": self.spk_cov, "max_spacing_m": self.spk_S, "hazard": self.hazard,
                                   "k_factor": None}, box=(0.05, 0.05, 0.05))
            placed.append((ab, h))
        # cross-main along the hall centreline, branch lines along b to each head
        a_lo = max(U["S"][1] + 0.15, min(ab[0] for ab, _ in placed))
        a_hi = max(ab[0] for ab, _ in placed)
        cols = sorted({round(min(max(ab[0], a_lo), a_hi), 3) for ab, _ in placed} | {round(ea, 3)})
        taps = {}
        for side in (1, -1):
            prev, pa = src_in, ea
            for a in sorted([c for c in cols if (c - ea) * side > 1e-6], key=lambda v: abs(v - ea)):
                sid = self.seg("sprinkler", "branch", fr.g(pa, bm) + [zu], fr.g(a, bm) + [zu], 32, lid, frm=prev,
                               prefix=f"SP-{lid}-{u}")
                taps[a] = sid
                prev, pa = sid, a
        taps[round(ea, 3)] = src_in
        for ab, h in placed:
            a_t = round(min(max(ab[0], a_lo), a_hi), 3)
            pts = [fr.g(a_t, bm) + [zu], fr.g(a_t, ab[1]) + [zu], fr.g(*ab) + [zu],
                   fr.g(*ab) + [e + BANDS["head"] + 0.025]]
            self.path("sprinkler", "branch", pts, 25, lid, frm=taps[a_t], to=h, prefix=f"SP-{lid}-{u}")

    def standpipe_xy(self, st):
        r = st["_rect"]
        d = next((d for d in self.doors if d.get("to_space", "") and d["to_space"].endswith(st["id"])
                  and d.get("at_m")), None)
        if d is None:
            return [r3(r[0] + 0.25), r3(r[2] + 0.25)]
        dx, dy = d["at_m"]
        x = r[0] + 0.25 if abs(dx - r[0]) <= abs(dx - r[1]) + 1e-6 else r[1] - 0.25
        y = r[2] + 0.25 if abs(dy - r[2]) <= abs(dy - r[3]) + 1e-6 else r[3] - 0.25
        return [r3(x), r3(y)]

    def route_stair_spk(self, st, lid, sp_xy, sp_id):
        """Heads at the stair ceiling (under the next floor landing) and under the mid landing."""
        e = self.elev[lid]
        r = st["_rect"]
        door_side_top = abs(sp_xy[1] - r[3]) < abs(sp_xy[1] - r[2])
        far_y = r[2] + 0.65 if door_side_top else r[3] - 0.65
        near_y = r[3] - 0.65 if door_side_top else r[2] + 0.65
        lx = r3(sp_xy[0] + (0.40 if sp_xy[0] < (r[0] + r[1]) / 2 else -0.40))
        zl = e + BANDS["stair_spk"]
        sid = f"{lid}-{st['id']}"
        gx = CONN_GAP * (1 if lx > sp_xy[0] else -1)
        t = self.path("sprinkler", "branch", [[sp_xy[0] + gx, sp_xy[1], zl], [lx, sp_xy[1], zl], [lx, near_y, zl]], 32, lid,
                      frm=sp_id, prefix=f"SP-{lid}-ST")
        h1 = self.device("sprinkler", "sprinkler", lid, [lx + 0.3, near_y, e + BANDS["stair_spk"] - 0.05],
                         space=sid, props={"coverage_m2": self.spk_cov, "location": "stair ceiling / under next landing",
                                           "max_spacing_m": self.spk_S, "hazard": self.hazard, "k_factor": None},
                         box=(0.05, 0.05, 0.05))
        self.path("sprinkler", "branch", [[lx, near_y, zl], [lx + 0.3, near_y, zl],
                                          [lx + 0.3, near_y, e + BANDS["stair_spk"] - 0.025]], 25, lid,
                  frm=t[-1], to=h1, prefix=f"SP-{lid}-ST")
        zh = e + self.height[lid] / 2 - 0.2 - 0.08
        h2 = self.device("sprinkler", "sprinkler", lid, [lx, far_y, zh], space=sid,
                         props={"coverage_m2": self.spk_cov, "location": "under mid landing",
                                "max_spacing_m": self.spk_S, "hazard": self.hazard, "k_factor": None},
                         box=(0.05, 0.05, 0.05))
        self.path("sprinkler", "branch", [[lx, near_y, zl], [lx, far_y, zl], [lx, far_y, zh + 0.025]], 32, lid,
                  frm=t[-1], to=h2, prefix=f"SP-{lid}-ST")

    # standpipe ------------------------------------------------------------------------------
    def route_standpipe(self):
        st0 = next((c for c in self.cores if c["type"] == "stair"), None)
        if st0 is None:
            self.required.append("exit stair (core type stair) for the standpipe")
            return
        xy = self.standpipe_xy(st0)
        n = len(self.level_ids)
        for i, lid in enumerate(self.level_ids):
            e = self.elev[lid]
            z0 = -0.7 if i == 0 else e - 0.25
            z1 = e + 2.95 if i == n - 1 else self.elev[self.level_ids[i + 1]] - 0.25
            sid = self.seg("standpipe", "riser", xy + [z0], xy + [z1], 100, lid, sid=f"SD-R-{st0['id']}-{lid}",
                           frm=f"SD-R-{st0['id']}-{self.level_ids[i - 1]}" if i else None,
                           to=f"SD-R-{st0['id']}-{self.level_ids[i + 1]}" if i < n - 1 else None,
                           props={"riser": f"SD-{st0['id']}", "combined_sprinkler_standpipe": True})
            r = st0["_rect"]
            vy = r3(xy[1] + (-0.35 if abs(xy[1] - r[3]) < abs(xy[1] - r[2]) else 0.35))
            hv = self.device("hose_valve", "standpipe", lid, [xy[0], vy, e + 1.0], space=f"{lid}-{st0['id']}",
                             props={"size_mm": 65, "stair": st0["id"]}, box=(0.15, 0.15, 0.15))
            self.seg("standpipe", "branch", xy + [e + 1.0], [xy[0], vy, e + 1.0], 65, lid, frm=sid, to=hv,
                     prefix=f"SD-{lid}")
        # FDC on the facade nearest the stair, fed below the L1 slab
        l1 = self.level_ids[0]
        ext = rect_of([p for s in self.spaces_by_level[l1] for p in s["polygon_m"]])
        r = st0["_rect"]
        cands = [(abs(r[2] - ext[2]), "S"), (abs(r[3] - ext[3]), "N"), (abs(r[0] - ext[0]), "W"),
                 (abs(r[1] - ext[1]), "E")]
        side = min(cands)[1]
        fx = r3((r[0] + r[1]) / 2 + 0.3)
        fy = r3((r[2] + r[3]) / 2)
        p = {"S": [fx, ext[2] - 0.35], "N": [fx, ext[3] + 0.35], "W": [ext[0] - 0.35, fy], "E": [ext[1] + 0.35, fy]}[side]
        fdc = self.device("fdc", "standpipe", l1, p + [0.9], space=None,
                          props={"location": f"facade {side}, ground level", "inlets": 2}, did="FDC-1",
                          box=(0.4, 0.2, 0.3))
        self.path("standpipe", "main", [p + [0.9], p + [-0.7], [p[0], xy[1], -0.7], xy + [-0.7]], 100, l1,
                  frm=fdc, to=f"SD-R-{st0['id']}-{l1}", prefix=f"SD-{l1}-FDC")

    # services: water entry --------------------------------------------------------------------
    def route_services(self):
        l1 = self.level_ids[0]
        serv = next((s for s in self.spaces_by_level.get(l1, []) if s["type"] in ("service", "storage")), None)
        C = self.corridor(l1)
        if serv is None or C is None:
            self.required.append("water service entry room (space type service) on the ground floor")
            return
        sr = serv["_rect"]
        zc = self.z(l1, BANDS["cw"])
        w_all = self.unit_loads()[0] * len(self.units)
        entry = [sr[0] + 3.0, sr[3] - 0.3]
        self.required.append("water service: utility connection point, pressure and main meter / booster pump "
                             "requirement (site data)")
        y = C["_rect"][2] + 1.15
        t = self.seg("cold_water", "main", entry + [0.4], entry + [zc], size_supply(w_all), l1, frm="WATER-SERVICE",
                     prefix=f"CW-{l1}-MAIN")
        for sh, pos in sorted(self.riser_xy.items()):
            rid = self.cw_riser.get((sh, l1))
            self.path("cold_water", "main", [entry + [zc], [entry[0], y, zc], [pos["cw"][0], y, zc], pos["cw"] + [zc]],
                      size_supply(w_all / max(1, len(self.riser_xy))), l1, frm=t, to=rid, prefix=f"CW-{l1}-MAIN")

    # checks -----------------------------------------------------------------------------------
    def check_connectivity(self):
        ids = {s["id"] for s in self.segments} | {d["id"] for d in self.devices} | {f["id"] for f in self.fixtures}
        named = ("SEWER", "EXTERIOR", "WATER")
        self.dangling = [f"{s['id']}.{k}={s.get(k)}" for s in self.segments for k in ("from", "to")
                         if s.get(k) is not None and s[k] not in ids and not str(s[k]).startswith(named)]
        if self.dangling:
            self.assumptions.append(f"{len(self.dangling)} segment end references are open nodes")


# ------------------------------------------------------------------ module helpers
def kind_is_duct(system):
    return SYSTEMS[system][1] == "duct"


def guess_type(name: str) -> str:
    n = name.lower()
    for key, typ in (("bed", "bedroom"), ("bath", "bathroom"), ("toilet", "bathroom"), ("wc", "bathroom"),
                     ("kitchen", "kitchen"), ("keuken", "kitchen"), ("living", "living"), ("woon", "living"),
                     ("hall", "hall"), ("entry", "hall"), ("corridor", "corridor"), ("gang", "corridor"),
                     ("stair", "stair"), ("trap", "stair"), ("elev", "elevator"), ("lift", "elevator"),
                     ("shaft", "shaft"), ("schacht", "shaft"), ("mech", "mechanical"), ("laundry", "laundry"),
                     ("stor", "storage")):
        if key in n:
            return typ
    return "other"


def seg_on_rect(w, r, tol=0.15):
    (x0, y0), (x1, y1) = w["start_m"], w["end_m"]
    if abs(x0 - x1) < 1e-6:
        return any(abs(x0 - v) < tol for v in r[:2]) and min(y0, y1) < r[3] - tol and max(y0, y1) > r[2] + tol
    if abs(y0 - y1) < 1e-6:
        return any(abs(y0 - v) < tol for v in r[2:]) and min(x0, x1) < r[1] - tol and max(x0, x1) > r[0] + tol
    return False


def leg_in_wall(p, q, walls, extra=0.03):
    """True if an axis-parallel plan leg p->q runs inside / along a parallel wall (within half thickness + extra)."""
    if math.dist(p, q) < 1e-6:
        return False
    along_x = abs(p[1] - q[1]) < 1e-6
    for w in walls:
        (x0, y0), (x1, y1) = w["start_m"], w["end_m"]
        half = w["thickness_mm"] / 2000 + extra
        if along_x and abs(y0 - y1) < 1e-6:
            if abs(p[1] - y0) < half and min(p[0], q[0]) < max(x0, x1) - 0.01 and max(p[0], q[0]) > min(x0, x1) + 0.01:
                return True
        elif not along_x and abs(x0 - x1) < 1e-6:
            if abs(p[0] - x0) < half and min(p[1], q[1]) < max(y0, y1) - 0.01 and max(p[1], q[1]) > min(y0, y1) + 0.01:
                return True
    return False


def seg_hits_rect(p, q, r, tol=0.02):
    a0, a1 = sorted((p[0], q[0]))
    b0, b1 = sorted((p[1], q[1]))
    return a0 < r[1] - tol and a1 > r[0] + tol and b0 < r[3] - tol and b1 > r[2] + tol


def round_pt(p):
    return (round(p[0], 3), round(p[1], 3))


def tree_edges(lane_a, src_b, pts, load_max=False):
    """Orthogonal tree: lane along b at a=lane_a from (lane_a, src_b) + stubs along b=const to off-lane points.

    pts: [(key, a, b, load)]. Returns edges {u, d, load, keys, depth} with d nearer the source.
    load_max: edge load = max of upstream loads (vent sizes) instead of the sum.
    """
    agg = (lambda xs: max(xs) if xs else 0.0) if load_max else (lambda xs: sum(xs))
    on, stubs = {}, {}
    for key, a, b, load in pts:
        if abs(a - lane_a) < 0.05:
            on.setdefault(round(b, 3), []).append((key, load))
        else:
            stubs.setdefault(round(b, 3), []).append((a, key, load))
    edges = []
    stub_load = {}
    for bs, items in stubs.items():
        items.sort(key=lambda t: -abs(t[0] - lane_a))
        acc_keys, acc_loads = [], []
        for i, (a, key, load) in enumerate(items):
            acc_keys.append(key)
            acc_loads.append(load)
            nxt_a = items[i + 1][0] if i + 1 < len(items) else lane_a
            edges.append({"u": (a, bs), "d": (nxt_a, bs), "load": agg(acc_loads), "keys": list(acc_keys),
                          "depth": 100 - i})
        stub_load[bs] = (acc_keys, acc_loads)
    for side in (1, -1):
        bs_all = sorted([b for b in set(on) | set(stubs) if (b - src_b) * side > 1e-6], key=lambda v: abs(v - src_b))
        for i, b in enumerate(bs_all):
            keys, loads = [], []
            for bb in bs_all[i:]:
                keys += [k for k, _ in on.get(bb, [])]
                loads += [ld for _, ld in on.get(bb, [])]
                if bb in stub_load:
                    keys += stub_load[bb][0]
                    loads += stub_load[bb][1]
            d = src_b if i == 0 else bs_all[i - 1]
            edges.append({"u": (lane_a, b), "d": (lane_a, d), "load": agg(loads), "keys": keys, "depth": i})
    # depth: lane edges first (from source outward), then stubs
    return edges


def size_supply(wsfu: float) -> int:
    if wsfu <= 0:
        return 15
    dn, _, _ = mep.size_supply_pipe(mep.probable_flow_Ls(wsfu), 1.5)
    return int(max(15, dn))


def round_duct(D_m: float) -> int:
    for s in (100, 125, 150, 200, 250, 300, 350, 400):
        if s >= D_m * 1000 - 5:
            return s
    return int(math.ceil(D_m * 20) * 50)


def duct_rect(Q_Ls: float, h_max: float = 0.20, R_Pa_m: float = 1.0) -> list:
    """Rectangular duct [w, h] mm with equal-friction equivalent diameter (Huebscher), h <= h_max."""
    D = mep.duct_diameter_m(max(Q_Ls, 5.0) / 1000.0, R_Pa_m)
    h = min(h_max, max(0.1, round(D / 0.05) * 0.05))
    lo, hi = 0.05, 3.0
    for _ in range(60):
        w = (lo + hi) / 2
        De = 1.30 * (w * h) ** 0.625 / (w + h) ** 0.25
        if De < D:
            lo = w
        else:
            hi = w
    return [int(math.ceil(hi / 0.05) * 50), int(round(h * 1000))]


def perimeter_points(L, spacing):
    """Receptacle points along the inside of a room rectangle (0.15 m off the wall lines)."""
    a0, a1, b0, b1 = L[0] + 0.15, L[1] - 0.15, L[2] + 0.15, L[3] - 0.15
    per = 2 * ((a1 - a0) + (b1 - b0))
    n = max(1, math.ceil(per / spacing))
    out = []
    for k in range(n):
        s = (k + 0.5) * per / n
        for (pa, pb), (qa, qb), axis in (((a0, b0), (a1, b0), "a"), ((a1, b0), (a1, b1), "b"),
                                         ((a1, b1), (a0, b1), "a"), ((a0, b1), (a0, b0), "b")):
            ln = abs(qa - pa) + abs(qb - pb)
            if s <= ln:
                t = s / ln if ln else 0
                out.append(((pa + (qa - pa) * t, pb + (qb - pb) * t), axis))
                break
            s -= ln
    return out


def order_nn(items, start_ab):
    rest, out, cur = list(items), [], start_ab
    while rest:
        k = min(range(len(rest)), key=lambda i: abs(rest[i][1][0] - cur[0]) + abs(rest[i][1][1] - cur[1]))
        it = rest.pop(k)
        out.append(it)
        cur = it[1]
    return out


def seg_box(s) -> dict:
    a, b = s["start_m"], s["end_m"]
    kind, size = s["kind"], s["size_mm"]
    if isinstance(size, (list, tuple)):
        w, h = size[0] / 1000.0, size[1] / 1000.0
    else:
        w = h = od_m(size) if kind == "pipe" else float(size) / 1000.0
    dz = abs(b[2] - a[2])
    if abs(a[0] - b[0]) < 1e-6 and abs(a[1] - b[1]) < 1e-6:
        mn = [a[0] - w / 2, a[1] - h / 2 if isinstance(size, (list, tuple)) else a[1] - w / 2, min(a[2], b[2])]
        mx = [a[0] + w / 2, a[1] + h / 2 if isinstance(size, (list, tuple)) else a[1] + w / 2, max(a[2], b[2])]
    else:
        mn, mx = bim.segment_box(a[:2], b[:2], (a[2] + b[2]) / 2, w, h + dz)
    return bim._box(s["id"], SEG_IFC[kind], kind, mn, mx, s["system"], size,
                    elevation_m=round(min(a[2], b[2]), 3))


# ------------------------------------------------------------------ outputs
def element_boxes(R: Router):
    """(ifc_elements, clash_elements) as bim.py element dicts."""
    bp = {"levels": [{"name": lv["id"], "elevation_m": lv["elevation_m"], "height_m": lv["height_m"]}
                     for lv in R.levels],
          "walls": [{**w} for w in R.walls], "slabs": [], "columns": [], "beams": []}
    holes = {}
    for c in R.cores:
        r = c["_rect"]
        if c["type"] == "stair":
            st_door = next((d for d in R.doors if d.get("to_space", "") and str(d["to_space"]).endswith(c["id"])), None)
            near_top = st_door is None or abs(st_door["at_m"][1] - r[3]) < abs(st_door["at_m"][1] - r[2])
            r = [r[0], r[1], r[2], r[3] - 1.3] if near_top else [r[0], r[1], r[2] + 1.3, r[3]]
        for lid in c["levels"]:
            holes.setdefault(lid, []).append(r)
    struct = []
    for lid in R.level_ids:
        outer = R.slab_src.get(lid) or [rect_of([p for s in R.spaces_by_level[lid] for p in s["polygon_m"]])]
        for k, tile in enumerate(rect_tiles(outer[0], holes.get(lid, []))):
            bp["slabs"].append({"id": f"{lid}-SLAB-{k + 1}", "polygon_m": rect_poly(tile),
                                "thickness_mm": R.slab_t * 1000, "level": lid})
    # roof slab (openings at shafts only)
    roof_holes = [c["_rect"] for c in R.cores if c["type"] == "shaft"]
    top_l = R.level_ids[-1]
    outer = R.slab_src.get(top_l) or [rect_of([p for s in R.spaces_by_level[top_l] for p in s["polygon_m"]])]
    els, req = bim.structure_elements(bp)
    R.required += req
    for k, tile in enumerate(rect_tiles(outer[0], roof_holes)):
        top = R.top_m()
        els.append(bim._box(f"ROOF-SLAB-{k + 1}", "IfcSlab", "structure", [tile[0], tile[2], top - R.slab_t],
                            [tile[1], tile[3], top], "structure", [R.slab_t * 1000]))
    # stair landings (mid landing as slab; flights as architecture)
    arch = []
    for c in R.cores:
        if c["type"] != "stair":
            continue
        r = c["_rect"]
        st_door = next((d for d in R.doors if str(d.get("to_space", "")).endswith(c["id"])), None)
        near_top = st_door is None or abs(st_door["at_m"][1] - r[3]) < abs(st_door["at_m"][1] - r[2])
        for lid in c["levels"]:
            e, h = R.elev[lid], R.height[lid]
            ly = [r[2] + 0.1, r[2] + 1.3] if near_top else [r[3] - 1.3, r[3] - 0.1]
            els.append(bim._box(f"{lid}-{c['id']}-LANDING", "IfcSlab", "structure", [r[0] + 0.1, ly[0], e + h / 2 - 0.2],
                                [r[1] - 0.1, ly[1], e + h / 2], "structure", [200]))
            fy = [r[2] + 1.3, r[3] - 1.3]
            xm = (r[0] + r[1]) / 2
            arch.append(bim._box(f"{lid}-{c['id']}-FLIGHT1", "IfcStairFlight", "structure", [r[0] + 0.1, fy[0], e],
                                 [xm, fy[1], e + h / 2], "structure", None))
            arch.append(bim._box(f"{lid}-{c['id']}-FLIGHT2", "IfcStairFlight", "structure", [xm, fy[0], e + h / 2],
                                 [r[1] - 0.1, fy[1], e + h], "structure", None))
    for d in R.doors + R.windows:
        w = next((x for x in R.walls if x["id"] == d.get("wall")), None) if "wall" in d else None
        if d.get("at_m") is None:
            continue
        e = R.elev[d["level"]]
        width = d["width_mm"] / 1000
        if "wall" in d:
            if w is None:
                continue
            t = w["thickness_mm"] / 1000
            horiz = abs(w["start_m"][1] - w["end_m"][1]) < 1e-6
            z0, z1 = e, e + 2.1
            cls = "IfcDoor"
        else:
            w = next((x for x in R.walls if x["level"] == d["level"] and point_on_wall(d["at_m"], x)), None)
            if w is None:
                continue
            t = w["thickness_mm"] / 1000
            horiz = abs(w["start_m"][1] - w["end_m"][1]) < 1e-6
            z0 = e + (d["sill_mm"] or 900) / 1000
            z1 = z0 + d["height_mm"] / 1000
            cls = "IfcWindow"
        x, y = d["at_m"]
        mn = [x - width / 2, y - t / 2, z0] if horiz else [x - t / 2, y - width / 2, z0]
        mx = [x + width / 2, y + t / 2, z1] if horiz else [x + t / 2, y + width / 2, z1]
        arch.append(bim._box(d["id"], cls, "structure", mn, mx, "structure", None))
    mep_els = [seg_box(s) for s in R.segments]
    heads = []
    for dv in R.devices:
        w, dd, h = dv["props"].get("box_m", (0.12, 0.12, 0.08))
        x, y, z = dv["at_m"]
        kind = "sprinkler" if dv["type"] == "sprinkler" else "device"
        b = bim._box(dv["id"], DEV_IFC.get(dv["type"], "IfcFlowTerminal"), kind, [x - w / 2, y - dd / 2, z - h / 2],
                     [x + w / 2, y + dd / 2, z + h / 2], dv["system"], None, elevation_m=round(z, 3))
        heads.append(b)
    fixt = []
    for f in R.fixtures:
        w, dd, h = FIXTURES[f["type"]][5]
        x, y = f["at_m"]
        z0 = R.elev[f["level"]] + (1.0 if f["type"] == "dryer" else 0.0)
        fixt.append(bim._box(f["id"], FIX_IFC.get(f["type"], "IfcSanitaryTerminal"), "fixture",
                             [x - w / 2, y - dd / 2, z0], [x + w / 2, y + dd / 2, z0 + h], "plumbing_fixtures", None,
                             elevation_m=round(z0, 3)))
    ifc_els = els + arch + mep_els + heads + fixt
    clash_els = els + mep_els + [h for h in heads if h["kind"] == "sprinkler"]
    return ifc_els, clash_els


def point_on_wall(p, w, tol=0.06):
    (x0, y0), (x1, y1) = w["start_m"], w["end_m"]
    if abs(x0 - x1) < 1e-6:
        return abs(p[0] - x0) < tol and min(y0, y1) - tol <= p[1] <= max(y0, y1) + tol
    return abs(p[1] - y0) < tol and min(x0, x1) - tol <= p[0] <= max(x0, x1) + tol


def run_clash(clash_els, out_dir: Path, project: str, levels, cell_m=3.0):
    """clash.detect_clashes on a spatial grid (cells of cell_m x cell_m x storey), merged, penetrations split."""
    cells: dict = {}
    zb = [lv["elevation_m"] - 0.6 for lv in levels]
    for e in clash_els:
        mn, mx = e["min_m"], e["max_m"]
        ks = []
        for i in range(int(math.floor((mn[0] - 0.5) / cell_m)), int(math.floor((mx[0] + 0.5) / cell_m)) + 1):
            for j in range(int(math.floor((mn[1] - 0.5) / cell_m)), int(math.floor((mx[1] + 0.5) / cell_m)) + 1):
                for k in range(len(zb)):
                    z0 = zb[k] if k else -1e9
                    z1 = zb[k + 1] if k + 1 < len(zb) else 1e9
                    if mn[2] - 0.5 < z1 and mx[2] + 0.5 > z0:
                        ks.append((i, j, k))
        for key in ks:
            cells.setdefault(key, []).append(e)
    clearances = clash.load_clearances()
    seen, raw, missing = set(), [], set()
    for key in sorted(cells):
        els = cells[key]
        if len(els) < 2 or all(x["kind"] == "structure" for x in els):
            continue
        res = clash.detect_clashes(els, clearances)
        missing |= set(res["required_inputs"])
        for c in res["clashes"]:
            pair = tuple(sorted((c["a"], c["b"])))
            if pair in seen:
                continue
            seen.add(pair)
            raw.append(c)
    by_id = {e["id"]: e for e in clash_els}
    clashes, pens = [], []
    for c in raw:
        a, b = by_id[c["a"]], by_id[c["b"]]
        s, m = (a, b) if a["kind"] == "structure" else (b, a) if b["kind"] == "structure" else (None, None)
        if c["type"] == "hard" and s is not None and s["ifc_class"] in ("IfcWall", "IfcSlab"):
            dims = [s["max_m"][i] - s["min_m"][i] for i in range(3)]
            ax = dims.index(min(dims))
            if m["min_m"][ax] <= s["min_m"][ax] + 1e-3 and m["max_m"][ax] >= s["max_m"][ax] - 1e-3:
                pens.append({"id": f"PEN{len(pens) + 1:04d}", "element": m["id"], "system": m["system"],
                             "kind": m["kind"], "size_mm": m["size_mm"], "through": s["id"],
                             "through_class": s["ifc_class"], "location_m": c["location_m"]})
                continue
        clashes.append(c)
    for i, c in enumerate(clashes, 1):
        c["id"] = f"C{i:03d}"
    res = {"stamp": DRAFT_STAMP, "project": project, "assumptions": clash.ASSUMPTIONS + [
        "Detection run per 3 m x 3 m x storey cell (elements spanning cells checked in each), pairs de-duplicated.",
        "Hard contacts where an MEP element passes through the full thickness of a wall or slab are listed as "
        "penetrations (sleeve / firestop), not as clashes."],
        "clashes": clashes, "n_hard": sum(c["type"] == "hard" for c in clashes),
        "n_clearance": sum(c["type"] == "clearance" for c in clashes), "required_inputs": sorted(missing),
        "verdict": "PASS" if not clashes and not missing else ("CHECK" if not clashes else "FAIL"),
        "n_penetrations": len(pens), "penetrations": pens}
    cdir = Path(out_dir) / "clash"
    (cdir / "snapshots").mkdir(parents=True, exist_ok=True)
    (cdir / "clashes.json").write_text(json.dumps(res, indent=2))
    clash.write_csv(res, cdir / "clashes.csv")
    pngs = [clash.snapshot(clash_els, c, cdir / "snapshots" / f"{c['id']}.png") for c in clashes[:12]]
    clash.write_pdf(res, pngs, cdir / "coordination_report.pdf", project)
    with open(cdir / "penetrations.csv", "w", encoding="utf-8") as f:
        f.write(f"# {DRAFT_STAMP}\n# Assumptions: sleeves/firestop per penetration; fire rating from the wall\n")
        f.write("id,element,system,kind,size_mm,through,through_class,x,y,z\n")
        for p in pens:
            f.write(",".join(str(v) for v in (p["id"], p["element"], p["system"], p["kind"],
                                               json.dumps(p["size_mm"]).replace(",", "x"), p["through"],
                                               p["through_class"], *p["location_m"])) + "\n")
    summary = {"stamp": DRAFT_STAMP, "assumptions": res["assumptions"], "n_hard": res["n_hard"],
               "n_clearance": res["n_clearance"], "n_penetrations": len(pens), "verdict": res["verdict"],
               "required_inputs": res["required_inputs"], "report": "clash/coordination_report.pdf",
               "clashes_json": "clash/clashes.json"}
    (Path(out_dir) / "clash_summary.json").write_text(json.dumps(summary, indent=2))
    return res


def boq_rows(R: Router) -> list[dict]:
    agg: dict = {}
    for s in R.segments:
        abbr, kind = SYSTEMS[s["system"]][:2]
        size = s["size_mm"]
        sz = f"{size[0]}x{size[1]}" if isinstance(size, (list, tuple)) else (f"DN{size}" if kind == "pipe"
                                                                            else f"{size}mm")
        key = (f"MEP-{abbr}-{kind.upper()}-{sz}", f"{SYSTEMS[s['system']][4]} {kind} {sz}", "m")
        agg[key] = agg.get(key, 0.0) + math.dist(s["start_m"], s["end_m"])
    for d in R.devices:
        abbr = SYSTEMS[d["system"]][0]
        key = (f"MEP-{abbr}-{d['type'].upper()}", f"{SYSTEMS[d['system']][4]}: {d['type'].replace('_', ' ')}", "nr")
        agg[key] = agg.get(key, 0) + 1
    for f in R.fixtures:
        key = (f"MEP-FX-{f['type'].upper()}", f"Fixture / appliance: {f['type'].replace('_', ' ')}", "nr")
        agg[key] = agg.get(key, 0) + 1
    rows = []
    for (code, desc, unit), q in sorted(agg.items()):
        rows.append({"item": len(rows) + 1, "code": code, "description": desc, "unit": unit,
                     "qty": round(q, 2) if unit == "m" else int(q)})
    return rows


def plan_layers(R: Router, lid):
    """Plan geometry of one level for DXF/PDF: (walls, lines by system, points by system)."""
    lines, verts, pts = {}, {}, {}
    for s in R.segments:
        if s["level"] != lid:
            continue
        a, b = s["start_m"], s["end_m"]
        if abs(a[0] - b[0]) < 1e-6 and abs(a[1] - b[1]) < 1e-6:
            verts.setdefault(s["system"], []).append((a[0], a[1], s["role"] == "riser"))
        else:
            lines.setdefault(s["system"], []).append(((a[0], a[1]), (b[0], b[1])))
    for d in R.devices:
        if d["level"] == lid:
            pts.setdefault(d["system"], []).append((d["at_m"][0], d["at_m"][1], d["type"]))
    return lines, verts, pts


DEV_ABBR = {"smoke_detector": "SD", "sprinkler": "", "pull_station": "PS", "receptacle": "R", "light": "L",
            "switch": "S", "panel": "P", "hose_valve": "HV", "fdc": "FDC", "register": "G", "exhaust_fan": "EF",
            "submeter": "M", "cleanout": "CO", "hvac_unit": "AHU"}


def write_dxf(R: Router, lid, path: Path, title):
    import ezdxf
    doc = ezdxf.new("R2010", setup=True)
    msp = doc.modelspace()
    for name, aci in (("A-WALL", 7), ("A-OPEN", 8), ("A-ROOM", 9), ("A-CORE", 8), ("A-FIXT", 7),
                      ("G-TITLE", 7), ("G-STAMP", 1)):
        doc.layers.add(name, color=aci)
    for sysname, (abbr, _, aci, _, _) in SYSTEMS.items():
        doc.layers.add(f"M-{abbr}", color=aci)
    for w in [w for w in R.walls if w["level"] == lid]:
        mn, mx = bim.segment_box(w["start_m"], w["end_m"], 0, w["thickness_mm"] / 1000, 0)
        msp.add_lwpolyline([(mn[0], mn[1]), (mx[0], mn[1]), (mx[0], mx[1]), (mn[0], mx[1])], close=True,
                           dxfattribs={"layer": "A-WALL"})
    for s in R.spaces_by_level.get(lid, []):
        r = s["_rect"]
        msp.add_text(s["name"], height=0.18, dxfattribs={"layer": "A-ROOM"}).set_placement(
            ((r[0] + r[1]) / 2, (r[2] + r[3]) / 2 + 0.3))
    for c in R.cores:
        if lid in c["levels"]:
            r = c["_rect"]
            msp.add_lwpolyline(rect_poly(r), close=True, dxfattribs={"layer": "A-CORE"})
            msp.add_text(f"{c['id']} ({c['type']})", height=0.15, dxfattribs={"layer": "A-CORE"}).set_placement(
                (r[0] + 0.1, r[3] - 0.3))
    for f in [f for f in R.fixtures if f["level"] == lid]:
        x, y = f["at_m"]
        msp.add_circle((x, y), 0.12, dxfattribs={"layer": "A-FIXT"})
        msp.add_text(f["type"][:3].upper(), height=0.1, dxfattribs={"layer": "A-FIXT"}).set_placement((x + 0.13, y))
    lines, verts, pts = plan_layers(R, lid)
    for sysname, ls in lines.items():
        lay = f"M-{SYSTEMS[sysname][0]}"
        for a, b in ls:
            msp.add_line(a, b, dxfattribs={"layer": lay})
    for sysname, vs in verts.items():
        lay = f"M-{SYSTEMS[sysname][0]}"
        for x, y, riser in vs:
            msp.add_circle((x, y), 0.10 if riser else 0.04, dxfattribs={"layer": lay})
    for sysname, ps in pts.items():
        lay = f"M-{SYSTEMS[sysname][0]}"
        for x, y, typ in ps:
            msp.add_circle((x, y), 0.08, dxfattribs={"layer": lay})
            if DEV_ABBR.get(typ):
                msp.add_text(DEV_ABBR[typ], height=0.08, dxfattribs={"layer": lay}).set_placement((x + 0.09, y + 0.05))
    ext = rect_of([p for s in R.spaces_by_level[lid] for p in s["polygon_m"]])
    lx, ly = ext[1] + 2.0, ext[3]
    msp.add_text("LEGEND", height=0.3, dxfattribs={"layer": "G-TITLE"}).set_placement((lx, ly))
    for i, (sysname, (abbr, kind, aci, _, label)) in enumerate(SYSTEMS.items()):
        y = ly - 0.6 - i * 0.45
        msp.add_line((lx, y), (lx + 1.0, y), dxfattribs={"layer": f"M-{abbr}"})
        msp.add_text(f"{abbr}  {label}", height=0.18, dxfattribs={"layer": f"M-{abbr}"}).set_placement((lx + 1.2, y - 0.08))
    tb_y = ext[2] - 1.0
    msp.add_lwpolyline([(ext[0], tb_y), (ext[1] + 12, tb_y), (ext[1] + 12, tb_y - 6.5), (ext[0], tb_y - 6.5)],
                       close=True, dxfattribs={"layer": "G-TITLE"})
    lines_tb = [f"{R.brief.get('project', '')} — {title}", f"Coordination plan {lid}  |  units m  |  "
                f"{_dt.date.today().isoformat()}  |  Toolkit route_mep", DRAFT_STAMP, "Assumptions:"]
    lines_tb += [f"- {a[:150]}" for a in R.assumptions[:8]] + ["- full list: building_model.json (assumptions)"]
    for i, t in enumerate(lines_tb):
        msp.add_text(t, height=0.28 if i < 3 else 0.17, dxfattribs={"layer": "G-STAMP" if i == 2 else "G-TITLE"}
                     ).set_placement((ext[0] + 0.3, tb_y - 0.5 - i * 0.5 if i < 4 else tb_y - 2.3 - (i - 4) * 0.38))
    msp.add_text("DRAFT", height=1.2, dxfattribs={"layer": "G-STAMP"}).set_placement((ext[0], ext[3] + 1.0))
    doc.saveas(str(path))
    return path


def write_plan_pdf(R: Router, lid, path: Path, title):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.collections import LineCollection
    from matplotlib.patches import Rectangle
    fig = plt.figure(figsize=(16.5, 11.7))
    ax = fig.add_axes([0.04, 0.30, 0.70, 0.62])
    for w in [w for w in R.walls if w["level"] == lid]:
        mn, mx = bim.segment_box(w["start_m"], w["end_m"], 0, w["thickness_mm"] / 1000, 0)
        ax.add_patch(Rectangle((mn[0], mn[1]), mx[0] - mn[0], mx[1] - mn[1], fc="0.55", ec="0.3", lw=0.3))
    for s in R.spaces_by_level.get(lid, []):
        r = s["_rect"]
        ax.text((r[0] + r[1]) / 2, (r[2] + r[3]) / 2 + 0.35, s["name"], fontsize=5, ha="center", color="0.35")
    for c in R.cores:
        if lid in c["levels"]:
            r = c["_rect"]
            ax.add_patch(Rectangle((r[0], r[2]), r[1] - r[0], r[3] - r[2], fc="0.92", ec="0.5", lw=0.4, hatch="//",
                                   alpha=0.5))
    lines, verts, pts = plan_layers(R, lid)
    handles = []
    for sysname, (abbr, kind, _, rgb, label) in SYSTEMS.items():
        lw = 1.6 if kind == "duct" else 0.7
        if sysname in lines:
            ax.add_collection(LineCollection(lines[sysname], colors=rgb, linewidths=lw, alpha=0.9))
        for x, y, riser in verts.get(sysname, []):
            ax.plot(x, y, "o", ms=4 if riser else 1.5, mfc="none" if riser else rgb, mec=rgb, mew=0.8)
        for x, y, typ in pts.get(sysname, []):
            ax.plot(x, y, "s" if typ in ("panel", "hvac_unit", "submeter") else ".", ms=3, color=rgb)
        handles.append(plt.Line2D([], [], color=rgb, lw=2, label=f"{abbr}  {label}"))
    for f in [f for f in R.fixtures if f["level"] == lid]:
        ax.plot(*f["at_m"], "x", ms=3, color="k")
    handles.append(plt.Line2D([], [], color="k", marker="x", lw=0, label="fixture / appliance"))
    handles.append(plt.Line2D([], [], color="0.5", marker="o", mfc="none", lw=0, label="riser / vertical"))
    ax.set_aspect("equal")
    ax.autoscale_view()
    ax.set_xlabel("x [m]")
    ax.set_ylabel("y [m]")
    ax.set_title(f"{R.brief.get('project', '')} — coordination plan {lid} ({title})", fontsize=11)
    fig.legend(handles=handles, loc="upper left", bbox_to_anchor=(0.76, 0.92), fontsize=8, title="Legend")
    fig.text(0.04, 0.955, DRAFT_STAMP, fontsize=11, color="red", weight="bold")
    tb = fig.add_axes([0.04, 0.02, 0.92, 0.24])
    tb.set_xticks([])
    tb.set_yticks([])
    tb.text(0.005, 0.93, f"Project: {R.brief.get('project', '')}   Level: {lid}   Date: {_dt.date.today().isoformat()}"
            f"   Produced by Toolkit route_mep (concept auto-routing)   Units: m", fontsize=8, va="top")
    tb.text(0.005, 0.80, DRAFT_STAMP, fontsize=8, color="red", va="top")
    tb.text(0.005, 0.68, "Assumptions:", fontsize=7.5, weight="bold", va="top")
    for i, a in enumerate(R.assumptions[:10]):
        tb.text(0.005, 0.60 - i * 0.058, f"- {a[:210]}", fontsize=5.6, va="top")
    tb.text(0.62, 0.68, "Required inputs (ask, do not guess):", fontsize=7.5, weight="bold", va="top")
    for i, q in enumerate(sorted(set(R.required))[:10]):
        tb.text(0.62, 0.60 - i * 0.058, f"- {q[:110]}", fontsize=5.6, va="top")
    fig.savefig(path)
    plt.close(fig)
    return path


# ------------------------------------------------------------------ top level
def load_brief_plans(brief_path: Path):
    brief = json.loads(Path(brief_path).read_text())
    base = Path(brief_path).parent
    plans, req = [], []
    for p in brief.get("plans", []):
        fp = (base / p) if not Path(p).is_absolute() else Path(p)
        if fp.suffix.lower() != ".json":
            req.append(f"plan {fp.name}: convert with /blueprint-to-json (engine/blueprint.py) to blueprint JSON "
                       "first, then list the JSON in brief.plans")
            continue
        if not fp.exists():
            req.append(f"plan file not found: {fp}")
            continue
        bp = json.loads(fp.read_text())
        rep = validate_blueprint(bp)
        if not rep["valid"]:
            req.append(f"plan {fp.name} invalid: {rep['errors'][:3]}")
            continue
        plans.append(bp)
    if not brief.get("plans"):
        req.append("brief.plans: per-level blueprint JSON files")
    for k in ("use", "storeys", "units_per_floor", "code_family", "jurisdiction"):
        if brief.get(k) is None:
            req.append(f"brief.{k}")
    return brief, plans, req


class Progress:
    def __init__(self, totals: dict, enabled=True):
        self.totals, self.enabled = totals, enabled
        self.Y = sum(totals.values())
        self.X = 0
        self.done = {k: 0 for k in totals}

    def tick(self, system, n=1):
        self.X += n
        self.done[system] += n
        d, t = self.done[system], self.totals[system]
        if self.enabled and (d == t or d % max(1, t // 4) == 0):
            print(f"placed {self.X} / {self.Y} elements — {system} {d}/{t}", flush=True)


def route(brief_path: Path, out_dir: Path, progress=True) -> dict:
    t0 = time.time()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    brief, plans, req = load_brief_plans(Path(brief_path))
    if not plans:
        model = {"stamp": DRAFT_STAMP, "project": brief.get("project", ""), "brief": brief,
                 "assumptions": BASE_ASSUMPTIONS, "required_inputs": req, "levels": [], "spaces": [], "walls": [],
                 "doors": [], "windows": [], "cores": [], "fixtures": [], "devices": [], "segments": [],
                 "connections": [], "counts": {}}
        (out_dir / "building_model.json").write_text(json.dumps(model, indent=2))
        print(json.dumps({"verdict": "CHECK", "required_inputs": req}))
        return model
    R = Router(brief, plans, progress)
    R.required += req
    if progress:
        print(f"routing {len(R.level_ids)} levels — computing routes ...", flush=True)
    R.route_all()
    # placement pass: validate + count each element (live counter)
    totals: dict = {s: 0 for s in SYSTEMS}
    for s in R.segments:
        totals[s["system"]] += 1
    for d in R.devices:
        totals[d["system"]] += 1
    totals["fixtures"] = len(R.fixtures)
    P = Progress(totals, progress)
    counts = {k: {"placed": 0, "total": v} for k, v in totals.items()}
    seen = set()
    order = {k: i for i, k in enumerate(SYSTEMS)}
    for item in sorted(R.segments + R.devices, key=lambda x: order[x["system"]]):
        if item["id"] in seen:
            raise ValueError(f"duplicate id {item['id']}")
        seen.add(item["id"])
        counts[item["system"]]["placed"] += 1
        P.tick(item["system"])
    for f in R.fixtures:
        counts["fixtures"]["placed"] += 1
        P.tick("fixtures")
    project = brief.get("project", "Toolkit project")
    spaces = [{k: v for k, v in s.items() if not k.startswith("_")} for s in R.spaces]
    cores = [{"id": c["id"], "type": c["type"], "polygon_m": c["polygon_m"],
              "levels": [c["levels"][0], c["levels"][-1]], "enclosure_rating_h": c["enclosure_rating_h"]}
             for c in R.cores]
    connections = []
    for fid, c in R.conn.items():
        c2 = {"fixture": fid, "supply": c.get("supply", [])}
        for k in ("drain", "vent", "exhaust"):
            if c.get(k):
                c2[k] = c[k]
        connections.append(c2)
    fixtures = [{k: v for k, v in f.items() if k not in ("z_m", "unit")} for f in R.fixtures]
    model = {"stamp": DRAFT_STAMP, "project": project,
             "brief": {k: brief.get(k) for k in ("use", "storeys", "units_per_floor", "code_family",
                                                 "jurisdiction", "floor_to_floor_m")},
             "assumptions": R.assumptions, "required_inputs": sorted(set(R.required)),
             "levels": R.levels, "spaces": spaces, "walls": R.walls, "doors": R.doors, "windows": R.windows,
             "cores": cores, "fixtures": fixtures, "devices": R.devices, "segments": R.segments,
             "connections": connections, "counts": counts}
    if brief.get("site"):
        model["site"] = brief["site"]
    else:
        R.required.append("site block (plot polygon, ground level, fire department access points)")
    # IFC + clash
    ifc_els, clash_els = element_boxes(R)
    lv_ifc = [{"name": lv["id"], "elevation_m": lv["elevation_m"]} for lv in R.levels]
    bim.build_ifc(ifc_els, project, lv_ifc, R.assumptions[:12] + ["full list in building_model.json"],
                  out_dir / "model.ifc")
    (out_dir / "elements.json").write_text(json.dumps({"stamp": DRAFT_STAMP, "project": project,
                                                       "assumptions": R.assumptions, "elements": clash_els}))
    cres = run_clash(clash_els, out_dir, project, R.levels)
    # plans
    pdir = out_dir / "plans"
    pdir.mkdir(exist_ok=True)
    for lv in R.levels:
        write_dxf(R, lv["id"], pdir / f"{lv['id']}_coordination.dxf", "all MEP systems")
        write_plan_pdf(R, lv["id"], pdir / f"{lv['id']}_coordination.pdf", "all MEP systems")
    # BOQ + cost
    rows = boq_rows(R)
    boq_assump = R.assumptions[:6] + ["Quantities measured on routed centrelines (no fittings, waste or "
                                      "hangers); devices and fixtures counted per item.",
                                      "Codes MEP-* are not in the unit rates file (data/unit_rates.csv or the SAMPLE file): rates are Required inputs."]
    boq = quantities.write_boq_xlsx(rows, out_dir / "boq_mep.xlsx", boq_assump)
    cdir = out_dir / "cost"
    est = cost.estimate_from_boq(boq, cdir)
    est_json = json.loads((cdir / f"{boq.stem}_estimate.json").read_text())
    n_rate_missing = sum(1 for r in est_json["required_inputs"] if r.startswith("unit rate"))
    model["required_inputs"] = sorted(set(R.required) | {f"unit rates for {n_rate_missing} MEP BOQ codes in "
                                                         "data/unit_rates.csv or SAMPLE file (cost estimate incomplete)"}
                                      if n_rate_missing else set(R.required))
    model["summary"] = {"elements": sum(v["placed"] for v in counts.values()), "levels": len(R.levels),
                        "units": len(R.units), "clashes_hard": cres["n_hard"], "clashes_clearance":
                        cres["n_clearance"], "penetrations": cres["n_penetrations"],
                        "nudge_fallbacks": getattr(R, "nudge_fail", 0), "open_references": len(R.dangling),
                        "cost_total": est_json["outputs"]["total"], "runtime_s": None}
    model["summary"]["runtime_s"] = round(time.time() - t0, 1)
    (out_dir / "building_model.json").write_text(json.dumps(model, indent=1))
    summary = {"stamp": DRAFT_STAMP, "assumptions": R.assumptions, "required_inputs": model["required_inputs"],
               **model["summary"], "counts": {k: v["placed"] for k, v in counts.items()},
               "files": ["building_model.json", "model.ifc", "elements.json", "clash_summary.json",
                         "clash/coordination_report.pdf", "clash/clashes.json", "plans/*_coordination.dxf",
                         "plans/*_coordination.pdf", "boq_mep.xlsx", f"cost/{Path(est).name}"]}
    (out_dir / "route_summary.json").write_text(json.dumps(summary, indent=2))
    if progress:
        print(json.dumps({k: summary[k] for k in ("elements", "units", "clashes_hard", "clashes_clearance",
                                                  "penetrations", "runtime_s")}), flush=True)
    return model


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Full-building MEP auto-routing (Toolkit)")
    ap.add_argument("command", choices=["route", "sample-plans"])
    ap.add_argument("--input", default=None, help="brief.json (route) or optional brief overrides (sample-plans)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args(argv)
    if a.command == "sample-plans":
        over = json.loads(Path(a.input).read_text()) if a.input and Path(a.input).exists() else {}
        res = sample_plans(Path(a.out), over)
        print(json.dumps(res))
        return 0
    if not a.input:
        ap.error("route needs --input brief.json")
    m = route(Path(a.input), Path(a.out), progress=not a.quiet)
    return 0 if m.get("segments") else 2


if __name__ == "__main__":
    sys.exit(main())
