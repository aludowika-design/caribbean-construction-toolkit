"""peek.py — look at a big file WITHOUT loading it into the conversation.

Returns a short summary (≤ ~40 lines) and, optionally, a filtered/aggregated slice (≤ 20 rows).
Full results of filters go to a file whose path is printed.

Usage:
  ca peek <file>                                  summary
  ca peek <file> --sheet Raming --rows 20         first rows of a sheet
  ca peek <file> --where "Eenheid == 'm3'"        pandas query filter (tables)
  ca peek <file> --sum "Totaal basis" --by "STABU-groep"   aggregate
  ca peek <file> --grep pump                      matching lines/rows only
  ca peek <file> --out result.csv                 write the full filtered result to a file

Supports: xlsx/xlsm/csv/tsv, pdf, docx, json, ifc, dxf, glb/gltf/obj, log/txt/md, png/jpg (size only).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

MAX_ROWS = 20


def _fmt_df(df, n=5) -> str:
    import pandas as pd
    with pd.option_context("display.max_columns", 12, "display.width", 160, "display.max_colwidth", 30):
        return df.head(n).to_string()


def _find_header(raw) -> int:
    """Index of the first row with ≥ 3 text cells (skips title rows of Dutch cost plans)."""
    for i in range(min(len(raw), 30)):
        row = raw.iloc[i]
        if sum(isinstance(v, str) and v.strip() != "" for v in row) >= 3:
            return i
    return 0


def table(path: Path, a) -> str:
    import pandas as pd
    out = []
    if path.suffix.lower() in (".csv", ".tsv"):
        sheets = {"csv": pd.read_csv(path, sep="\t" if path.suffix.lower() == ".tsv" else ",", low_memory=False)}
    else:
        xl = pd.ExcelFile(path)
        names = [a.sheet] if a.sheet else xl.sheet_names
        out.append(f"sheets ({len(xl.sheet_names)}): {', '.join(xl.sheet_names)}")
        sheets = {}
        for n in names:
            raw = pd.read_excel(xl, sheet_name=n, header=None)
            h = _find_header(raw)
            df = raw.iloc[h + 1:].reset_index(drop=True)
            df.columns = [(str(c).strip()[:40] if str(c) != "nan" else f"col{j}") for j, c in enumerate(raw.iloc[h])]
            sheets[n] = df.dropna(how="all")
            if not a.sheet and len(names) > 3:
                out.append(f"- {n}: {len(sheets[n])} rows × {sheets[n].shape[1]} cols")
        if not a.sheet and len(names) > 3:
            out.append("(use --sheet NAME for detail)")
            return "\n".join(out)
    for n, df in sheets.items():
        if a.where:
            df = df.query(a.where, engine="python")
        if a.grep:
            mask = df.astype(str).apply(lambda c: c.str.contains(a.grep, case=False, na=False)).any(axis=1)
            df = df[mask]
        out.append(f"[{n}] {len(df)} rows × {df.shape[1]} cols; columns: {', '.join(map(str, df.columns[:25]))}")
        is_total = df.astype(str).apply(lambda c: c.str.match(r"^\s*(sub-?)?(total|totaal|grand total|eindtotaal)\b",
                                                              case=False, na=False)).any(axis=1)
        if is_total.any():
            out.append(f"({int(is_total.sum())} total/subtotal row(s) excluded from sums)")
            df = df[~is_total]
        num = df.apply(pd.to_numeric, errors="coerce")
        tot = num.sum(numeric_only=True)
        tot = tot[tot.abs() > 0].round(2)
        if len(tot):
            out.append("totals: " + ", ".join(f"{k}={v:,.2f}" for k, v in list(tot.items())[:8]))
        if a.sum:
            col = df[a.sum].apply(pd.to_numeric, errors="coerce")
            if a.by:
                agg = col.groupby(df[a.by]).sum().sort_values(ascending=False)
                out.append(f"sum of {a.sum} by {a.by} (top {MAX_ROWS} of {len(agg)}):\n" + agg.head(MAX_ROWS).round(2).to_string())
                df = agg.reset_index()
            else:
                out.append(f"sum of {a.sum} = {col.sum():,.2f}")
        else:
            out.append(_fmt_df(df, min(a.rows, MAX_ROWS)))
        if a.out:
            df.to_csv(a.out, index=False)
            out.append(f"full result → {a.out}")
    return "\n".join(out)


def pdf(path: Path, a) -> str:
    import pymupdf
    d = pymupdf.open(path)
    lines = [f"PDF: {d.page_count} pages; title: {d.metadata.get('title') or '-'}"]
    for i, p in enumerate(d):
        t = p.get_text()
        if a.grep:
            hits = [l for l in t.splitlines() if a.grep.lower() in l.lower()]
            if hits:
                lines.append(f"p{i + 1}: " + " | ".join(hits[:3]))
        elif i < 3:
            lines.append(f"p{i + 1}: " + " ".join(t.split())[:300])
    return "\n".join(lines[:MAX_ROWS + 5])


def docx(path: Path, a) -> str:
    import docx as _d
    doc = _d.Document(path)
    heads = [p.text for p in doc.paragraphs if p.style.name.lower().startswith("heading")]
    words = sum(len(p.text.split()) for p in doc.paragraphs)
    return f"DOCX: {len(doc.paragraphs)} paragraphs, {words} words, {len(doc.tables)} tables\nheadings: " + "; ".join(heads[:20])


def ifc(path: Path, a) -> str:
    import collections
    import ifcopenshell
    m = ifcopenshell.open(str(path))
    c = collections.Counter(e.is_a() for e in m.by_type("IfcProduct"))
    st = [f"{s.Name}@{getattr(s, 'Elevation', '')}" for s in m.by_type("IfcBuildingStorey")]
    return f"IFC {m.schema}: {sum(c.values())} products; storeys: {', '.join(st)}\n" + \
        "\n".join(f"  {k}: {v}" for k, v in c.most_common(MAX_ROWS))


def dxf(path: Path, a) -> str:
    import collections
    import ezdxf
    d = ezdxf.readfile(path)
    msp = d.modelspace()
    c = collections.Counter(e.dxftype() for e in msp)
    lay = collections.Counter(e.dxf.layer for e in msp)
    return (f"DXF {d.dxfversion}, $INSUNITS={d.header.get('$INSUNITS')}, {sum(c.values())} entities\n"
            f"types: {dict(c.most_common(8))}\nlayers (top {MAX_ROWS}): {dict(lay.most_common(MAX_ROWS))}")


def mesh(path: Path, a) -> str:
    import trimesh
    s = trimesh.load(path)
    geoms = getattr(s, "geometry", {"mesh": s})
    return (f"{path.suffix} scene: {len(geoms)} meshes, bounds {s.bounds.round(2).tolist()}\n"
            f"meshes: {', '.join(list(geoms)[:30])}")


def text(path: Path, a) -> str:
    lines = path.read_text(errors="ignore").splitlines()
    if path.suffix.lower() == ".json":
        try:
            d = json.loads("\n".join(lines))
            if isinstance(d, dict):
                return f"JSON object, keys: " + ", ".join(f"{k}({type(v).__name__}{'[' + str(len(v)) + ']' if isinstance(v, (list, dict)) else ''})" for k, v in list(d.items())[:30])
            return f"JSON list of {len(d)}; first: {json.dumps(d[0])[:300] if d else '-'}"
        except json.JSONDecodeError:
            pass
    if a.grep:
        hits = [f"{i + 1}: {l[:200]}" for i, l in enumerate(lines) if a.grep.lower() in l.lower()]
        return f"{len(hits)} matching lines of {len(lines)}:\n" + "\n".join(hits[:MAX_ROWS])
    head = "\n".join(l[:200] for l in lines[:10])
    tail = "\n".join(l[:200] for l in lines[-5:]) if len(lines) > 15 else ""
    return f"{len(lines)} lines\n--- first 10 ---\n{head}" + (f"\n--- last 5 ---\n{tail}" if tail else "")


def image(path: Path, a) -> str:
    from PIL import Image
    im = Image.open(path)
    return f"image {im.size[0]}x{im.size[1]} {im.mode}, {path.stat().st_size / 1e6:.1f} MB (view a preview with: ca peek {path} --thumb)"


def thumb(path: Path) -> str:
    from PIL import Image
    im = Image.open(path)
    im.thumbnail((960, 960))
    out = path.with_name(path.stem + "_preview.jpg")
    im.convert("RGB").save(out, quality=80)
    return f"preview (≤960 px) → {out}"


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file")
    p.add_argument("--sheet"); p.add_argument("--rows", type=int, default=5)
    p.add_argument("--where"); p.add_argument("--grep")
    p.add_argument("--sum"); p.add_argument("--by"); p.add_argument("--out")
    p.add_argument("--thumb", action="store_true")
    a = p.parse_args(argv)
    path = Path(a.file).expanduser()
    if not path.exists():
        print(f"not found: {path}"); return 1
    ext = path.suffix.lower()
    size = path.stat().st_size
    head = f"{path.name} — {size / 1024:.0f} KB"
    if a.thumb:
        print(thumb(path)); return 0
    handler = {".xlsx": table, ".xlsm": table, ".csv": table, ".tsv": table, ".pdf": pdf, ".docx": docx,
               ".ifc": ifc, ".dxf": dxf, ".glb": mesh, ".gltf": mesh, ".obj": mesh,
               ".png": image, ".jpg": image, ".jpeg": image}.get(ext, text)
    try:
        print(head + "\n" + handler(path, a))
    except Exception as exc:  # never dump the raw file on failure
        print(f"{head}\npeek could not parse {ext}: {exc}")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
