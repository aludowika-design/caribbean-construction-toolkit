"""cad_standards.py - Toolkit CAD drawing standards (layers, text styles, dim styles, title block).

DRAFT - must be reviewed and sealed by a licensed professional engineer before construction.

Reads data/cad_standards.csv (editable in Excel) and builds ezdxf documents that follow it.
Values flagged "typical value - confirm" in the CSV are office conventions, not code requirements.

  ca run .../engine/cad_standards.py check            validate the CSV (prefixes, colours, linetypes)
  ca run .../engine/cad_standards.py audit file.dxf   audit a DXF against the CSV

Seal box rule: the title block holds an EMPTY rectangle labelled SEAL_LABEL. This module never draws a
stamp, signature or licence number; the licensed professional applies those.
"""
from __future__ import annotations

import csv
import sys
from dataclasses import dataclass, field
from pathlib import Path

import ezdxf
from ezdxf.enums import TextEntityAlignment

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.common import DATA, DRAFT_STAMP  # noqa: E402

CSV_PATH = DATA / "cad_standards.csv"
VALID_PREFIXES = {"A", "S", "M", "E", "P", "FP", "C", "G", "X"}
SEAL_LABEL = "SEAL — to be applied by the licensed professional"
SEAL_LAYER = "X-SEAL"
DRAFT_LAYER = "X-DRAFT"
TITLE_ATTRIBS = ("PROJECT", "DWG_NO", "TITLE", "SCALE", "DATE", "REV", "DRAWN_BY", "DRAFT")
# title block size in paper mm (typical value - confirm)
TB_W, TB_H = 185.0, 110.0
SKIP_LAYERS = {"0", "Defpoints"}


@dataclass
class Standards:
    layers: dict = field(default_factory=dict)
    text_styles: dict = field(default_factory=dict)
    dim_styles: dict = field(default_factory=dict)
    sheets: dict = field(default_factory=dict)

    def layer_names(self) -> set:
        return set(self.layers)

    def flagged(self) -> list:
        """Rows whose basis says 'typical value - confirm'."""
        out = []
        for grp in (self.layers, self.text_styles, self.dim_styles, self.sheets):
            out += [r["name"] for r in grp.values() if "confirm" in r["basis"]]
        return out


def _f(v, default=0.0):
    v = (v or "").strip()
    return float(v) if v else default


def load(path=None) -> Standards:
    std = Standards()
    with open(path or CSV_PATH, newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            kind, name = r["kind"].strip(), r["name"].strip()
            r = {k: (v or "").strip() for k, v in r.items()}
            if kind == "layer":
                std.layers[name] = {**r, "aci": int(r["aci"]), "lw": _f(r["lineweight_mm"], 0.25)}
            elif kind == "textstyle":
                std.text_styles[name] = {**r, "h100": _f(r["height_1_100_mm"])}
            elif kind == "dimstyle":
                std.dim_styles[name] = {**r, "dim_scale": _f(r["dim_scale"], 100), "dim_text": _f(r["dim_text_mm"], 2.5),
                                        "arrow_mm": _f(r["arrow_mm"], 2.5), "decimals": int(_f(r["decimals"]))}
            elif kind == "sheet":
                std.sheets[name] = {**r, "w": _f(r["sheet_w_mm"]), "h": _f(r["sheet_h_mm"]),
                                    "ml": _f(r["margin_left_mm"], 20), "mo": _f(r["margin_other_mm"], 10)}
            else:
                raise ValueError(f"unknown kind {kind!r} in cad_standards.csv")
    return std


def layer_prefix(name: str) -> str:
    return name.split("-")[0]


def validate(std: Standards) -> list:
    """Return a list of problems (empty = OK)."""
    probs = []
    for n, r in std.layers.items():
        if layer_prefix(n) not in VALID_PREFIXES:
            probs.append(f"layer {n}: prefix not in {sorted(VALID_PREFIXES)}")
        if layer_prefix(n) != r["discipline"]:
            probs.append(f"layer {n}: discipline column {r['discipline']!r} does not match prefix")
        if not 1 <= r["aci"] <= 255:
            probs.append(f"layer {n}: ACI colour {r['aci']} out of range")
    lts = {"CONTINUOUS", "CENTER", "DASHED", "DASHDOT", "PHANTOM", "DOT", "DIVIDE", "HIDDEN"}
    for n, r in std.layers.items():
        if r["linetype"].upper() not in lts:
            probs.append(f"layer {n}: linetype {r['linetype']} unsupported")
    for n, r in std.dim_styles.items():
        if r["text_style"] not in std.text_styles:
            probs.append(f"dimstyle {n}: text style {r['text_style']} missing")
        if r["units"] not in ("mm", "m"):
            probs.append(f"dimstyle {n}: units must be mm or m")
    for need in (SEAL_LAYER, DRAFT_LAYER, "X-TITLE", "X-TITLE-TEXT"):
        if need not in std.layers:
            probs.append(f"required layer {need} missing")
    return probs


def text_height(std: Standards, style: str, scale: float = 100) -> float:
    """Model-unit (mm) text height for a style at drawing scale 1:scale."""
    return std.text_styles[style]["h100"] * scale / 100.0


# ----------------------------------------------------------------------------- document
def new_document(std: Standards | None = None, scale: float = 100, version: str = "R2010"):
    """DXF document with all CSV layers, text styles and dim styles. Units mm (model drawn 1:1)."""
    std = std or load()
    probs = validate(std)
    if probs:
        raise ValueError("cad_standards.csv invalid: " + "; ".join(probs))
    doc = ezdxf.new(version, setup=["linetypes"])
    doc.units = ezdxf.units.MM
    doc.header["$LTSCALE"] = scale
    for n, r in std.layers.items():
        lt = r["linetype"].upper()
        layer = doc.layers.add(n, color=r["aci"], linetype=lt)
        layer.dxf.lineweight = int(round(r["lw"] * 100))
    for n, r in std.text_styles.items():
        doc.styles.add(n, font=r["font"])
    for n, r in std.dim_styles.items():
        _add_dimstyle(doc, n, r)
    add_titleblock_blocks(doc, std)
    return doc


def _add_dimstyle(doc, name: str, r: dict) -> None:
    ds = doc.dimstyles.new(name)
    ds.dxf.dimscale = r["dim_scale"]
    ds.dxf.dimtxt = r["dim_text"]
    ds.dxf.dimtxsty = r["text_style"]
    ds.dxf.dimexe = 1.25
    ds.dxf.dimexo = 0.625
    ds.dxf.dimgap = 0.8
    ds.dxf.dimtad = 1
    ds.dxf.dimdec = r["decimals"]
    ds.dxf.dimlfac = 0.001 if r["units"] == "m" else 1.0
    ds.dxf.dimzin = 0
    blk = ezdxf.ARROWS.architectural_tick if r["arrow"].upper() == "ARCHTICK" else ""
    ds.set_arrows(blk=blk)
    ds.dxf.dimasz = r["arrow_mm"]


# ----------------------------------------------------------------------------- title block
def _rect(block, x, y, w, h, layer):
    block.add_lwpolyline([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], close=True,
                         dxfattribs={"layer": layer})


def add_titleblock_blocks(doc, std: Standards) -> None:
    """TITLEBLOCK_<sheet> blocks in PAPER mm, origin at the sheet lower-left corner (insert scaled by 1:scale)."""
    for sname, s in std.sheets.items():
        name = f"TITLEBLOCK_{sname}"
        if name in doc.blocks:
            continue
        b = doc.blocks.new(name)
        W, H, ml, mo = s["w"], s["h"], s["ml"], s["mo"]
        _rect(b, 0, 0, W, H, "X-TITLE")                          # trimmed sheet edge
        _rect(b, ml, mo, W - ml - mo, H - 2 * mo, "X-TITLE")     # drawing frame
        x0, y0 = W - mo - TB_W, mo                                # title panel, lower-right of the frame
        _rect(b, x0, y0, TB_W, TB_H, "X-TITLE")
        for y in (10, 22, 34, 56, 68):
            b.add_line((x0, y0 + y), (x0 + TB_W, y0 + y), dxfattribs={"layer": "X-TITLE"})
        for x in (70, 125):
            b.add_line((x0 + x, y0 + 10), (x0 + x, y0 + 22), dxfattribs={"layer": "X-TITLE"})
        b.add_line((x0 + 70, y0 + 22), (x0 + 70, y0 + 34), dxfattribs={"layer": "X-TITLE"})

        def cap(txt, x, y):
            b.add_text(txt, height=1.8, dxfattribs={"layer": "X-TITLE-TEXT", "style": "TXT_25"}).set_placement(
                (x0 + x + 1.5, y0 + y - 3.2), align=TextEntityAlignment.LEFT)

        def attdef(tag, x, y, h, default):
            b.add_attdef(tag, (x0 + x + 1.5, y0 + y + 2.2), default,
                         dxfattribs={"height": h, "layer": "X-TITLE-TEXT", "style": "TXT_35", "prompt": tag})

        # (caption, tag, x, row_top, row_h_for_text, height, default)
        cells = [("DRAFT STATUS", "DRAFT", 0, 10, 2.2, DRAFT_STAMP),
                 ("DRAWN BY", "DRAWN_BY", 0, 22, 3.5, "Toolkit"),
                 ("DATE", "DATE", 70, 22, 3.5, ""),
                 ("REVISION", "REV", 125, 22, 3.5, "P0"),
                 ("SCALE", "SCALE", 0, 34, 3.5, ""),
                 ("DRAWING NO.", "DWG_NO", 70, 34, 3.5, ""),
                 ("DRAWING TITLE", "TITLE", 0, 56, 5.0, ""),
                 ("PROJECT", "PROJECT", 0, 68, 3.5, "")]
        for capt, tag, x, top, h, default in cells:
            cap(capt, x, top)
            attdef(tag, x, top - (10 if tag == "DRAFT" else 12 if top != 56 else 22), h, default)
        # EMPTY seal box + label only. No stamp, signature or licence number is ever drawn here.
        sx, sy, sw, sh = x0 + 5, y0 + 72, 90, 34
        _rect(b, sx, sy, sw, sh, SEAL_LAYER)
        b.add_text(SEAL_LABEL, height=1.8, dxfattribs={"layer": SEAL_LAYER, "style": "TXT_25"}).set_placement(
            (sx + 2, sy + 2), align=TextEntityAlignment.LEFT)


def insert_titleblock(msp, sheet: str, origin, scale: float, values: dict):
    """Insert TITLEBLOCK_<sheet> at the sheet origin (model mm) with attribute values."""
    vals = {"DRAFT": DRAFT_STAMP, **values, "SCALE": values.get("SCALE", f"1:{scale:g}")}
    ref = msp.add_blockref(f"TITLEBLOCK_{sheet}", origin,
                           dxfattribs={"xscale": scale, "yscale": scale, "zscale": scale, "layer": "X-TITLE"})
    ref.add_auto_attribs({k: str(v) for k, v in vals.items() if k in TITLE_ATTRIBS})
    return ref


def add_draft_stamp(msp, insert, height: float):
    """DRAFT sentence on layer X-DRAFT (insert in model mm; height in model mm)."""
    t = msp.add_text(DRAFT_STAMP, height=height, dxfattribs={"layer": DRAFT_LAYER, "style": "TXT_25"})
    t.set_placement(insert, align=TextEntityAlignment.LEFT)
    return t


# ----------------------------------------------------------------------------- audit
def audit_dxf(path, std: Standards | None = None) -> dict:
    """Open a DXF and check it against the standards. Returns dict of results (True = OK)."""
    std = std or load()
    doc = ezdxf.readfile(path)
    layers = {l.dxf.name for l in doc.layers} - SKIP_LAYERS
    used = {e.dxf.layer for e in doc.modelspace()} - SKIP_LAYERS
    tb = [b.name for b in doc.blocks if b.name.startswith("TITLEBLOCK_")]
    seal_ents, seal_ok, seal_empty = [], False, False
    for name in tb:
        blk = doc.blocks.get(name)
        seal_ents = [e for e in blk if e.dxf.layer == SEAL_LAYER]
        texts = [e for e in seal_ents if e.dxftype() in ("TEXT", "MTEXT")]
        seal_ok = any(e.dxftype() == "LWPOLYLINE" for e in seal_ents)
        seal_empty = (len(texts) == 1 and texts[0].dxf.text == SEAL_LABEL
                      and len(seal_ents) == 2 and not any(e.dxftype() == "ATTDEF" for e in blk if e.dxf.layer == SEAL_LAYER))
    draft = [e for e in doc.modelspace() if e.dxf.layer == DRAFT_LAYER and e.dxftype() == "TEXT"
             and DRAFT_STAMP in e.dxf.text]
    return {
        "layers_in_csv": layers <= std.layer_names(),
        "layers_not_in_csv": sorted(layers - std.layer_names()),
        "used_layers_in_csv": used <= std.layer_names(),
        "title_block_present": bool(tb) and any(
            e.dxftype() == "INSERT" and e.dxf.name.startswith("TITLEBLOCK_") for e in doc.modelspace()),
        "seal_box_present": seal_ok,
        "seal_box_empty": seal_empty,
        "draft_stamp_present": bool(draft),
    }


def main(argv=None) -> int:
    import argparse
    p = argparse.ArgumentParser(description="Toolkit CAD standards (DRAFT)")
    p.add_argument("command", choices=["check", "audit"])
    p.add_argument("file", nargs="?")
    a = p.parse_args(argv)
    std = load()
    if a.command == "check":
        probs = validate(std)
        print(f"{len(std.layers)} layers, {len(std.text_styles)} text styles, {len(std.dim_styles)} dim styles, "
              f"{len(std.sheets)} sheets; problems: {probs or 'none'}; typical-value rows: {len(std.flagged())}")
        return 1 if probs else 0
    res = audit_dxf(a.file, std)
    print(res)
    return 0 if all(v for k, v in res.items() if k != "layers_not_in_csv") else 1


if __name__ == "__main__":
    raise SystemExit(main())
