"""5D HTML tool: self-contained page from tests/fixtures/5d_small.json; spend rule = cashflow at month-ends."""
import json
import re
import shutil
import subprocess
from datetime import date
from pathlib import Path

import pytest

from engine import fived_html as fh
from engine import viewer

FIXTURE = Path(__file__).parent / "fixtures" / "5d_small.json"
NODE = shutil.which("node")


@pytest.fixture(scope="module")
def data() -> dict:
    return json.loads(FIXTURE.read_text())


@pytest.fixture(scope="module")
def page(tmp_path_factory, data) -> str:
    out = tmp_path_factory.mktemp("fived") / "FIXTURE-5D.html"
    fh.write_html(FIXTURE, out)
    return out.read_text(encoding="utf-8")


def _script(page: str, sid: str) -> str:
    m = re.search(rf'<script[^>]*id="{sid}"[^>]*>(.*?)</script>', page, re.S)
    assert m, sid
    return m.group(1)


def test_fixture_is_realistic(data):
    kinds = {e["kind"] for e in data["elements"]}
    assert {"foundation", "column", "slab", "core", "facade", "window", "roof", "mep", "temp", "site"} <= kinds
    assert len({e["level"] for e in data["elements"] if e["kind"] == "column"}) == 6
    assert any("CRANE" in e["id"] for e in data["elements"])
    assert sum(e["material"] == "tree" for e in data["elements"]) >= 4
    assert sum(e["material"] == "asphalt" for e in data["elements"]) == 2
    assert 25 <= len(data["baseline"]["activities"]) <= 35 and 12 <= len(data["baseline"]["cost_lines"]) <= 18
    assert data["current"] and data["developer"]


def test_html_builds_self_contained(page, data):
    assert page.startswith("<!doctype html>")
    assert fh.STAMP in page and "Concept 5D model — DRAFT, not for construction" in page
    # only external resources: pinned three.js (+ addons/OrbitControls) from jsdelivr
    urls = set(re.findall(r'https?://[^"\'\s)]+', page))
    assert urls and all(u.startswith(viewer.THREE_CDN) for u in urls), urls
    assert "three@0.160.0" in page and "OrbitControls.js" in page
    assert "<link" not in page and "fonts.googleapis" not in page
    emb = json.loads(_script(page, "fived-data"))
    assert emb == data
    cfg = json.loads(_script(page, "fived-config"))
    assert cfg["selftest"]["baseline"]["mismatches"] == [] and cfg["selftest"]["current"]["mismatches"] == []
    assert cfg["warnings"] == []


def test_tabs_and_controls(page):
    for tab in ("building", "programme", "cost", "baseline", "developer", "sources"):
        assert f'data-tab="{tab}"' in page and f'id="tab-{tab}"' in page
    for cid in ("date-slider", "play", "btn-today", "speed", "prog-select", "tg-facade", "tg-ghosts", "trade-list",
                "cams", "spend-panel", "sel-card", "gantt", "cost-table", "cost-chart", "bl-chart", "bl-table",
                "dev-tdc", "dev-draws", "src-selftest", "src-kinds", "src-judge", "src-exc"):
        assert f'id="{cid}"' in page, cid
    assert fh.DEV_LABEL in page


def test_optional_tabs_absent_without_current_or_developer(tmp_path, data):
    d = dict(data, current=None, developer=None)
    p = tmp_path / "d.json"
    p.write_text(json.dumps(d))
    html = fh.write_html(p, tmp_path / "x.html").read_text()
    assert 'data-tab="baseline"' not in html and 'data-tab="developer"' not in html
    assert 'data-tab="sources"' in html


def test_python_spend_equals_cashflow_at_every_month_end(data):
    for name in ("baseline", "current"):
        blk = data[name]
        for row in blk["cashflow"]:
            assert fh.spend_at(blk, fh.month_end(row["month"])) == pytest.approx(row["cum_usd"], abs=fh.TOLERANCE_USD)
        assert fh.spend_at(blk, blk["completion"]) == pytest.approx(blk["total_usd"], abs=0.01)
        assert fh.spend_at(blk, "2020-01-01") == 0.0


def test_temporary_works_window(data):
    crane = next(e for e in data["elements"] if e["id"] == "T-CRANE-MAST")
    acts = {a["id"]: a for a in data["baseline"]["activities"]}
    s, rf = date.fromisoformat(acts["A020"]["start"]), date.fromisoformat(acts["A400"]["finish"])
    blk = data["baseline"]
    assert fh.element_state(crane, blk, date.fromordinal(s.toordinal() - 1)) == "hidden"
    assert fh.element_state(crane, blk, s) == "active"
    assert fh.element_state(crane, blk, rf) == "active"
    assert fh.element_state(crane, blk, date.fromordinal(rf.toordinal() + 1)) == "hidden"
    col = next(e for e in data["elements"] if e["id"] == "E-L1-C00")
    a = acts[col["activity"]]
    assert fh.element_state(col, blk, date.fromordinal(date.fromisoformat(a["start"]).toordinal() - 1)) == "todo"
    assert fh.element_state(col, blk, a["finish"]) == "done"


@pytest.mark.skipif(NODE is None, reason="node not installed")
def test_js_spend_function_equals_cashflow_and_python(page, data, tmp_path):
    core = _script(page, "fived-core")
    (tmp_path / "core.js").write_text(core)
    (tmp_path / "data.json").write_text(json.dumps(data))
    runner = tmp_path / "run.js"
    runner.write_text("""
const fs = require('fs'), vm = require('vm');
const ctx = {}; vm.runInNewContext(fs.readFileSync(process.argv[2], 'utf8'), ctx);
const F = ctx.FiveD, D = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
const out = {};
for (const n of ['baseline', 'current']) {
  const b = D[n];
  out[n] = {month_end: b.cashflow.map(r => F.spendAt(b, F.monthEnd(r.month))), self: F.selfTest(b, 0.01),
            mid: F.spendAt(b, F.dnum('2026-11-24'))};
}
const crane = D.elements.find(e => e.id === 'T-CRANE-MAST'), P = F.prepare(D.baseline);
out.crane_after = F.elementState(crane, P, P.acts['A400'].f + 1);
out.crane_on = F.elementState(crane, P, P.acts['A400'].f);
process.stdout.write(JSON.stringify(out));
""")
    res = json.loads(subprocess.run([NODE, str(runner), str(tmp_path / "core.js"), str(tmp_path / "data.json")],
                                    check=True, capture_output=True, text=True, timeout=60).stdout)
    for n in ("baseline", "current"):
        blk = data[n]
        for js, row in zip(res[n]["month_end"], blk["cashflow"]):
            assert js == pytest.approx(row["cum_usd"], abs=fh.TOLERANCE_USD)
            assert js == pytest.approx(fh.spend_at(blk, fh.month_end(row["month"])), abs=1e-6)  # same rule as Python
        assert res[n]["self"]["matched"] == res[n]["self"]["months"] == len(blk["cashflow"])
        assert res[n]["mid"] == pytest.approx(fh.spend_at(blk, "2026-11-24"), abs=1e-6)
    assert res["crane_on"] == "active" and res["crane_after"] == "hidden"


@pytest.mark.skipif(NODE is None, reason="node not installed")
def test_page_scripts_parse(page, tmp_path):
    (tmp_path / "ui.js").write_text(_script(page, "fived-ui"))
    (tmp_path / "three.mjs").write_text(_script(page, "fived-3d"))
    for f in ("ui.js", "three.mjs"):
        subprocess.run([NODE, "--check", str(tmp_path / f)], check=True, capture_output=True, timeout=60)


def test_cli_project_mode(tmp_path, data):
    (tmp_path / "5d").mkdir()
    (tmp_path / "5d" / "5d_data.json").write_text(json.dumps(data))
    assert fh.main(["html", "--project", str(tmp_path)]) == 0
    assert (tmp_path / "5d" / f"{data['project']}-5D.html").exists()


def test_cashflow_mismatch_is_detected(data):
    blk = json.loads(json.dumps(data["baseline"]))
    blk["cashflow"][2]["cum_usd"] += 100.0
    st = fh.check_cashflow(blk)
    assert st["matched"] == st["months"] - 1 and st["mismatches"][0]["month"] == blk["cashflow"][2]["month"]
