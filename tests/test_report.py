import json
from engine import report as r
from engine.common import DRAFT_STAMP, CalcResult, Check


def _result(tmp_path):
    # unverified hand-check: simply supported beam M = wL^2/8 = 10*6^2/8 = 45 kNm
    c = CalcResult("Beam B1", "EC", {"L_m": 6, "w_kN_per_m": 10}, assumptions=["simply supported"],
                   steps=["M_Ed = 10*6^2/8 = 45.0 kNm"], checks=[Check("bending", 45, 60, "kNm")])
    c.save(tmp_path, "b1")
    return tmp_path / "b1.json"


def test_calc_report_pdf_docx_stamped(tmp_path):
    res = r.load_results([str(_result(tmp_path))])
    pdf = r.calc_report_pdf("Demo", res, tmp_path / "c.pdf")
    import fitz
    doc = fitz.open(pdf)
    assert doc.page_count >= 4
    assert all("DRAFT" in p.get_text() for p in doc)
    d = r.calc_report_docx("Demo", res, tmp_path / "c.docx")
    from docx import Document
    dd = Document(d)
    assert dd.sections[0].header.paragraphs[0].text == DRAFT_STAMP
    assert any(p.text == "Assumptions" for p in dd.paragraphs)


def test_rfi_missing_fields_listed(tmp_path):
    text, missing = r.fill_template("rfi", {"rfi_no": "001", "subject": "Slab edge"})
    assert DRAFT_STAMP in text and "question" in missing and "## Required inputs" in text


def test_method_statement_and_itp(tmp_path):
    paths = r.generate("method_statement", {"ms_no": "MS01", "activity": "Slab pour",
                       "itp_items": [{"check": "Cover", "criteria": "per drawing", "point": "H"}]}, tmp_path)
    names = {p.name for p in paths}
    assert {"method_statement_MS01.md", "itp_checklist_MS01.md", "itp_checklist_MS01.docx"} <= names
    assert "| 1 | Cover |" in (tmp_path / "itp_checklist_MS01.md").read_text()


def test_cli_site_report(tmp_path):
    inp = tmp_path / "i.json"
    inp.write_text(json.dumps({"report_no": "SR1", "project": "X"}))
    r.main(["site-report", "--input", str(inp), "--out", str(tmp_path / "o")])
    assert (tmp_path / "o" / "site_report_SR1.docx").exists()


def test_calc_report_includes_figures(tmp_path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    js = _result(tmp_path)
    fig, ax = plt.subplots()
    ax.plot([0, 1], [0, 1])
    fig.savefig(tmp_path / "frame.png")
    ax.plot([0, 1], [1, 0])          # different image (identical PNGs are de-duplicated in the PDF)
    fig.savefig(tmp_path / "gantt.png")
    plt.close(fig)
    figs = r.collect_figures([str(js)], [{"path": str(tmp_path / "gantt.png"), "caption": "Programme"}])
    assert [f["caption"] for f in figs] == ["Programme", "Frame model elevation (frame analysis)"]
    inp = tmp_path / "rep.json"
    inp.write_text(json.dumps({"project": "Demo", "results": [str(js)]}))
    r.main(["calc-report", "--input", str(inp), "--out", str(tmp_path / "o")])
    import fitz
    doc = fitz.open(tmp_path / "o" / "calc_report.pdf")
    text = "".join(p.get_text() for p in doc)
    assert "Figure 1: Frame model elevation" in text and "Figure 2:" in text
    assert sum(len(p.get_images()) for p in doc) >= 2 and all("DRAFT" in p.get_text() for p in doc)
    from docx import Document
    dd = Document(tmp_path / "o" / "calc_report.docx")
    assert len(dd.inline_shapes) == 2 and any(p.text.startswith("Figure 2:") for p in dd.paragraphs)
