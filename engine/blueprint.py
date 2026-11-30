"""Toolkit engine: blueprint.

JSON schema + validator for data extracted from drawings (grids, levels, rooms,
walls, openings, dimensions, notes, plus optional columns/beams/slabs for BIM),
a PDF rasteriser (pymupdf) and a sample hotel-floor plan PNG generator.

Coordinates are in metres (x_m, y_m) in plan; elevations in metres.
DRAFT — must be reviewed and sealed by a licensed professional engineer before construction.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.common import DRAFT_STAMP  # noqa: E402

CONFIDENCE_LEVELS = ("high", "medium", "low")

# Required keys per item category (beyond id, source_sheet, confidence).
ITEM_FIELDS = {
    "grids": ["label", "start_m", "end_m"],
    "levels": ["name", "elevation_m"],
    "rooms": ["name", "polygon_m"],
    "walls": ["start_m", "end_m", "thickness_mm", "height_m", "level"],
    "openings": ["type", "wall_id", "offset_m", "width_m", "height_m"],
    "dimensions": ["value_m", "start_m", "end_m"],
    "notes": ["text"],
    "columns": ["at_m", "size_mm", "level", "height_m"],
    "beams": ["start_m", "end_m", "size_mm", "level"],
    "slabs": ["polygon_m", "thickness_mm", "level"],
}

SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "Toolkit blueprint extraction",
    "type": "object",
    "required": ["project", "sheets", "assumptions"],
    "properties": {
        "project": {"type": "string"},
        "stamp": {"type": "string"},
        "assumptions": {"type": "array", "items": {"type": "string"}},
        "sheets": {"type": "array", "items": {"type": "string"}},
        "uncertain": {"type": "array", "items": {"type": "string"},
                      "description": "free-text list of items the extractor is unsure about"},
        **{cat: {"type": "array", "items": {
            "type": "object",
            "required": ["id", "source_sheet", "confidence"] + fields,
            "properties": {"confidence": {"enum": list(CONFIDENCE_LEVELS)}}}}
           for cat, fields in ITEM_FIELDS.items()},
    },
}


def validate_blueprint(bp: dict) -> dict:
    """Validate a blueprint dict. Returns {valid, errors, uncertain_items}.

    uncertain_items lists every item with confidence medium/low plus the
    free-text 'uncertain' entries, so a human can confirm them.
    """
    errors: list[str] = []
    uncertain: list[str] = list(bp.get("uncertain", []))
    for key in SCHEMA["required"]:
        if key not in bp:
            errors.append(f"missing top-level key '{key}'")
    sheets = set(bp.get("sheets", []))
    level_names = {lv.get("name") for lv in bp.get("levels", [])}
    wall_ids = {w.get("id") for w in bp.get("walls", [])}
    seen_ids: set = set()
    for cat, fields in ITEM_FIELDS.items():
        for i, item in enumerate(bp.get(cat, [])):
            ref = f"{cat}[{i}] ({item.get('id', '?')})"
            for f in ["id", "source_sheet", "confidence"] + fields:
                if f not in item:
                    errors.append(f"{ref}: missing '{f}'")
            if item.get("id") in seen_ids:
                errors.append(f"{ref}: duplicate id")
            seen_ids.add(item.get("id"))
            conf = item.get("confidence")
            if conf is not None and conf not in CONFIDENCE_LEVELS:
                errors.append(f"{ref}: confidence must be one of {CONFIDENCE_LEVELS}")
            if conf in ("medium", "low"):
                uncertain.append(f"{ref}: confidence {conf}")
            if sheets and item.get("source_sheet") not in sheets and "source_sheet" in item:
                errors.append(f"{ref}: source_sheet '{item['source_sheet']}' not in sheets")
            if "level" in fields and "level" in item and item["level"] not in level_names:
                errors.append(f"{ref}: level '{item['level']}' not defined in levels")
            if cat == "openings" and item.get("wall_id") not in wall_ids:
                errors.append(f"{ref}: wall_id '{item.get('wall_id')}' not found")
    return {"valid": not errors, "errors": errors, "uncertain_items": uncertain,
            "stamp": DRAFT_STAMP}


def rasterise_pdf(pdf_path: Path, out_dir: Path, dpi: int = 150,
                  pages: list[int] | None = None) -> list[Path]:
    """Render PDF pages (0-based indices; all if None) to PNG with pymupdf."""
    import fitz
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    with fitz.open(str(pdf_path)) as doc:
        for i in pages if pages is not None else range(doc.page_count):
            pix = doc[i].get_pixmap(dpi=dpi)
            p = out_dir / f"{Path(pdf_path).stem}_p{i + 1}.png"
            pix.save(str(p))
            paths.append(p)
    return paths


def sample_hotel_floor(n_rooms_per_side: int = 6, room_w_m: float = 4.0,
                       room_d_m: float = 7.5, corridor_m: float = 1.8) -> dict:
    """Return a simple double-loaded hotel floor blueprint (demo data)."""
    L_m = n_rooms_per_side * room_w_m
    D_m = 2 * room_d_m + corridor_m
    sheet = "A-101"
    bp = {"project": "Sample hotel floor (demo)", "stamp": DRAFT_STAMP,
          "sheets": [sheet], "uncertain": [],
          "assumptions": ["Demo geometry, not from a real drawing",
                          "Wall thickness 200 mm external / 100 mm partitions"],
          "levels": [{"id": "L1", "name": "Level 1", "elevation_m": 0.0, "height_m": 3.2,
                      "source_sheet": sheet, "confidence": "high"}],
          "grids": [], "rooms": [], "walls": [], "openings": [], "dimensions": [],
          "notes": [{"id": "N1", "text": "Typical guest room floor", "source_sheet": sheet,
                     "confidence": "high"}],
          "columns": [], "beams": [], "slabs": []}
    def wall(wid, a, b, t):
        bp["walls"].append({"id": wid, "start_m": a, "end_m": b, "thickness_mm": t,
                            "height_m": 3.2, "level": "Level 1",
                            "source_sheet": sheet, "confidence": "high"})
    corners = [[0, 0], [L_m, 0], [L_m, D_m], [0, D_m]]
    for k in range(4):
        wall(f"WX{k}", corners[k], corners[(k + 1) % 4], 200)
    wall("WC1", [0, room_d_m], [L_m, room_d_m], 100)
    wall("WC2", [0, room_d_m + corridor_m], [L_m, room_d_m + corridor_m], 100)
    for i in range(n_rooms_per_side + 1):
        x = i * room_w_m
        bp["grids"].append({"id": f"G{i + 1}", "label": str(i + 1), "start_m": [x, -1.0],
                            "end_m": [x, D_m + 1.0], "source_sheet": sheet, "confidence": "high"})
        if 0 < i < n_rooms_per_side:
            wall(f"WP{i}S", [x, 0], [x, room_d_m], 100)
            wall(f"WP{i}N", [x, room_d_m + corridor_m], [x, D_m], 100)
    for i in range(n_rooms_per_side):
        x0, x1 = i * room_w_m, (i + 1) * room_w_m
        for side, y0, y1, wid in (("S", 0, room_d_m, "WC1"),
                                  ("N", room_d_m + corridor_m, D_m, "WC2")):
            rid = f"{101 + i if side == 'S' else 151 + i}"
            bp["rooms"].append({"id": f"R{rid}", "name": f"Room {rid}",
                                "polygon_m": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]],
                                "source_sheet": sheet, "confidence": "high"})
            bp["openings"].append({"id": f"D{rid}", "type": "door", "wall_id": wid,
                                   "offset_m": x0 + 0.5, "width_m": 0.9, "height_m": 2.1,
                                   "source_sheet": sheet, "confidence": "medium"})
    bp["dimensions"].append({"id": "DIM1", "value_m": L_m, "start_m": [0, -0.5],
                             "end_m": [L_m, -0.5], "source_sheet": sheet, "confidence": "high"})
    bp["slabs"].append({"id": "S1", "polygon_m": corners, "thickness_mm": 200,
                        "level": "Level 1", "source_sheet": sheet, "confidence": "high"})
    return bp


def plan_png(bp: dict, out_png: Path, level: str | None = None) -> Path:
    """Draw a simple plan (grids, walls, openings, room labels) to PNG."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(12, 8))
    for g in bp.get("grids", []):
        (x0, y0), (x1, y1) = g["start_m"], g["end_m"]
        ax.plot([x0, x1], [y0, y1], ls="-.", lw=0.6, color="0.6")
        ax.text(x0, y0 - 0.3, g["label"], ha="center", va="top", fontsize=8)
    for w in bp.get("walls", []):
        if level and w["level"] != level:
            continue
        (x0, y0), (x1, y1) = w["start_m"], w["end_m"]
        ax.plot([x0, x1], [y0, y1], color="k", lw=max(w["thickness_mm"] / 40.0, 1.0))
    for r in bp.get("rooms", []):
        xs = [p[0] for p in r["polygon_m"]]
        ys = [p[1] for p in r["polygon_m"]]
        ax.text(sum(xs) / len(xs), sum(ys) / len(ys), r["name"], ha="center", fontsize=7)
    ax.set_aspect("equal")
    ax.set_xlabel("x [m]")
    ax.set_ylabel("y [m]")
    ax.set_title(f"{bp.get('project', '')}\n{DRAFT_STAMP}", fontsize=8)
    out_png = Path(out_png)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_png, dpi=120, bbox_inches="tight")
    plt.close(fig)
    return out_png


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Blueprint extraction schema tools")
    ap.add_argument("command", choices=["schema", "validate", "rasterise", "sample", "plan"])
    ap.add_argument("--input", help="JSON input (blueprint, or {'pdf':..., 'dpi':...} for rasterise)")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    out = Path(a.out)
    data = json.loads(Path(a.input).read_text()) if a.input else {}
    if a.command == "schema":
        _write_json(out / "blueprint_schema.json", SCHEMA)
    elif a.command == "validate":
        rep = validate_blueprint(data)
        rep["assumptions"] = data.get("assumptions", [])
        _write_json(out / "blueprint_validation.json", rep)
        print(json.dumps({"valid": rep["valid"], "errors": len(rep["errors"]),
                          "uncertain": len(rep["uncertain_items"])}))
        return 0 if rep["valid"] else 1
    elif a.command == "rasterise":
        for p in rasterise_pdf(Path(data["pdf"]), out, int(data.get("dpi", 150)), data.get("pages")):
            print(p)
    elif a.command == "sample":
        bp = sample_hotel_floor(**data)
        _write_json(out / "sample_blueprint.json", bp)
        plan_png(bp, out / "sample_plan.png")
    elif a.command == "plan":
        plan_png(data, out / "plan.png")
    return 0


if __name__ == "__main__":
    sys.exit(main())
