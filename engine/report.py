"""Toolkit engine: report (calc report PDF/DOCX; RFI, site report, method statement, ITP).

DRAFT — must be reviewed and sealed by a licensed professional engineer before construction.

CLI:
  python engine/report.py calc-report      --input {"project": "...", "results": ["a.json", ...],
                                                     "figures": [{"path": "frame.png", "caption": "..."}],
                                                     "auto_figures": true} --out <dir>
      Figures: listed ones (path or {path, caption}) plus, unless auto_figures is false, every PNG
      next to the calc JSONs (e.g. frame.png, gantt.png) with a default caption.
  python engine/report.py rfi              --input fields.json --out <dir>
  python engine/report.py site-report      --input fields.json --out <dir>
  python engine/report.py method-statement --input fields.json --out <dir>   (also writes ITP)
Templates: templates/*.md with {{placeholder}} fields; unfilled fields are reported as required.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.common import DRAFT_STAMP, ROOT  # noqa: E402

TEMPLATES = ROOT / "templates"
PLACEHOLDER_RE = re.compile(r"\{\{(\w+)\}\}")


# ---------------------------------------------------------------- templates
def _as_text(v) -> str:
    if isinstance(v, list):
        return "\n".join(f"- {x}" for x in v) if v else "- none stated"
    return str(v)


def fill_template(name: str, fields: dict) -> tuple[str, list[str]]:
    """Fill templates/<name>.md; returns (text, missing field names). Missing -> 'TBC'."""
    text = (TEMPLATES / f"{name}.md").read_text(encoding="utf-8")
    fields = {"stamp": DRAFT_STAMP, "date": dt.date.today().isoformat(),
              "assumptions": ["none stated"], **fields}
    missing = sorted({k for k in PLACEHOLDER_RE.findall(text) if fields.get(k) in (None, "")})
    text = PLACEHOLDER_RE.sub(lambda m: _as_text(fields.get(m.group(1))) if fields.get(m.group(1))
                              not in (None, "") else "TBC", text)
    if missing:
        text += "\n\n## Required inputs\n" + "\n".join(f"- {m}" for m in missing) + "\n"
    return text, missing


def itp_rows(items: list[dict]) -> str:
    """items: check, criteria, frequency, point (H/W/R), record."""
    return "\n".join(f"| {i + 1} | {it.get('check', 'TBC')} | {it.get('criteria', 'TBC')} | "
                     f"{it.get('frequency', 'TBC')} | {it.get('point', 'R')} | "
                     f"{it.get('record', 'TBC')} | |" for i, it in enumerate(items))


def generate(kind: str, fields: dict, out_dir: Path) -> list[Path]:
    """Write md + docx for rfi / site_report / method_statement (+ itp_checklist)."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    jobs = [kind]
    if kind == "method_statement":
        jobs.append("itp_checklist")
    paths = []
    for name in jobs:
        f = dict(fields)
        if name == "itp_checklist":
            f["itp_rows"] = itp_rows(fields.get("itp_items", []))
            f.setdefault("itp_no", fields.get("ms_no"))
        text, _ = fill_template(name, f)
        ref = f.get({"rfi": "rfi_no", "site_report": "report_no"}.get(name, "ms_no"), "") or "draft"
        md = out_dir / f"{name}_{ref}.md"
        md.write_text(text, encoding="utf-8")
        paths += [md, markdown_to_docx(text, md.with_suffix(".docx"))]
    return paths


# ---------------------------------------------------------------- calc report
def load_results(paths: list[str]) -> list[dict]:
    """CalcResult JSON files (as written by CalcResult.save)."""
    return [json.loads(Path(p).read_text()) for p in paths]


FIGURE_CAPTIONS = {"frame": "Frame model elevation (frame analysis)",
                   "gantt": "Programme Gantt chart (critical path schedule)"}


def default_caption(path: Path) -> str:
    stem = Path(path).stem
    for key, cap in FIGURE_CAPTIONS.items():
        if stem == key or stem.endswith(f"_{key}"):
            return cap if stem == key else f"{cap} — {stem}"
    return stem.replace("_", " ").strip().capitalize()


def collect_figures(result_paths: list[str], figures: list | None = None, auto: bool = True,
                    base: Path | None = None) -> list[dict]:
    """Figures for the calc report: [{path, caption}] — listed figures first, then (auto) PNGs
    found next to the calc JSON files. Missing listed files raise FileNotFoundError."""
    out, seen = [], set()
    for f in figures or []:
        item = {"path": f} if isinstance(f, str) else dict(f)
        pth = Path(item["path"])
        if not pth.is_absolute() and not pth.exists() and base is not None:
            pth = base / pth
        if not pth.exists():
            raise FileNotFoundError(f"figure not found: {pth}")
        item["path"] = str(pth.resolve())
        item.setdefault("caption", default_caption(pth))
        if item["path"] not in seen:
            seen.add(item["path"])
            out.append(item)
    if auto:
        for d in sorted({Path(r).resolve().parent for r in result_paths}):
            for png in sorted(d.glob("*.png")):
                key = str(png.resolve())
                if key not in seen:
                    seen.add(key)
                    out.append({"path": key, "caption": default_caption(png)})
    return out


def _result_lines(r: dict) -> list[str]:
    lines = [f"Code family: {r.get('family')}  |  Verdict: {r.get('verdict')}"]
    lines += [f"Input {k} = {v}" for k, v in r.get("inputs", {}).items() if not isinstance(v, (list, dict))]
    lines += r.get("steps", [])
    lines += [f"Check {c['name']}: {c['demand']:.3g}/{c['capacity']:.3g} {c['unit']} = "
              f"{c.get('utilization', 0):.2f} {c.get('verdict', '')} ({c.get('clause')})"
              for c in r.get("checks", [])]
    if r.get("required_inputs"):
        lines += ["Required inputs: " + "; ".join(r["required_inputs"])]
    return lines


def calc_report_pdf(project: str, results: list[dict], path: Path,
                    figures: list[dict] | None = None) -> Path:
    """Cover, index, assumptions, results, figures (with captions); DRAFT stamp on every page."""
    from reportlab import rl_config
    rl_config.useA85 = 0   # binary streams: smaller PDF, no ASCII85 text
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer
    from xml.sax.saxutils import escape

    def stamp(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica-Bold", 8)
        canvas.setFillColorRGB(0.8, 0, 0)
        canvas.drawString(36, A4[1] - 24, DRAFT_STAMP)
        canvas.drawString(36, 20, f"{DRAFT_STAMP}  —  page {doc.page}")
        canvas.restoreState()

    ss = getSampleStyleSheet()
    s = [Spacer(1, 200), Paragraph(escape(f"Calculation Report — {project}"), ss["Title"]),
         Paragraph(escape(DRAFT_STAMP), ss["Heading3"]),
         Paragraph(dt.date.today().isoformat(), ss["Normal"]), PageBreak(),
         Paragraph("Index", ss["Heading1"])]
    s += [Paragraph(escape(f"{i + 1}. {r.get('title')}"), ss["Normal"]) for i, r in enumerate(results)]
    s += [Paragraph(escape(f"Figure {i + 1}: {f['caption']}"), ss["Normal"])
          for i, f in enumerate(figures or [])]
    s += [PageBreak(), Paragraph("Assumptions", ss["Heading1"])]
    for r in results:
        s.append(Paragraph(escape(r.get("title", "")), ss["Heading3"]))
        s += [Paragraph(escape(f"- {a}"), ss["Normal"]) for a in r.get("assumptions") or ["none stated"]]
    s += [PageBreak(), Paragraph("Results", ss["Heading1"])]
    for i, r in enumerate(results):
        s.append(Paragraph(escape(f"{i + 1}. {r.get('title')}"), ss["Heading2"]))
        s += [Paragraph(escape(x), ss["Normal"]) for x in _result_lines(r)]
    if figures:
        from reportlab.lib.utils import ImageReader
        s += [PageBreak(), Paragraph("Figures", ss["Heading1"])]
        max_w, max_h = A4[0] - 2 * 72, A4[1] * 0.55
        for i, f in enumerate(figures):
            iw, ih = ImageReader(f["path"]).getSize()
            k = min(max_w / iw, max_h / ih, 1.0)
            s += [Image(f["path"], width=iw * k, height=ih * k),
                  Paragraph(escape(f"Figure {i + 1}: {f['caption']}"), ss["Italic"]), Spacer(1, 12)]
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    SimpleDocTemplate(str(path), pagesize=A4, topMargin=48, bottomMargin=40).build(
        s, onFirstPage=stamp, onLaterPages=stamp)
    return path


def _docx_with_stamp():
    from docx import Document
    doc = Document()
    sec = doc.sections[0]
    sec.header.paragraphs[0].text = DRAFT_STAMP
    sec.footer.paragraphs[0].text = DRAFT_STAMP
    return doc


def calc_report_docx(project: str, results: list[dict], path: Path,
                     figures: list[dict] | None = None) -> Path:
    doc = _docx_with_stamp()
    doc.add_heading(f"Calculation Report — {project}", 0)
    doc.add_paragraph(DRAFT_STAMP)
    doc.add_paragraph(dt.date.today().isoformat())
    doc.add_page_break()
    doc.add_heading("Index", 1)
    for i, r in enumerate(results):
        doc.add_paragraph(f"{i + 1}. {r.get('title')}")
    doc.add_heading("Assumptions", 1)
    for r in results:
        doc.add_heading(r.get("title", ""), 3)
        for a in r.get("assumptions") or ["none stated"]:
            doc.add_paragraph(a, style="List Bullet")
    doc.add_heading("Results", 1)
    for i, r in enumerate(results):
        doc.add_heading(f"{i + 1}. {r.get('title')}", 2)
        for x in _result_lines(r):
            doc.add_paragraph(x)
    if figures:
        from docx.shared import Cm
        doc.add_heading("Figures", 1)
        for i, f in enumerate(figures):
            doc.add_picture(f["path"], width=Cm(15))
            doc.add_paragraph(f"Figure {i + 1}: {f['caption']}", style="Caption")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(path)
    return path


def markdown_to_docx(text: str, path: Path) -> Path:
    """Very simple md -> docx: headings, bullets, table rows as plain lines."""
    doc = _docx_with_stamp()
    for line in text.splitlines():
        if line.startswith("#"):
            level = len(line) - len(line.lstrip("#"))
            doc.add_heading(line.lstrip("# "), min(level, 4))
        elif line.startswith("- "):
            doc.add_paragraph(line[2:], style="List Bullet")
        elif set(line.replace("|", "").strip()) <= {"-", ""} and "|" in line:
            continue
        elif line.strip():
            doc.add_paragraph(line.replace("|", "  ").strip())
    doc.save(path)
    return Path(path)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Toolkit report engine")
    p.add_argument("command", choices=["calc-report", "rfi", "site-report", "method-statement"])
    p.add_argument("--input", required=True)
    p.add_argument("--out", required=True)
    a = p.parse_args(argv)
    d = json.loads(Path(a.input).read_text())
    out = Path(a.out)
    if a.command == "calc-report":
        res = load_results(d["results"])
        figs = collect_figures(d["results"], d.get("figures"), d.get("auto_figures", True),
                               Path(a.input).resolve().parent)
        proj = d.get("project", "TBC")
        for pth in (calc_report_pdf(proj, res, out / "calc_report.pdf", figs),
                    calc_report_docx(proj, res, out / "calc_report.docx", figs)):
            print(pth)
    else:
        for pth in generate(a.command.replace("-", "_"), d, out):
            print(pth)


if __name__ == "__main__":
    main()
