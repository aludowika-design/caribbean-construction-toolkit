"""Toolkit engine: mep-viewer. Concept coordination model — DRAFT, not for construction.

Reads <project>/05_bim/building_model.json (docs/specs/building_model_schema.md) and makes:

  html  --input building_model.json [--checks code_check.json] --out <dir> [--lang en|nl|es]
        -> <project>_coordination_viewer.html: ONE self-contained three.js page (three@0.160.0 from a
           pinned jsDelivr URL; clear message when offline). Stacked levels, exploded view, toggle per
           system, section cut, click-for-properties, live "X / Y elements" counter, code-check panel,
           "Assemble" fly-in animation. Works by double-click (file://).
  video --input building_model.json --out <dir> [--format reels|landscape|both] [--seconds 36]
        [--fps 30] [--lang en|nl|es] [--preview]
        -> <project>_assemble_<reels|landscape>.mp4 (1080x1920 / 1920x1080, H.264) rendered headless
           with Blender 4.5 Eevee: structure first, then each system flying in from above, orbit camera
           at about 10 deg/s, label "Concept coordination model — DRAFT".

Both write viewer_readme.md (with an Assumptions section) next to the outputs.
Palette and Blender path are reused from engine/render.py (MEP_COLOURS, SCHEMES, BLENDER).
"""
from __future__ import annotations

import argparse
import html
import json
import math
import shutil
import subprocess
import sys
import time
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.render import BLENDER, MEP_COLOURS, SCHEMES  # noqa: E402

MODEL_STAMP = "Concept coordination model — DRAFT"
NOT_FOR_CONSTRUCTION = "Concept only, not for construction. DRAFT — must be reviewed and sealed by a licensed professional engineer."
THREE_VERSION = "0.160.0"
THREE_CDN = f"https://cdn.jsdelivr.net/npm/three@{THREE_VERSION}"

_PAL = SCHEMES["warm_white"]
# Colours: architecture from the default warm white scheme, systems from render.MEP_COLOURS.
# standpipe is not in render.MEP_COLOURS -> darker red next to sprinkler (assumption, listed in readme).
CAT_COLOURS = {
    "structure": _PAL["IfcSlab"], "architecture": _PAL["IfcWall"], "fixtures": "#C9B79C",
    **MEP_COLOURS, "standpipe": "#B71C1C",
}
ELEMENT_COLOURS = {"core_stair": _PAL["IfcStair"], "core_elevator": "#BDB3A2", "core_shaft": "#CFC6B8",
                   "door": _PAL["IfcDoor"], "window": _PAL["IfcWindow"]}
SYSTEM_ORDER = ["drainage", "vent", "cold_water", "hot_water", "supply_air", "return_air", "exhaust",
                "sprinkler", "standpipe", "fire_alarm", "electrical"]
CAT_ORDER = ["structure", "architecture", "fixtures", *SYSTEM_ORDER]

LABELS = {
    "en": {"structure": "Structure", "architecture": "Architecture", "fixtures": "Fixtures & equipment",
           "cold_water": "Cold water", "hot_water": "Hot water", "drainage": "Drainage", "vent": "Vent",
           "supply_air": "Supply air", "return_air": "Return air", "exhaust": "Exhaust",
           "sprinkler": "Sprinkler", "standpipe": "Standpipe", "electrical": "Electrical",
           "fire_alarm": "Fire alarm", "subtitle": "MEP coordination", "systems": "Systems",
           "elements": "elements", "assemble": "Assemble", "skip": "Skip", "explode": "Exploded view",
           "section": "Section cut", "xray": "X-ray architecture", "levels": "Levels",
           "checks": "Code check", "passed": "checks passed", "clashes": "clashes",
           "nochecks": "No code check loaded — run /code-check and pass --checks.",
           "props": "Properties", "reset": "Reset view", "complete": "Complete"},
    "nl": {"structure": "Constructie", "architecture": "Architectuur", "fixtures": "Sanitair & toestellen",
           "cold_water": "Koud water", "hot_water": "Warm water", "drainage": "Riolering", "vent": "Ontluchting",
           "supply_air": "Toevoerlucht", "return_air": "Retourlucht", "exhaust": "Afzuiging",
           "sprinkler": "Sprinkler", "standpipe": "Blusleiding", "electrical": "Elektra",
           "fire_alarm": "Brandmelding", "subtitle": "Installatiecoördinatie", "systems": "Systemen",
           "elements": "elementen", "assemble": "Opbouwen", "skip": "Overslaan", "explode": "Uitgeschoven",
           "section": "Doorsnede", "xray": "Architectuur doorzichtig", "levels": "Verdiepingen",
           "checks": "Codecontrole", "passed": "controles OK", "clashes": "botsingen",
           "nochecks": "Geen codecontrole geladen — draai /code-check en geef --checks mee.",
           "props": "Eigenschappen", "reset": "Beeld herstellen", "complete": "Compleet"},
    "es": {"structure": "Estructura", "architecture": "Arquitectura", "fixtures": "Aparatos y equipos",
           "cold_water": "Agua fría", "hot_water": "Agua caliente", "drainage": "Drenaje", "vent": "Ventilación sanitaria",
           "supply_air": "Aire de impulsión", "return_air": "Aire de retorno", "exhaust": "Extracción",
           "sprinkler": "Rociadores", "standpipe": "Columna húmeda", "electrical": "Electricidad",
           "fire_alarm": "Alarma de incendio", "subtitle": "Coordinación MEP", "systems": "Sistemas",
           "elements": "elementos", "assemble": "Ensamblar", "skip": "Saltar", "explode": "Vista explosionada",
           "section": "Corte", "xray": "Arquitectura transparente", "levels": "Niveles",
           "checks": "Control normativo", "passed": "controles OK", "clashes": "colisiones",
           "nochecks": "Sin control normativo — ejecute /code-check y pase --checks.",
           "props": "Propiedades", "reset": "Restablecer vista", "complete": "Completo"},
}

DEVICE_SYSTEM = {"smoke_detector": "fire_alarm", "pull_station": "fire_alarm", "sprinkler": "sprinkler",
                 "hose_valve": "standpipe", "fdc": "standpipe", "receptacle": "electrical", "light": "electrical",
                 "switch": "electrical", "panel": "electrical", "submeter": "cold_water",
                 "register": "supply_air", "exhaust_fan": "exhaust", "cleanout": "drainage"}
# (width, depth, height) m and mounting height above floor m (None = ceiling)
DEVICE_DIMS = {"smoke_detector": ((0.15, 0.15, 0.06), None), "sprinkler": ((0.08, 0.08, 0.10), None),
               "pull_station": ((0.12, 0.06, 0.18), 1.2), "receptacle": ((0.08, 0.04, 0.08), 0.3),
               "light": ((0.30, 0.30, 0.06), None), "switch": ((0.08, 0.04, 0.08), 1.1),
               "panel": ((0.60, 0.20, 0.90), 1.4), "hose_valve": ((0.20, 0.20, 0.20), 1.2),
               "fdc": ((0.30, 0.20, 0.30), 0.9), "register": ((0.40, 0.40, 0.05), None),
               "exhaust_fan": ((0.30, 0.30, 0.15), None), "submeter": ((0.20, 0.10, 0.20), 1.2),
               "cleanout": ((0.12, 0.12, 0.10), 0.05)}
FIXTURE_DIMS = {"wc": (0.40, 0.70, 0.40, 0.0), "basin": (0.50, 0.40, 0.15, 0.80), "shower": (0.90, 0.90, 0.08, 0.0),
                "tub": (1.70, 0.75, 0.55, 0.0), "sink": (0.60, 0.50, 0.20, 0.75), "washer": (0.60, 0.60, 0.85, 0.0),
                "dishwasher": (0.60, 0.60, 0.85, 0.0), "dryer": (0.60, 0.60, 0.85, 0.0),
                "water_heater": (0.50, 0.50, 1.40, 0.0), "pump": (0.50, 0.40, 0.40, 0.0)}
SLAB_T_M = 0.20
ASSUMPTIONS = [
    "Geometry is schematic: walls, slabs, cores, fixtures and devices are boxes; pipes, round ducts and conduits "
    "are cylinders; rectangular ducts and cable trays are boxes (cable trays 100 mm deep when only a width is given).",
    "Slabs are not in the building-model schema: one 200 mm slab per level (top at level elevation) plus a roof "
    "slab is drawn over the bounding box of that level's walls, spaces and cores, unless the model has a 'slabs' list. "
    "Shaft openings in slabs are not cut.",
    "Cores and slab/space polygons are drawn as their bounding boxes; cores are split per level for the exploded view.",
    "In the video only, pipes/conduits thinner than 80 mm are drawn 80 mm thick so they read on a phone screen; "
    "the HTML viewer uses true sizes (minimum 15 mm).",
    "Devices without z use typical mounting heights (detectors/sprinklers/registers at ceiling, receptacles 0.3 m, "
    "switches 1.1 m, panels 1.4 m); fixtures use typical catalogue sizes. Display sizes, not design sizes.",
    "standpipe colour (#B71C1C) is added here because engine/render.py MEP_COLOURS has no standpipe entry.",
    "Doors are drawn only when their host wall exists; windows are oriented along the nearest wall on their level.",
    "Code-check results are shown exactly as read from code_check.json; the viewer does not re-check anything.",
    "Visual coordination aid only: it does not prove clearances, slopes, sizes or code compliance.",
]


# ---------------------------------------------------------------- model -> display primitives
def _r(v, n=3):
    return [round(float(x), n) for x in v]


def _size_label(seg: dict) -> str:
    s = seg.get("size_mm")
    if isinstance(s, (list, tuple)):
        return f"{s[0]:g}×{s[1]:g} mm"
    return f"Ø{float(s):g} mm" if s is not None else "—"


def _seg_section(seg: dict) -> tuple[str, float, float]:
    s = seg.get("size_mm", 50)
    if isinstance(s, (list, tuple)):
        return "box", max(s[0] / 1000, 0.015), max(s[1] / 1000, 0.015)
    d = max(float(s) / 1000, 0.015)
    if seg.get("kind") == "cable_tray":
        return "box", d, 0.10
    return "cyl", d, d


def _bbox(points):
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def _flat_box(eid, cat, lv, x0, y0, x1, y1, z0, z1, props, col=None):
    """Axis-aligned box as a 'beam' along x from (x0, ymid) to (x1, ymid)."""
    ym, zm = (y0 + y1) / 2, (z0 + z1) / 2
    e = {"id": eid, "c": cat, "lv": lv, "s": "box", "a": _r([x0, ym, zm]), "b": _r([x1, ym, zm]),
         "w": round(max(y1 - y0, 0.01), 3), "h": round(max(z1 - z0, 0.01), 3), "p": props}
    if abs(x1 - x0) < 0.01:
        e["b"][0] = round(x0 + 0.01, 3)
    if col:
        e["col"] = col
    return e


def _nearest_wall_dir(pt, walls):
    best, dvec = 1e18, (1.0, 0.0)
    for w in walls:
        (ax, ay), (bx, by) = w["start_m"][:2], w["end_m"][:2]
        vx, vy = bx - ax, by - ay
        L2 = vx * vx + vy * vy or 1e-9
        t = max(0.0, min(1.0, ((pt[0] - ax) * vx + (pt[1] - ay) * vy) / L2))
        d = (ax + t * vx - pt[0]) ** 2 + (ay + t * vy - pt[1]) ** 2
        if d < best:
            L = math.sqrt(L2)
            best, dvec = d, (vx / L, vy / L)
    return dvec


def build_scene(model: dict, lang: str = "en") -> dict:
    """Flatten building_model.json into display primitives shared by the HTML viewer and Blender."""
    lab = LABELS.get(lang, LABELS["en"])
    levels = sorted(model.get("levels", []), key=lambda lv: lv.get("elevation_m", 0.0))
    if not levels:
        raise ValueError("building_model.json has no levels")
    li = {lv["id"]: i for i, lv in enumerate(levels)}

    def lvl(level_id, z=None):
        if level_id in li:
            return li[level_id]
        if z is not None:  # nearest level below z
            cands = [i for i, lv in enumerate(levels) if lv.get("elevation_m", 0.0) <= z + 1e-6]
            return cands[-1] if cands else 0
        return 0

    def elev(i):
        return float(levels[i].get("elevation_m", 0.0))

    def height(i):
        return float(levels[i].get("height_m", model.get("brief", {}).get("floor_to_floor_m", 3.0)))

    def lname(i):
        return levels[i].get("name", levels[i]["id"])

    els: list[dict] = []
    walls = model.get("walls", [])
    wall_by_id = {w["id"]: w for w in walls}

    # cores, split per level
    for core in model.get("cores", []):
        rng = core.get("levels") or [levels[0]["id"], levels[-1]["id"]]
        i0, i1 = lvl(rng[0]), lvl(rng[-1])
        x0, y0, x1, y1 = _bbox(core["polygon_m"])
        ctype = core.get("type", "shaft")
        for i in range(min(i0, i1), max(i0, i1) + 1):
            els.append(_flat_box(f"{core['id']}@{levels[i]['id']}", "structure", i, x0, y0, x1, y1,
                                 elev(i), elev(i) + height(i),
                                 {"Type": f"core ({ctype})", "Level": lname(i),
                                  "Fire rating": f"{core.get('enclosure_rating_h', '—')} h"},
                                 ELEMENT_COLOURS.get(f"core_{ctype}", ELEMENT_COLOURS["core_shaft"])))

    # slabs (explicit, else derived per level + roof)
    if model.get("slabs"):
        for s in model["slabs"]:
            i = lvl(s.get("level"))
            x0, y0, x1, y1 = _bbox(s["polygon_m"])
            t = s.get("thickness_mm", SLAB_T_M * 1000) / 1000
            top = s.get("top_m", elev(i))
            els.append(_flat_box(s["id"], "structure", i, x0, y0, x1, y1, top - t, top,
                                 {"Type": "slab", "Level": lname(i), "Thickness": f"{t * 1000:g} mm"}))
    else:
        for i, lv in enumerate(levels):
            pts = [p for w in walls if lvl(w.get("level")) == i for p in (w["start_m"][:2], w["end_m"][:2])]
            pts += [p for sp in model.get("spaces", []) if lvl(sp.get("level")) == i for p in sp.get("polygon_m", [])]
            pts += [p for c in model.get("cores", []) for p in c.get("polygon_m", [])]
            if not pts:
                continue
            x0, y0, x1, y1 = _bbox(pts)
            els.append(_flat_box(f"SLAB-{lv['id']}", "structure", i, x0, y0, x1, y1, elev(i) - SLAB_T_M, elev(i),
                                 {"Type": "slab (derived)", "Level": lname(i), "Thickness": "200 mm (assumed)"}))
            if i == len(levels) - 1:
                top = elev(i) + height(i)
                els.append(_flat_box("SLAB-ROOF", "structure", i, x0, y0, x1, y1, top - SLAB_T_M, top,
                                     {"Type": "roof slab (derived)", "Level": lname(i),
                                      "Thickness": "200 mm (assumed)"}))

    # walls, doors, windows
    for w in walls:
        i = lvl(w.get("level"))
        h = float(w.get("height_m", height(i)))
        zm = elev(i) + h / 2
        els.append({"id": w["id"], "c": "architecture", "lv": i, "s": "box",
                    "a": _r([*w["start_m"][:2], zm]), "b": _r([*w["end_m"][:2], zm]),
                    "w": round(w.get("thickness_mm", 200) / 1000, 3), "h": round(h, 3),
                    "p": {"Type": "wall", "Level": lname(i), "Thickness": f"{w.get('thickness_mm', 200):g} mm",
                          "Fire rating": f"{w.get('fire_rating_h', 0)} h"}})
    for d in model.get("doors", []):
        w = wall_by_id.get(d.get("wall"))
        if not w:
            continue
        i = lvl(d.get("level", w.get("level")))
        (ax, ay), (bx, by) = w["start_m"][:2], w["end_m"][:2]
        L = math.hypot(bx - ax, by - ay) or 1.0
        ux, uy = (bx - ax) / L, (by - ay) / L
        half = d.get("width_mm", 900) / 2000
        cx, cy = d["at_m"][:2]
        zm = elev(i) + 1.05
        els.append({"id": d["id"], "c": "architecture", "lv": i, "s": "box",
                    "a": _r([cx - ux * half, cy - uy * half, zm]), "b": _r([cx + ux * half, cy + uy * half, zm]),
                    "w": round(w.get("thickness_mm", 200) / 1000 + 0.04, 3), "h": 2.1, "col": ELEMENT_COLOURS["door"],
                    "p": {"Type": "door" + (" (exit)" if d.get("exit") else ""), "Level": lname(i),
                          "Size": f"{d.get('width_mm', 900):g} mm", "Swing": d.get("swing", "—"),
                          "From": d.get("from_space", "—"), "To": d.get("to_space", "—")}})
    for wi in model.get("windows", []):
        i = lvl(wi.get("level"))
        lvl_walls = [w for w in walls if lvl(w.get("level")) == i] or walls
        ux, uy = _nearest_wall_dir(wi["at_m"], lvl_walls) if lvl_walls else (1.0, 0.0)
        half = wi.get("width_mm", 1200) / 2000
        hh = wi.get("height_mm", 1200) / 1000
        cx, cy = wi["at_m"][:2]
        zm = elev(i) + wi.get("sill_mm", 900) / 1000 + hh / 2
        els.append({"id": wi["id"], "c": "architecture", "lv": i, "s": "box",
                    "a": _r([cx - ux * half, cy - uy * half, zm]), "b": _r([cx + ux * half, cy + uy * half, zm]),
                    "w": 0.24, "h": round(hh, 3), "col": ELEMENT_COLOURS["window"],
                    "p": {"Type": "window" + (" (egress)" if wi.get("egress") else ""), "Level": lname(i),
                          "Size": f"{wi.get('width_mm', 1200):g}×{wi.get('height_mm', 1200):g} mm",
                          "Space": wi.get("space", "—"), "Openable": f"{wi.get('openable_area_m2', '—')} m²"}})

    # fixtures
    for f in model.get("fixtures", []):
        i = lvl(f.get("level"))
        fw, fd, fh, fz = FIXTURE_DIMS.get(f.get("type"), (0.5, 0.5, 0.5, 0.0))
        x, y = f["at_m"][:2]
        z0 = (f["at_m"][2] if len(f["at_m"]) > 2 else elev(i) + fz)
        els.append(_flat_box(f["id"], "fixtures", i, x - fw / 2, y - fd / 2, x + fw / 2, y + fd / 2, z0, z0 + fh,
                             {"Type": f.get("type", "fixture"), "Level": lname(i), "Space": f.get("space", "—"),
                              "DFU": f.get("dfu", "—"), "WSFU cold/hot": f"{f.get('wsfu_cold', '—')} / {f.get('wsfu_hot', '—')}"}))

    # devices
    for dv in model.get("devices", []):
        i = lvl(dv.get("level"))
        typ = dv.get("type", "device")
        sysk = dv.get("system") or DEVICE_SYSTEM.get(typ, "electrical")
        (dw, dd, dh), mount = DEVICE_DIMS.get(typ, ((0.2, 0.2, 0.2), 1.0))
        x, y = dv["at_m"][:2]
        if len(dv["at_m"]) > 2:
            zc = dv["at_m"][2]
        elif mount is None:
            zc = elev(i) + height(i) - SLAB_T_M - dh / 2
        else:
            zc = elev(i) + mount + dh / 2
        props = {"Type": typ, "System": lab.get(sysk, sysk), "Level": lname(i), "Space": dv.get("space", "—")}
        props.update({k: v for k, v in (dv.get("props") or {}).items() if isinstance(v, (str, int, float))})
        els.append(_flat_box(dv["id"], sysk, i, x - dw / 2, y - dd / 2, x + dw / 2, y + dd / 2,
                             zc - dh / 2, zc + dh / 2, props))

    # segments
    for s in model.get("segments", []):
        a, b = list(s["start_m"]), list(s["end_m"])
        i = lvl(s.get("level"), min(a[2], b[2]))
        shape, w, h = _seg_section(s)
        sysk = s.get("system", "electrical")
        props = {"System": lab.get(sysk, sysk), "Kind": s.get("kind", "—"), "Role": s.get("role", "—"),
                 "Size": _size_label(s), "Level": lname(i), "From": s.get("from", "—"), "To": s.get("to", "—"),
                 "Length": f"{math.dist(a, b):.2f} m"}
        if s.get("slope_pct") is not None:
            props["Slope"] = f"{s['slope_pct']:g} %"
        els.append({"id": s["id"], "c": sysk, "lv": i, "s": shape, "a": _r(a), "b": _r(b),
                    "w": round(w, 4), "h": round(h, 4), "p": props})

    # categories present, in display order
    present = {e["c"] for e in els}
    keys = [k for k in CAT_ORDER if k in present] + sorted(present - set(CAT_ORDER))
    cats = [{"key": k, "label": lab.get(k, k.replace("_", " ").title()),
             "colour": CAT_COLOURS.get(k, "#8C8C8C"),
             "total": sum(1 for e in els if e["c"] == k)} for k in keys]

    # assemble groups: structure+architecture level by level, then each category level by level
    groups: list[dict] = []
    gidx: dict[tuple, int] = {}
    order = [("structure", "architecture")] + [(k,) for k in keys if k not in ("structure", "architecture")]
    for phase in order:
        for i in range(len(levels)):
            for k in phase:
                if any(e["c"] == k and e["lv"] == i for e in els):
                    gidx[(k, i)] = len(groups)
                    groups.append({"cat": k, "lv": i, "phase": "structure" if k == "architecture" else k,
                                   "label": f"{lab.get('structure' if k == 'architecture' else k, k)} · {lname(i)}"})
    for e in els:
        e["g"] = gidx[(e["c"], e["lv"])]
    els.sort(key=lambda e: e["g"])

    pts = [p for e in els for p in (e["a"], e["b"])]
    bb = [min(p[0] for p in pts), min(p[1] for p in pts), min(p[2] for p in pts),
          max(p[0] for p in pts), max(p[1] for p in pts), max(p[2] for p in pts)]
    return {"stamp": MODEL_STAMP, "source_stamp": model.get("stamp", ""), "project": model.get("project", "project"),
            "lang": lang, "labels": lab,
            "levels": [{"id": lv["id"], "name": lname(i), "elevation_m": elev(i), "height_m": height(i)}
                       for i, lv in enumerate(levels)],
            "cats": cats, "groups": groups, "elements": els, "bbox": _r(bb),
            "assumptions": ASSUMPTIONS + list(model.get("assumptions", [])),
            "required_inputs": list(model.get("required_inputs", []))}


# ---------------------------------------------------------------- code_check.json
def load_checks(path: Path | None) -> dict | None:
    """Normalise code_check.json (tolerant: list or {checks|results: [...]}, pass flag or status string)."""
    if not path:
        return None
    raw = json.loads(Path(path).read_text())
    items = raw if isinstance(raw, list) else (raw.get("checks") or raw.get("results") or [])
    checks = []
    for c in items:
        if "passed" in c:
            ok = bool(c["passed"])
        else:
            ok = str(c.get("status", c.get("verdict", ""))).strip().lower() in ("pass", "passed", "ok", "true", "✓")
        unit = c.get("unit", "")
        fmt = (lambda v: "—" if v is None else f"{v:g} {unit}".strip() if isinstance(v, (int, float)) else str(v))
        checks.append({"id": str(c.get("id", "")), "text": str(c.get("check") or c.get("title") or c.get("name")
                                                                or c.get("description") or c.get("id", "check")),
                       "passed": ok, "measured": fmt(c.get("measured")), "limit": fmt(c.get("limit")),
                       "clause": str(c.get("clause") or "clause to be verified"),
                       "verified": bool(c.get("verified", False)), "fix": str(c.get("fix") or c.get("proposed_fix") or ""),
                       "elements": [str(x) for x in (c.get("elements") or c.get("element_ids") or [])]})
    summ = raw.get("summary", {}) if isinstance(raw, dict) else {}
    cl = raw.get("clashes", summ.get("clashes", raw.get("n_clashes", 0) if isinstance(raw, dict) else 0)) \
        if isinstance(raw, dict) else 0
    n_clash = len(cl) if isinstance(cl, list) else int(cl or 0)
    return {"passed": sum(c["passed"] for c in checks), "total": len(checks), "clashes": n_clash,
            "checks": checks, "stamp": (raw.get("stamp", "") if isinstance(raw, dict) else "")}


# ---------------------------------------------------------------- HTML
def _checks_html(checks: dict | None, lab: dict) -> str:
    if not checks:
        return f'<div class="ck-summary muted">{html.escape(lab["nochecks"])}</div>'
    rows = []
    for c in checks["checks"]:
        mark, cls = ("✓", "ok") if c["passed"] else ("✗", "bad")
        clause = html.escape(c["clause"]) + ("" if c["verified"] else ' <span class="unv">unverified</span>')
        fix = f'<div class="ck-fix">Fix: {html.escape(c["fix"])}</div>' if (c["fix"] and not c["passed"]) else ""
        rows.append(f'<li class="ck {cls}" data-elements="{html.escape(",".join(c["elements"]))}">'
                    f'<span class="mk">{mark}</span><div><div class="ck-t">{html.escape(c["text"])}</div>'
                    f'<div class="ck-m">{html.escape(c["measured"])} vs {html.escape(c["limit"])} · {clause}</div>'
                    f'{fix}</div></li>')
    return (f'<div class="ck-summary">{checks["passed"]}/{checks["total"]} {html.escape(lab["passed"])} · '
            f'{checks["clashes"]} {html.escape(lab["clashes"])}</div><ul class="ck-list">{"".join(rows)}</ul>')


def render_html(scene: dict, checks: dict | None) -> str:
    lab = scene["labels"]
    total = len(scene["elements"])
    toggles = "".join(
        f'<label class="sys" data-cat="{c["key"]}"><input type="checkbox" class="sys-toggle" data-cat="{c["key"]}" '
        f'checked><span class="sw" style="background:{c["colour"]}"></span><span class="sl">{html.escape(c["label"])}'
        f'</span><span class="cnt"><b class="placed" data-cat="{c["key"]}">{c["total"]}</b> / {c["total"]}</span></label>'
        for c in scene["cats"])
    levels = "".join(f'<label class="chip"><input type="checkbox" class="lv-toggle" data-lv="{i}" checked>'
                     f'{html.escape(lv["name"])}</label>' for i, lv in enumerate(scene["levels"]))
    data = json.dumps({**scene, "checks": checks}, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    rep = {"%%TITLE%%": html.escape(f'{scene["project"]} — {lab["subtitle"]}'),
           "%%PROJECT%%": html.escape(scene["project"]), "%%SUBTITLE%%": html.escape(lab["subtitle"]),
           "%%STAMP%%": html.escape(MODEL_STAMP), "%%NFC%%": html.escape(NOT_FOR_CONSTRUCTION),
           "%%TOTAL%%": str(total), "%%ELEMENTS%%": html.escape(lab["elements"]), "%%TOGGLES%%": toggles,
           "%%LEVELS%%": levels, "%%CHECKS%%": _checks_html(checks, lab), "%%CDN%%": THREE_CDN,
           "%%THREEV%%": THREE_VERSION, "%%DATA%%": data, "%%LANG%%": scene["lang"]}
    for k in ("systems", "assemble", "skip", "explode", "section", "xray", "levels", "checks", "props", "reset"):
        rep[f"%%L_{k.upper()}%%"] = html.escape(lab[k])
    out = HTML_TEMPLATE
    for k, v in rep.items():
        out = out.replace(k, v)
    return out


def write_readme(out_dir: Path, scene: dict, kind: str, files: list[Path], extra: list[str] | None = None) -> Path:
    lines = [f"# {scene['project']} — viewer outputs", "", f"**{MODEL_STAMP}.** {NOT_FOR_CONSTRUCTION}", "",
             "## Files"] + [f"- `{f.name}`" for f in files] + [""]
    if kind == "html":
        lines += ["## How to open", "Double-click the HTML file (works from file://). The 3D engine three.js "
                  f"{THREE_VERSION} is loaded from {THREE_CDN}; without internet the page shows a message and only "
                  "the panels (systems, counts, code check) are visible.", "",
                  "Controls: drag = orbit, right-drag = pan, wheel = zoom; click an element for its properties; "
                  "click a ✗ check to highlight the elements it names.", ""]
    lines += ["## Model summary", f"- Levels: {len(scene['levels'])}",
              f"- Elements shown: {len(scene['elements'])}"]
    lines += [f"  - {c['label']}: {c['total']}" for c in scene["cats"]]
    lines += [""] + (extra or []) + ["## Assumptions"] + [f"- {a}" for a in scene["assumptions"]]
    if scene["required_inputs"]:
        lines += ["", "## Required inputs (from the model)"] + [f"- {r}" for r in scene["required_inputs"]]
    p = out_dir / "viewer_readme.md"
    p.write_text("\n".join(lines) + "\n")
    return p


def write_html(model_path: Path, out_dir: Path, checks_path: Path | None = None, lang: str = "en") -> Path:
    model = json.loads(Path(model_path).read_text())
    scene = build_scene(model, lang)
    checks = load_checks(checks_path)
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{scene['project']}_coordination_viewer.html"
    out.write_text(render_html(scene, checks), encoding="utf-8")
    extra = []
    if checks:
        extra = ["## Code check", f"- {checks['passed']}/{checks['total']} checks passed · {checks['clashes']} clashes "
                 f"(read from `{Path(checks_path).name}`)", ""]
    write_readme(out_dir, scene, "html", [out], extra)
    return out


# ---------------------------------------------------------------- video (Blender headless)
FORMATS = {"reels": (1080, 1920), "landscape": (1920, 1080)}
PREVIEW_FORMATS = {"reels": (180, 320), "landscape": (320, 180)}

BLENDER_VIDEO_SCRIPT = r'''
import bpy, json, math, sys
from mathutils import Vector, Matrix
cfg = json.load(open(sys.argv[sys.argv.index("--") + 1]))
S = cfg["scene"]
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
for eng in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"):
    try:
        sc.render.engine = eng; break
    except TypeError:
        pass
try: sc.eevee.taa_render_samples = cfg["samples"]
except Exception: pass
sc.render.resolution_x, sc.render.resolution_y = cfg["res"]
sc.render.resolution_percentage = 100
sc.render.fps = cfg["fps"]
sc.frame_start, sc.frame_end = 1, cfg["frames"]
sc.view_settings.view_transform = "Standard"   # exact system colours (coordination legend)
sc.render.image_settings.file_format = "FFMPEG"
sc.render.ffmpeg.format = "MPEG4"; sc.render.ffmpeg.codec = "H264"
sc.render.ffmpeg.constant_rate_factor = cfg["crf"]; sc.render.ffmpeg.ffmpeg_preset = "GOOD"
sc.render.ffmpeg.gopsize = cfg["fps"]
sc.render.filepath = cfg["out"]

def hexrgb(h):  # sRGB hex -> Blender linear RGB
    h = h.lstrip("#"); c = [int(h[i:i+2], 16) / 255 for i in (0, 2, 4)]
    return tuple(v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in c)

MATS = {}
def mat(col, alpha=1.0, emit=False):
    key = (col, alpha, emit)
    if key in MATS: return MATS[key]
    m = bpy.data.materials.new(f"m_{col}_{alpha}_{emit}"); m.use_nodes = True
    nt = m.node_tree; b = nt.nodes["Principled BSDF"]; rgb = hexrgb(col)
    b.inputs["Base Color"].default_value = (*rgb, 1); b.inputs["Roughness"].default_value = 0.6
    if emit:  # flat overlay colour, unaffected by lights
        em = nt.nodes.new("ShaderNodeEmission"); em.inputs[0].default_value = (*rgb, 1)
        nt.links.new(em.outputs[0], nt.nodes["Material Output"].inputs["Surface"])
    if alpha < 1:
        b.inputs["Alpha"].default_value = alpha
        try: m.surface_render_method = "BLENDED"
        except Exception: m.blend_method = "BLEND"
    MATS[key] = m; return m

UNIT_BOX = [(x, y, z) for x in (-.5, .5) for y in (-.5, .5) for z in (-.5, .5)]
BOX_F = [(0,1,3,2),(4,6,7,5),(0,4,5,1),(2,3,7,6),(0,2,6,4),(1,5,7,3)]
N = 8
CYL = [(x, .5*math.cos(2*math.pi*k/N), .5*math.sin(2*math.pi*k/N)) for x in (-.5, .5) for k in range(N)]
CYL_F = [tuple(range(N))[::-1], tuple(range(N, 2*N))] + [(k, (k+1) % N, N+(k+1) % N, N+k) for k in range(N)]

def basis(a, b):
    a, b = Vector(a), Vector(b); d = b - a; L = max(d.length, 0.01); x = d.normalized() if d.length > 1e-9 else Vector((1,0,0))
    ref = Vector((0,0,1)) if abs(x.z) < 0.99 else Vector((1,0,0))
    z = (ref - ref.dot(x) * x).normalized(); y = z.cross(x)
    return (a + b) / 2, x, y, z, L

cats = {c["key"]: c for c in S["cats"]}
XRAY = {"architecture": 0.18, "structure": 0.35}
MEP_MIN = cfg.get("mep_min_m", 0.08)   # video only: thin MEP drawn at least this thick so it reads on a phone
groups = {}
for e in S["elements"]:
    c, x, y, z, L = basis(e["a"], e["b"])
    sx = (L, e["w"], e["h"]) if e["c"] in XRAY or e["c"] == "fixtures" else (L, max(e["w"], MEP_MIN), max(e["h"], MEP_MIN))
    verts, faces = (UNIT_BOX, BOX_F) if e["s"] == "box" else (CYL, CYL_F)
    col = e.get("col") or cats[e["c"]]["colour"]
    g = groups.setdefault(e["g"], {})
    vs, fs = g.setdefault(col, ([], []))
    o = len(vs)
    for (u, v, w) in verts:
        vs.append(c + x * (u * sx[0]) + y * (v * sx[1]) + z * (w * sx[2]))
    fs.extend(tuple(o + i for i in f) for f in faces)

bb = S["bbox"]; ctr = Vector(((bb[0]+bb[3])/2, (bb[1]+bb[4])/2, (bb[2]+bb[5])/2))
size = Vector((bb[3]-bb[0], bb[4]-bb[1], bb[5]-bb[2])); R = size.length / 2
fly_h = size.z * 0.8 + 8.0
fps = cfg["fps"]; F = cfg["frames"]
t0, t1 = cfg["assemble_s"]; fly = cfg["fly_s"]
ng = len(S["groups"])
starts = [t0 + (t1 - t0 - fly) * (i / max(ng - 1, 1)) for i in range(ng)]

for gi, colmap in groups.items():
    grp = S["groups"][gi]
    alpha = XRAY.get(grp["cat"], 1.0)
    me = bpy.data.meshes.new(f"g{gi}")
    allv, allf, mats_idx = [], [], []
    obj = bpy.data.objects.new(f"G{gi:03d}_{grp['cat']}_L{grp['lv']}", me); sc.collection.objects.link(obj)
    for mi, (col, (vs, fs)) in enumerate(colmap.items()):
        o = len(allv); allv += vs; allf += [tuple(o + i for i in f) for f in fs]; mats_idx += [mi] * len(fs)
        me.materials.append(mat(col, alpha if col not in ("#9DB8B0",) else 0.3))
    me.from_pydata([tuple(v) for v in allv], [], allf); me.update()
    if alpha < 1:
        try: obj.visible_shadow = False
        except Exception: pass
    for p, mi in zip(me.polygons, mats_idx): p.material_index = mi
    f_start = 1 + starts[gi] * fps; f_end = f_start + fly * fps
    obj.hide_render = True; obj.keyframe_insert("hide_render", frame=max(1, f_start - 1))
    obj.hide_render = False; obj.keyframe_insert("hide_render", frame=f_start)
    obj.location = (0, 0, fly_h); obj.keyframe_insert("location", index=2, frame=f_start)
    obj.location = (0, 0, 0); obj.keyframe_insert("location", index=2, frame=f_end)
    for fc in obj.animation_data.action.fcurves:
        for kp in fc.keyframe_points:
            if fc.data_path == "location":
                kp.interpolation = "CUBIC"; kp.easing = "EASE_OUT"
            else:
                kp.interpolation = "CONSTANT"

# ground + world + light
bpy.ops.mesh.primitive_plane_add(size=R * 80 + 200, location=(ctr.x, ctr.y, bb[2] - 0.25))
bpy.context.object.data.materials.append(mat("#DCD3C4"))
world = bpy.data.worlds.new("w"); sc.world = world; world.use_nodes = True
wn = world.node_tree; bg = wn.nodes["Background"]          # dim fill light, full-strength visible sky
bg.inputs[0].default_value = (*hexrgb("#EDE8DF"), 1); bg.inputs[1].default_value = 0.55
bg2 = wn.nodes.new("ShaderNodeBackground"); bg2.inputs[0].default_value = (*hexrgb("#EDE8DF"), 1)
lp = wn.nodes.new("ShaderNodeLightPath"); mix = wn.nodes.new("ShaderNodeMixShader")
wn.links.new(lp.outputs["Is Camera Ray"], mix.inputs[0]); wn.links.new(bg.outputs[0], mix.inputs[1])
wn.links.new(bg2.outputs[0], mix.inputs[2]); wn.links.new(mix.outputs[0], wn.nodes["World Output"].inputs[0])
sun = bpy.data.objects.new("sun", bpy.data.lights.new("sun", "SUN")); sc.collection.objects.link(sun)
sun.data.energy = 2.2; sun.rotation_euler = (math.radians(50), 0, math.radians(135))

# camera on an orbiting pivot, ~10 deg/s (user preference), looking at the model centre
pivot = bpy.data.objects.new("pivot", None); sc.collection.objects.link(pivot); pivot.location = ctr
cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam")); sc.collection.objects.link(cam); sc.camera = cam
W, H = cfg["res"]; cam.data.lens = 30 if W >= H else 24; cam.data.clip_start = 0.05; cam.data.clip_end = R * 200 + 1000
half_fov = math.atan(18 / cam.data.lens)                     # along the larger image side
fov_small = math.atan(math.tan(half_fov) * min(W, H) / max(W, H))
dist = R / math.sin(fov_small) * (1.05 if W >= H else 1.0)
elev_a = math.radians(28)
cam.parent = pivot
cam.location = (0, -dist * math.cos(elev_a), dist * math.sin(elev_a))
tr = cam.constraints.new("TRACK_TO"); tr.target = pivot; tr.track_axis = "TRACK_NEGATIVE_Z"; tr.up_axis = "UP_Y"
pivot.rotation_euler = (0, 0, math.radians(-30)); pivot.keyframe_insert("rotation_euler", index=2, frame=1)
pivot.rotation_euler = (0, 0, math.radians(-30 + cfg["deg_per_s"] * F / fps)); pivot.keyframe_insert("rotation_euler", index=2, frame=F)
for kp in pivot.animation_data.action.fcurves[0].keyframe_points: kp.interpolation = "LINEAR"

# overlay text (camera-locked), charcoal band + cream text; no blue in chrome
font = None
for fp in cfg["fonts"]:
    try: font = bpy.data.fonts.load(fp); break
    except Exception: pass
d = 1.0
hh = d * math.tan(half_fov) * (min(W, H) / max(W, H) if W >= H else 1.0)   # half-height at distance d
hw = hh * W / H
def text(body, y_frac, size_frac, col="#F4F1EA", name="t"):
    cu = bpy.data.curves.new(name, "FONT"); cu.body = body; cu.align_x = "CENTER"; cu.align_y = "CENTER"
    if font: cu.font = font
    cu.size = hh * size_frac
    ob = bpy.data.objects.new(name, cu); sc.collection.objects.link(ob); ob.parent = cam
    ob.location = (0, hh * y_frac, -d); ob.data.materials.append(mat(col, emit=True)); return ob
def band(y_frac, h_frac, name, col="#2B2A28", w_frac=1.0, dz=0.001):
    me = bpy.data.meshes.new(name)
    bw = hw * w_frac
    me.from_pydata([(-bw, -hh*h_frac/2, 0), (bw, -hh*h_frac/2, 0), (bw, hh*h_frac/2, 0), (-bw, hh*h_frac/2, 0)], [], [(0,1,2,3)])
    ob = bpy.data.objects.new(name, me); sc.collection.objects.link(ob); ob.parent = cam
    ob.location = (0, hh * y_frac, -d - dz); me.materials.append(mat(col, emit=True)); return ob
small = W < H
tsz = 0.045 if small else 0.06
band(-0.86, 0.28, "band_bottom"); band(0.90, 0.20, "band_top")
text(cfg["stamp"], -0.935, tsz * 0.85, col="#D9D1C4", name="stamp")
text(cfg["title"], 0.90, tsz * 1.1, name="title")
# phase captions, one object each, shown while that phase assembles
phases = []
for gi, g in enumerate(S["groups"]):
    if not phases or phases[-1][0] != g["phase"]:
        phases.append([g["phase"], starts[gi], starts[gi] + fly])
    else:
        phases[-1][2] = starts[gi] + fly
phases.append(["__complete__", t1, F / fps + 1])
for k, (ph, a, b) in enumerate(phases):
    label = cfg["complete"] if ph == "__complete__" else S["labels"].get(ph, ph)
    colour = "#F4F1EA" if ph in ("structure", "__complete__") else next((c["colour"] for c in S["cats"] if c["key"] == ph), "#F4F1EA")
    ob = text(label, -0.80, tsz * 1.25, name=f"cap{k}")
    bar = band(-0.875, 0.014, f"bar{k}", col=colour, w_frac=0.18, dz=0.0005)
    fa, fb = 1 + a * fps, 1 + (b if k == len(phases) - 1 else phases[k + 1][1]) * fps
    for o in (ob, bar):
        for fr, hid in ((1, True), (fa, False), (fb, True)):
            o.hide_render = hid; o.keyframe_insert("hide_render", frame=max(1, fr))
        for fc in o.animation_data.action.fcurves:
            for kp in fc.keyframe_points: kp.interpolation = "CONSTANT"

bpy.ops.render.render(animation=True)
'''


def _fonts() -> list[str]:
    cands = [Path.home() / "Library/Fonts/LeagueSpartan-SemiBold.ttf", Path("/Library/Fonts/LeagueSpartan-SemiBold.ttf"),
             Path("/System/Library/Fonts/Supplemental/Arial.ttf"), Path("/Library/Fonts/Arial.ttf")]
    return [str(p) for p in cands if p.exists()]


def render_video(model_path: Path, out_dir: Path, fmt: str = "both", seconds: float = 36.0, fps: int = 30,
                 lang: str = "en", preview: bool = False, timeout_s: int = 7200) -> list[Path]:
    if not BLENDER.exists():
        raise SystemExit(f"Blender not found at {BLENDER}")
    model = json.loads(Path(model_path).read_text())
    scene = build_scene(model, lang)
    out_dir.mkdir(parents=True, exist_ok=True)
    if preview:
        seconds, fps = min(seconds, 3.0), 12
    if not preview and not 30 <= seconds <= 45:
        print(f"note: {seconds}s is outside the 30–45 s target length")
    fmts = ["reels", "landscape"] if fmt == "both" else [fmt]
    lab = scene["labels"]
    outs, timings = [], []
    for f in fmts:
        res = (PREVIEW_FORMATS if preview else FORMATS)[f]
        frames = max(2, int(round(seconds * fps)))
        name = f"{scene['project']}_assemble_{f}{'_preview' if preview else ''}"
        tmp_base = out_dir / f"_{name}_"
        cfg = {"scene": scene, "res": list(res), "fps": fps, "frames": frames, "samples": 1 if preview else 16,
               "crf": "LOW" if preview else "HIGH", "out": str(tmp_base),
               "assemble_s": [0.08 * seconds, 0.78 * seconds], "fly_s": min(1.4, seconds * 0.06),
               "deg_per_s": 10.0, "stamp": MODEL_STAMP, "title": f"{scene['project']} — {lab['subtitle']}",
               "complete": lab["complete"], "fonts": _fonts()}
        cfg_p = out_dir / f"_{name}_cfg.json"
        script = out_dir / "_blender_viewer_video.py"
        cfg_p.write_text(json.dumps(cfg))
        script.write_text(BLENDER_VIDEO_SCRIPT)
        t = time.time()
        proc = subprocess.run([str(BLENDER), "-b", "--factory-startup", "-P", str(script), "--", str(cfg_p)],
                              capture_output=True, text=True, timeout=timeout_s)
        produced = sorted(out_dir.glob(f"_{name}_*.mp4"))
        if proc.returncode != 0 or not produced:
            raise RuntimeError(f"Blender video failed ({proc.returncode}):\n{proc.stdout[-3000:]}\n{proc.stderr[-3000:]}")
        final = out_dir / f"{name}.mp4"
        shutil.move(str(produced[-1]), final)
        cfg_p.unlink(missing_ok=True)
        script.unlink(missing_ok=True)
        timings.append(f"- `{final.name}`: {res[0]}×{res[1]}, {frames} frames at {fps} fps "
                       f"({frames / fps:.1f} s), rendered in {time.time() - t:.0f} s")
        outs.append(final)
    write_readme(out_dir, scene, "video", outs, ["## Render log", *timings,
                 "- Engine: Blender 4.5 Eevee, H.264 MP4; assemble order: structure + architecture level by level, "
                 "then each system level by level; camera orbits at 10°/s.", ""])
    return outs


# ---------------------------------------------------------------- CLI
def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=f"Toolkit mep-viewer ({MODEL_STAMP})")
    p.add_argument("command", choices=["html", "video"])
    p.add_argument("--input", required=True, help="building_model.json")
    p.add_argument("--checks", help="code_check.json (html only)")
    p.add_argument("--out", required=True)
    p.add_argument("--lang", default="en", choices=sorted(LABELS))
    p.add_argument("--format", default="both", choices=["reels", "landscape", "both"])
    p.add_argument("--seconds", type=float, default=36.0)
    p.add_argument("--fps", type=int, default=30)
    p.add_argument("--preview", action="store_true", help="low resolution, ~3 s, 12 fps (tests)")
    a = p.parse_args(argv)
    if a.command == "html":
        print(write_html(Path(a.input), Path(a.out), Path(a.checks) if a.checks else None, a.lang))
    else:
        for f in render_video(Path(a.input), Path(a.out), a.format, a.seconds, a.fps, a.lang, a.preview):
            print(f)
    return 0


HTML_TEMPLATE = r"""<!doctype html>
<html lang="%%LANG%%">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>%%TITLE%%</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=League+Spartan:wght@400;600&display=swap" rel="stylesheet">
<style>
:root{--bg:#EDE8DF;--panel:rgba(250,248,244,.94);--ink:#2B2A28;--muted:#7A7268;--line:#D9D1C4;
--accent:#8A5A3B;--ok:#4E7D4A;--bad:#B3261E;--draft:#C0562F}
*{box-sizing:border-box}
html,body{margin:0;height:100%;background:var(--bg);color:var(--ink);
font:13px/1.4 "League Spartan","Helvetica Neue",Helvetica,Arial,sans-serif;overflow:hidden}
#c{position:fixed;inset:0}
.panel{position:fixed;background:var(--panel);border:1px solid var(--line);border-radius:10px;
box-shadow:0 2px 12px rgba(43,42,40,.08);padding:12px 14px;overflow:auto}
#left{top:12px;left:12px;width:290px;max-height:calc(100% - 24px)}
#right{top:12px;right:12px;width:330px;max-height:calc(60% - 24px)}
#props{right:12px;bottom:44px;width:330px;max-height:38%;display:none}
h1{font-size:17px;margin:0;font-weight:600;letter-spacing:.02em}
h2{font-size:11px;text-transform:uppercase;letter-spacing:.12em;color:var(--muted);margin:14px 0 6px;font-weight:600}
.badge{display:inline-block;margin-top:6px;padding:3px 8px;border-radius:4px;background:var(--draft);color:#fff;
font-size:11px;font-weight:600;letter-spacing:.04em}
.total{font-size:15px;margin-top:8px}.total b{font-size:20px}
.sys{display:flex;align-items:center;gap:7px;padding:3px 0;cursor:pointer}
.sw{width:12px;height:12px;border-radius:3px;flex:none;border:1px solid rgba(0,0,0,.15)}
.sl{flex:1}.cnt{color:var(--muted);font-variant-numeric:tabular-nums}.cnt b{color:var(--ink)}
.row{display:flex;align-items:center;gap:8px;margin:6px 0}
.row input[type=range]{flex:1;accent-color:var(--accent)}
select,button{font:inherit;color:var(--ink)}
button{background:var(--accent);color:#fff;border:0;border-radius:6px;padding:6px 12px;cursor:pointer;font-weight:600}
button.ghost{background:transparent;color:var(--accent);border:1px solid var(--accent)}
.chip{display:inline-flex;gap:4px;align-items:center;margin:0 6px 4px 0;padding:2px 7px;border:1px solid var(--line);
border-radius:12px;cursor:pointer}
input[type=checkbox]{accent-color:var(--accent)}
.ck-summary{font-size:15px;font-weight:600;margin:6px 0}
.muted{color:var(--muted);font-weight:400;font-size:13px}
.ck-list{list-style:none;margin:0;padding:0}
.ck{display:flex;gap:8px;padding:6px 0;border-top:1px solid var(--line)}
.ck .mk{font-weight:700;width:14px;flex:none}.ck.ok .mk{color:var(--ok)}.ck.bad .mk{color:var(--bad)}
.ck.bad{cursor:pointer}.ck-m{color:var(--muted);font-size:12px}.ck-fix{font-size:12px;color:var(--accent)}
.unv{font-size:10px;border:1px solid var(--muted);border-radius:3px;padding:0 3px}
table{border-collapse:collapse;width:100%}td{padding:2px 4px;border-top:1px solid var(--line);vertical-align:top}
td:first-child{color:var(--muted);width:38%}
#stamp{position:fixed;left:50%;bottom:10px;transform:translateX(-50%);background:rgba(43,42,40,.82);color:#F4F1EA;
padding:5px 14px;border-radius:4px;font-weight:600;letter-spacing:.06em;pointer-events:none;white-space:nowrap}
#phase{position:fixed;left:50%;top:14px;transform:translateX(-50%);background:var(--panel);border:1px solid var(--line);
padding:5px 14px;border-radius:14px;font-weight:600;display:none}
#offline{position:fixed;left:50%;top:50%;transform:translate(-50%,-50%);max-width:420px;background:var(--panel);
border:2px solid var(--draft);border-radius:10px;padding:18px;text-align:center;display:none}
.nfc{color:var(--muted);font-size:11px;margin-top:6px}
@media (max-width:760px){#left{width:calc(100% - 24px);max-height:38%}#right{top:auto;bottom:44px;left:12px;
width:calc(100% - 24px);max-height:22%}#props{bottom:auto;top:40%;left:12px;width:calc(100% - 24px)}
#phase{top:calc(38% + 20px)}}
</style>
<script type="importmap">{"imports":{"three":"%%CDN%%/build/three.module.js","three/addons/":"%%CDN%%/examples/jsm/"}}</script>
</head>
<body>
<div id="c"></div>
<div id="left" class="panel">
  <h1>%%PROJECT%%</h1><div class="muted">%%SUBTITLE%%</div>
  <div class="badge" id="draft-label">%%STAMP%%</div>
  <div class="total" id="counter"><b id="placed-total">%%TOTAL%%</b> / <span id="grand-total">%%TOTAL%%</span> %%ELEMENTS%%</div>
  <div class="row"><button id="assemble">%%L_ASSEMBLE%%</button><button id="skip" class="ghost">%%L_SKIP%%</button>
  <button id="reset" class="ghost">%%L_RESET%%</button></div>
  <h2>%%L_SYSTEMS%%</h2><div id="systems">%%TOGGLES%%</div>
  <h2>%%L_LEVELS%%</h2><div id="levels">%%LEVELS%%</div>
  <h2>%%L_EXPLODE%%</h2><div class="row"><input type="range" id="explode" min="0" max="100" value="0"><span id="explode-v">0 m</span></div>
  <h2>%%L_SECTION%%</h2><div class="row"><select id="sec-axis"><option value="z">Z ↓</option><option value="x">X</option>
  <option value="y">Y</option></select><input type="range" id="section" min="0" max="1000" value="1000"></div>
  <label class="row"><input type="checkbox" id="xray" checked>%%L_XRAY%%</label>
  <div class="nfc">%%NFC%%</div>
</div>
<div id="right" class="panel"><h2 style="margin-top:0">%%L_CHECKS%%</h2><div id="checks">%%CHECKS%%</div></div>
<div id="props" class="panel"><h2 style="margin-top:0">%%L_PROPS%%</h2><div id="props-body"></div></div>
<div id="phase"></div>
<div id="stamp">%%STAMP%%</div>
<div id="offline"><b>3D view could not load.</b><br>This page loads three.js %%THREEV%% from cdn.jsdelivr.net.
You appear to be offline (or the CDN is blocked). Connect to the internet and reload; the panels still show the
systems, element counts and code check.</div>
<script type="application/json" id="model-data">%%DATA%%</script>
<script>setTimeout(function(){if(!window.__viewerReady)document.getElementById('offline').style.display='block'},8000)</script>
<script type="module">
const D = JSON.parse(document.getElementById('model-data').textContent);
let THREE, OrbitControls;
try {
  THREE = await import('three');
  ({OrbitControls} = await import('three/addons/controls/OrbitControls.js'));
} catch (err) {
  document.getElementById('offline').style.display = 'block';
  throw err;
}
window.__viewerReady = true;
const host = document.getElementById('c');
const renderer = new THREE.WebGLRenderer({antialias: true});
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
renderer.setSize(innerWidth, innerHeight);
renderer.localClippingEnabled = true;
host.appendChild(renderer.domElement);
const scene = new THREE.Scene();
scene.background = new THREE.Color('#EDE8DF');
const camera = new THREE.PerspectiveCamera(40, innerWidth / innerHeight, 0.05, 5000);
camera.up.set(0, 0, 1);
scene.add(new THREE.HemisphereLight(0xfffaf0, 0xb9ad9a, 1.1));
const sun = new THREE.DirectionalLight(0xffffff, 1.6); sun.position.set(40, -60, 90); scene.add(sun);
const [x0, y0, z0, x1, y1, z1] = D.bbox;
const ctr = new THREE.Vector3((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2);
const R = Math.max(new THREE.Vector3(x1 - x0, y1 - y0, z1 - z0).length() / 2, 2);
const grid = new THREE.GridHelper(Math.ceil(R * 6), Math.ceil(R * 3), 0xb8ad9c, 0xd6cdbf);
grid.rotation.x = Math.PI / 2; grid.position.set(ctr.x, ctr.y, z0 - 0.21); scene.add(grid);
const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true;
function resetView() {
  controls.target.copy(ctr);
  camera.position.set(ctr.x + R * 2.0, ctr.y - R * 2.6, ctr.z + R * 1.8);
  controls.update();
}
resetView();

const clip = new THREE.Plane(new THREE.Vector3(0, 0, -1), 1e6);
const XRAY = {structure: 0.55, architecture: 0.3};
const matCache = {};
function material(col, cat) {
  const key = col + '|' + cat;
  if (!matCache[key]) {
    const m = new THREE.MeshStandardMaterial({color: col, roughness: 0.65, metalness: 0.05, clippingPlanes: [clip],
                                              clipShadows: true});
    m.userData.xray = XRAY[cat] ?? (col === '#9DB8B0' ? 0.35 : null);
    matCache[key] = m;
  }
  return matCache[key];
}
function applyXray(on) {
  for (const m of Object.values(matCache)) {
    const a = m.userData.xray;
    const t = a != null && on;
    m.transparent = t || m.color.getHexString() === '9db8b0';
    m.opacity = t ? a : (m.color.getHexString() === '9db8b0' ? 0.35 : 1);
    m.depthWrite = !m.transparent;
    m.needsUpdate = true;
  }
}
const geoBox = new THREE.BoxGeometry(1, 1, 1);
const geoCyl = new THREE.CylinderGeometry(0.5, 0.5, 1, 12); geoCyl.rotateZ(-Math.PI / 2);
const catInfo = Object.fromEntries(D.cats.map(c => [c.key, c]));
const meshes = [];
const up = new THREE.Vector3(0, 0, 1), east = new THREE.Vector3(1, 0, 0);
for (const e of D.elements) {
  const a = new THREE.Vector3(...e.a), b = new THREE.Vector3(...e.b);
  const d = b.clone().sub(a); const L = Math.max(d.length(), 0.01);
  const x = d.length() > 1e-9 ? d.normalize() : east.clone();
  const ref = Math.abs(x.z) < 0.99 ? up : east;
  const z = ref.clone().sub(x.clone().multiplyScalar(ref.dot(x))).normalize();
  const y = z.clone().cross(x);
  const m = new THREE.Mesh(e.s === 'cyl' ? geoCyl : geoBox, material(e.col || catInfo[e.c].colour, e.c));
  m.quaternion.setFromRotationMatrix(new THREE.Matrix4().makeBasis(x, y, z));
  m.scale.set(L, e.w, e.s === 'cyl' ? e.w : e.h);
  m.position.copy(a.add(b).multiplyScalar(0.5));
  m.userData = {e, base: m.position.clone(), prog: 1, start: 0};
  scene.add(m); meshes.push(m);
}
applyXray(true);

const state = {cat: Object.fromEntries(D.cats.map(c => [c.key, true])), lv: D.levels.map(() => true), explode: 0,
               assembling: false, t0: 0};
const FLY = 0.9, TOTAL = Math.min(22, 6 + D.elements.length * 0.004);
const flyH = (z1 - z0) * 0.8 + 8;
function schedule() {
  const ng = D.groups.length, slot = (TOTAL - FLY) / Math.max(ng, 1);
  const byG = {};
  meshes.forEach(m => (byG[m.userData.e.g] ||= []).push(m));
  for (const [g, list] of Object.entries(byG))
    list.forEach((m, i) => { m.userData.start = g * slot + (i / list.length) * slot * 0.85; });
}
schedule();
const placedEls = document.querySelectorAll('.placed');
const totalEl = document.getElementById('placed-total');
const phaseEl = document.getElementById('phase');
function updateCounters() {
  const per = {}; let tot = 0;
  for (const m of meshes) if (m.userData.prog >= 1) { per[m.userData.e.c] = (per[m.userData.e.c] || 0) + 1; tot++; }
  placedEls.forEach(el => { el.textContent = per[el.dataset.cat] || 0; });
  totalEl.textContent = tot;
}
function layout() {
  for (const m of meshes) {
    const u = m.userData, e = u.e;
    const p = u.prog, ease = 1 - Math.pow(1 - Math.min(Math.max(p, 0), 1), 3);
    m.position.set(u.base.x, u.base.y, u.base.z + e.lv * state.explode + (1 - ease) * flyH);
    m.visible = state.cat[e.c] && state.lv[e.lv] && p > 0;
  }
}
function startAssemble() {
  state.assembling = true; state.t0 = performance.now();
  meshes.forEach(m => { m.userData.prog = 0; });
  phaseEl.style.display = 'block';
}
function finishAssemble() {
  state.assembling = false;
  meshes.forEach(m => { m.userData.prog = 1; });
  phaseEl.style.display = 'none';
  layout(); updateCounters();
}
document.getElementById('assemble').onclick = startAssemble;
document.getElementById('skip').onclick = finishAssemble;
document.getElementById('reset').onclick = resetView;
document.querySelectorAll('.sys-toggle').forEach(cb => cb.onchange = () => { state.cat[cb.dataset.cat] = cb.checked; layout(); });
document.querySelectorAll('.lv-toggle').forEach(cb => cb.onchange = () => { state.lv[+cb.dataset.lv] = cb.checked; layout(); });
const exp = document.getElementById('explode');
exp.oninput = () => { state.explode = exp.value / 10; document.getElementById('explode-v').textContent = state.explode.toFixed(1) + ' m'; layout(); updateSection(); };
document.getElementById('xray').onchange = ev => applyXray(ev.target.checked);
const sec = document.getElementById('section'), axis = document.getElementById('sec-axis');
function updateSection() {
  const f = sec.value / 1000, ax = axis.value;
  const zmax = z1 + (D.levels.length - 1) * state.explode;
  const [lo, hi] = ax === 'x' ? [x0, x1] : ax === 'y' ? [y0, y1] : [z0, zmax];
  const v = f >= 1 ? hi + 1e5 : lo + (hi - lo) * f;
  clip.normal.set(ax === 'x' ? -1 : 0, ax === 'y' ? -1 : 0, ax === 'z' ? -1 : 0);
  clip.constant = v;
}
sec.oninput = updateSection; axis.onchange = updateSection; updateSection();

// selection
const hl = new THREE.MeshStandardMaterial({color: '#C0562F', emissive: '#7a2a10', clippingPlanes: [clip]});
let selected = [];
function select(list) {
  selected.forEach(m => { m.material = m.userData.mat; });
  selected = list;
  selected.forEach(m => { m.userData.mat = m.material; m.material = hl; });
}
const props = document.getElementById('props'), propsBody = document.getElementById('props-body');
const esc = s => String(s).replace(/[&<>"]/g, ch => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[ch]));
function showProps(e) {
  const rows = [['ID', e.id], ['System', catInfo[e.c].label], ['Level', D.levels[e.lv].name], ...Object.entries(e.p)];
  const seen = new Set();
  propsBody.innerHTML = '<table>' + rows.filter(([k]) => !seen.has(k) && seen.add(k))
    .map(([k, v]) => `<tr><td>${esc(k)}</td><td>${esc(v)}</td></tr>`).join('') + '</table>';
  props.style.display = 'block';
}
const ray = new THREE.Raycaster(), ptr = new THREE.Vector2();
let down = null;
renderer.domElement.addEventListener('pointerdown', ev => { down = [ev.clientX, ev.clientY]; });
renderer.domElement.addEventListener('pointerup', ev => {
  if (!down || Math.hypot(ev.clientX - down[0], ev.clientY - down[1]) > 5) return;
  ptr.set(ev.clientX / innerWidth * 2 - 1, -ev.clientY / innerHeight * 2 + 1);
  ray.setFromCamera(ptr, camera);
  const hits = ray.intersectObjects(meshes.filter(m => m.visible), false)
    .filter(h => clip.distanceToPoint(h.point) >= -1e-4);
  const xr = document.getElementById('xray').checked;  // x-ray: see-through architecture does not block MEP picks
  const hit = (xr && hits.find(h => !(h.object.userData.e.c in XRAY))) || hits[0];
  if (hit) { select([hit.object]); showProps(hit.object.userData.e); }
  else { select([]); props.style.display = 'none'; }
});
document.querySelectorAll('.ck.bad').forEach(li => li.onclick = () => {
  const ids = new Set((li.dataset.elements || '').split(',').filter(Boolean));
  select(meshes.filter(m => ids.has(m.userData.e.id) || ids.has(m.userData.e.id.split('@')[0])));
});

addEventListener('resize', () => {
  camera.aspect = innerWidth / innerHeight; camera.updateProjectionMatrix(); renderer.setSize(innerWidth, innerHeight);
});
let lastCount = 0;
function tick(now) {
  if (state.assembling) {
    const t = (now - state.t0) / 1000;
    let cur = null;
    for (const m of meshes) {
      m.userData.prog = (t - m.userData.start) / FLY;
      if (m.userData.prog > 0 && m.userData.prog < 1) cur = m.userData.e.g;
    }
    if (cur != null) phaseEl.textContent = D.groups[cur].label;
    layout();
    if (now - lastCount > 60) { updateCounters(); lastCount = now; }
    if (t > TOTAL + FLY) finishAssemble();
  }
  controls.update();
  renderer.render(scene, camera);
  requestAnimationFrame(tick);
}
layout();
startAssemble();
requestAnimationFrame(tick);
</script>
</body>
</html>
"""

if __name__ == "__main__":
    raise SystemExit(main())
