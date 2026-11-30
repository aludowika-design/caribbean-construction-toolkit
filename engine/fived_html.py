"""Toolkit engine: 5D HTML tool. Concept 5D model — DRAFT, not for construction.

Reads the 5D data contract (docs/specs/5d_data_schema.md, produced by engine/fived.py) and writes ONE
self-contained HTML page: 3D building (three.js @0.160.0 + OrbitControls from cdn.jsdelivr.net, nothing
else external) linked to the programme (4D) and the cost plan (5D).

Commands:
  html --project <dir>               reads <dir>/5d/5d_data.json -> <dir>/5d/<project>-5D.html
  html --data <json> --out <file>    any data file -> any output file

Tabs: Building (3D, date slider + play, trade/facade toggles, cameras, click -> activity/cost), Programme
(Gantt, critical path red, baseline grey bars when `current` exists), Cost plan, Baseline (only with
`current`), Developer (only with `developer`), Sources & limits. One shared date state drives all of them.

Spend rule (contract): spend(date) = sum over cost lines of budget x share x fraction of the linked activity
complete at that date; linear in CALENDAR days, start and finish days inclusive, value at the END of the day:
fraction = 0 before start, (date - start + 1) / (finish - start + 1) during, 1 from the finish day on.
`spend_at()` below is the Python port of the in-page JavaScript `FiveD.spendAt()`; both must reproduce
`cashflow[].cum_usd` at every month-end (checked at build time and again in the browser).
"""
from __future__ import annotations

import argparse
import calendar
import html
import json
import sys
from datetime import date
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.common import DRAFT_STAMP, fx_rate  # noqa: E402
from engine.render import MEP_COLOURS, SCHEMES  # noqa: E402
from engine.viewer import LABELS, THREE_CDN, THREE_VERSION  # noqa: E402

STAMP = "Concept 5D model — DRAFT, not for construction"
DEV_LABEL = "Draft for own review — not financial advice"
TOLERANCE_USD = 0.01  # month-end spend must match cashflow cum to the cent

_PAL = SCHEMES["warm_white"]
# Display colour per material when an element has no `colour` (architecture from the approved scheme).
MATERIAL_COLOURS = {
    "concrete": _PAL["IfcColumn"], "render": _PAL["IfcWall"], "glass": _PAL["IfcWindow"],
    "timber": _PAL["IfcDoor"], "steel": "#8C8F93", "asphalt": "#3A3B3D", "paving": "#BDB5A8",
    "grass": "#6E8B4A", "tree": "#4F7A3A", "mep": "#9E9E9E",
}
TRADE_LABELS = {
    "structure": "Structure", "facade": "Facade & windows", "roof": "Roof", "temporary": "Temporary works",
    "site": "Site context", "finishes": "Finishes", "prelims": "Preliminaries", "mep": "MEP (general)",
}
TRADE_ORDER = ["structure", "facade", "roof", "finishes", "mep", "temporary", "site"]
VIEWER_LIMITS = [
    "Geometry is schematic: every element is drawn as its axis-aligned box from the 5D data (or its mesh when "
    "given); trees are drawn as a trunk plus canopy fitted to their box. Not a measured or coordinated model.",
    "Element states on the slider date: complete = finished on or before the date; in progress = between activity "
    "start and finish (highlighted); not started = faint ghost. Temporary works appear from the start of their "
    "install activity until the finish of their remove activity.",
    "Spend to date is value earned on the selected programme using the contract rule (linear in calendar days, "
    "inclusive). It is not a payment forecast: no payment lag or retention unless the judgement log says so.",
    "Thin, tall temporary steel elements (scaffold, edge protection, screens) are drawn see-through so the "
    "works behind them stay visible.",
    "Asphalt, paving and grass textures are procedural (generated in the page); colours follow the approved "
    "palette (engine/render.py) and route-mep system colours.",
    "The 3D view needs internet for three.js " + THREE_VERSION + " (cdn.jsdelivr.net); all tables, the Gantt "
    "and the charts work offline.",
    "Developer figures are read as given in the 5D data; the page does not re-calculate IRR or margin.",
]


# ---------------------------------------------------------------- spend rule (Python port of FiveD.spendAt)
def _d(iso: str) -> date:
    return date.fromisoformat(iso[:10])


def month_end(ym: str) -> date:
    y, m = int(ym[:4]), int(ym[5:7])
    return date(y, m, calendar.monthrange(y, m)[1])


def activity_fraction(act: dict, day: date) -> float:
    s, f = _d(act["start"]), _d(act["finish"])
    if day < s:
        return 0.0
    if day >= f:
        return 1.0
    return ((day - s).days + 1) / ((f - s).days + 1)


def spend_at(block: dict, day: date | str) -> float:
    """Cumulative spend (USD) at the end of `day` — same order of summation as the JavaScript."""
    day = _d(day) if isinstance(day, str) else day
    acts = {a["id"]: a for a in block.get("activities", [])}
    total = 0.0
    for line in block.get("cost_lines", []):
        for link in line.get("activities", []):
            a = acts.get(link["id"])
            if a is not None:
                total += line["budget_usd"] * link["share"] * activity_fraction(a, day)
    return total


def element_state(el: dict, block: dict, day: date | str) -> str:
    """'done' | 'active' | 'todo' (ghost) | 'hidden' (temporary works outside their window)."""
    day = _d(day) if isinstance(day, str) else day
    acts = {a["id"]: a for a in block.get("activities", [])}
    a = acts.get(el.get("activity") or "")
    if a is None:
        return "done"
    s, f = _d(a["start"]), _d(a["finish"])
    r = acts.get(el.get("remove_activity") or "")
    if el.get("kind") == "temp" or r is not None:
        if day < s or (r is not None and day > _d(r["finish"])):
            return "hidden"
        if day < f or (r is not None and day >= _d(r["start"])):
            return "active"
        return "done"
    return "todo" if day < s else "active" if day < f else "done"


def check_cashflow(block: dict | None) -> dict | None:
    """Re-run the spend rule at every month-end and compare with block['cashflow'][].cum_usd."""
    if not block:
        return None
    rows, worst = [], 0.0
    for r in block.get("cashflow", []):
        v = spend_at(block, month_end(r["month"]))
        diff = v - float(r["cum_usd"])
        worst = max(worst, abs(diff))
        if abs(diff) > TOLERANCE_USD:
            rows.append({"month": r["month"], "spend_rule_usd": round(v, 2), "cashflow_cum_usd": r["cum_usd"],
                         "diff_usd": round(diff, 2)})
    n = len(block.get("cashflow", []))
    return {"months": n, "matched": n - len(rows), "max_diff_usd": round(worst, 4), "mismatches": rows,
            "tolerance_usd": TOLERANCE_USD}


# ---------------------------------------------------------------- payload
def _trade_label(t: str) -> str:
    if t.startswith("mep:"):
        k = t[4:]
        return "MEP · " + LABELS["en"].get(k, k.replace("_", " ").capitalize())
    return TRADE_LABELS.get(t, t.replace("_", " ").capitalize())


def _trade_colour(t: str) -> str:
    if t.startswith("mep:"):
        return MEP_COLOURS.get(t[4:], MATERIAL_COLOURS["mep"])
    return {"structure": _PAL["IfcColumn"], "facade": _PAL["IfcWall"], "roof": "#8F8B84",
            "temporary": "#E8B923", "site": "#6E8B4A", "finishes": "#D9CBB0"}.get(t, "#B8AE9C")


def _trade_key(t: str) -> tuple:
    base = t.split(":")[0]
    return (TRADE_ORDER.index(base) if base in TRADE_ORDER else len(TRADE_ORDER), t)


def validate(data: dict) -> list[str]:
    """Contract problems that do not stop the build; listed in the Sources & limits tab."""
    warn = []
    for k in ("project", "baseline", "elements"):
        if k not in data:
            raise ValueError(f"5D data is missing '{k}' (see docs/specs/5d_data_schema.md)")
    for name in ("baseline", "current"):
        b = data.get(name)
        if not b:
            continue
        ids = {a["id"] for a in b.get("activities", [])}
        for c in b.get("cost_lines", []):
            for lk in c.get("activities", []):
                if lk["id"] not in ids:
                    warn.append(f"{name}: cost line {c['id']} links unknown activity {lk['id']}")
            sh = sum(lk["share"] for lk in c.get("activities", []))
            if c.get("activities") and abs(sh - 1.0) > 1e-6:
                warn.append(f"{name}: cost line {c['id']} shares sum to {sh:.4f}, not 1.0")
    acts = {a["id"] for a in data["baseline"].get("activities", [])}
    lines = {c["id"] for c in data["baseline"].get("cost_lines", [])}
    for e in data["elements"]:
        if e.get("activity") and e["activity"] not in acts:
            warn.append(f"element {e['id']}: activity {e['activity']} not in baseline (shown complete)")
        if e.get("cost_line") and e["cost_line"] not in lines:
            warn.append(f"element {e['id']}: cost line {e['cost_line']} not in baseline")
    return warn[:200]


def build_config(data: dict) -> dict:
    rate = (data.get("currency") or {}).get("rate") or fx_rate()
    trades = sorted({e.get("trade") or "other" for e in data["elements"]}, key=_trade_key)
    counts = {}
    kinds: dict[str, dict] = {}
    for e in data["elements"]:
        t = e.get("trade") or "other"
        counts[t] = counts.get(t, 0) + 1
        k = kinds.setdefault(e.get("kind", "?"), {"count": 0, "sources": {}})
        k["count"] += 1
        s = e.get("source") or "—"
        k["sources"][s] = k["sources"].get(s, 0) + 1
    return {
        "stamp": STAMP, "draft": DRAFT_STAMP, "dev_label": DEV_LABEL, "rate": rate,
        "alt": (data.get("currency") or {}).get("alt", "XCG"), "three": THREE_VERSION,
        "palette": MATERIAL_COLOURS, "mep_colours": MEP_COLOURS,
        "trades": [{"key": t, "label": _trade_label(t), "colour": _trade_colour(t), "count": counts[t]}
                   for t in trades],
        "kinds": kinds, "limits": VIEWER_LIMITS, "warnings": validate(data),
        "selftest": {"baseline": check_cashflow(data["baseline"]), "current": check_cashflow(data.get("current"))},
        "tolerance": TOLERANCE_USD,
    }


def _json_script(obj) -> str:
    return (json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
            .replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026"))


def render_html(data: dict) -> str:
    cfg = build_config(data)
    tabs = [("building", "Building"), ("programme", "Programme"), ("cost", "Cost plan")]
    if data.get("current"):
        tabs.append(("baseline", "Baseline"))
    if data.get("developer"):
        tabs.append(("developer", "Developer"))
    tabs.append(("sources", "Sources &amp; limits"))
    tab_html = "".join(f'<button class="tab-btn{" on" if i == 0 else ""}" data-tab="{k}" role="tab">{v}</button>'
                       for i, (k, v) in enumerate(tabs))
    rep = {
        "%%TITLE%%": html.escape(f"{data['project']} — 5D model"),
        "%%PROJECT%%": html.escape(str(data["project"])),
        "%%STAMP%%": html.escape(STAMP), "%%DRAFT%%": html.escape(DRAFT_STAMP),
        "%%DEVLABEL%%": html.escape((data.get("developer") or {}).get("label") or DEV_LABEL),
        "%%TABS%%": tab_html, "%%CDN%%": THREE_CDN, "%%THREEV%%": THREE_VERSION,
        "%%CORE%%": CORE_JS, "%%UI%%": UI_JS, "%%THREEJS%%": THREE_JS, "%%CSS%%": CSS,
        "%%DATA%%": _json_script(data), "%%CONFIG%%": _json_script(cfg),  # data last: never re-scanned
    }
    out = HTML_TEMPLATE
    for k, v in rep.items():
        out = out.replace(k, v)
    return out


def write_html(data_path: Path, out_path: Path) -> Path:
    data = json.loads(Path(data_path).read_text(encoding="utf-8"))
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(render_html(data), encoding="utf-8")
    return out_path


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Toolkit 5D HTML tool (concept, DRAFT)")
    p.add_argument("command", choices=["html"])
    p.add_argument("--project", help="project folder containing 5d/5d_data.json")
    p.add_argument("--data", help="5D data JSON (with --out)")
    p.add_argument("--out", help="output HTML file (with --data)")
    a = p.parse_args(argv)
    if a.project:
        proj = Path(a.project)
        data_path = proj / "5d" / "5d_data.json"
        data = json.loads(data_path.read_text(encoding="utf-8"))
        out = proj / "5d" / f"{data.get('project') or proj.name}-5D.html"
    elif a.data and a.out:
        data_path, out = Path(a.data), Path(a.out)
        data = json.loads(data_path.read_text(encoding="utf-8"))
    else:
        p.error("use --project <dir>  or  --data <json> --out <file>")
    write_html(data_path, out)
    for name in ("baseline", "current"):
        st = check_cashflow(data.get(name))
        if st:
            flag = "OK" if not st["mismatches"] else "MISMATCH"
            print(f"{name}: spend rule vs cashflow {st['matched']}/{st['months']} month-ends {flag} "
                  f"(max diff USD {st['max_diff_usd']})")
    print(out)
    return 0


# ---------------------------------------------------------------- page
CSS = r"""
:root{--bg:#141518;--chrome:#1B1C20;--panel:#1F2125;--panel2:#272A2F;--line:#34373D;--ink:#E8E6E1;--muted:#9C998F;
--faint:#6F6C66;--accent:#D6A24C;--accent2:#F0C77A;--crit:#E5484D;--ok:#62A86E;--warn:#E0A23B;--ghost:#E8E4DA}
*{box-sizing:border-box}
html,body{margin:0;height:100%;background:var(--bg);color:var(--ink);
font:13px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",Inter,Roboto,"Helvetica Neue",Arial,sans-serif}
body{display:grid;grid-template-rows:50px 48px 1fr;overflow:hidden}
button,select,input{font:inherit;color:inherit}
.num,td.n{font-variant-numeric:tabular-nums}
header{display:flex;align-items:center;gap:18px;padding:0 16px;background:var(--chrome);border-bottom:1px solid var(--line)}
.brand{display:flex;align-items:center;gap:10px;min-width:0}
.logo{width:30px;height:30px;border-radius:7px;background:linear-gradient(135deg,#3A3C42,#24262A);border:1px solid #45484F;
display:grid;place-items:center;font-weight:700;font-size:12px;color:var(--accent2);letter-spacing:.02em}
.pname{font-weight:650;font-size:14px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:280px}
.psub{color:var(--muted);font-size:11px}
nav{display:flex;gap:2px;margin-left:8px;overflow-x:auto}
.tab-btn{background:none;border:0;padding:8px 12px;border-radius:6px;color:var(--muted);cursor:pointer;white-space:nowrap;font-weight:550}
.tab-btn:hover{color:var(--ink);background:#26282D}
.tab-btn.on{color:var(--ink);background:#2C2F35;box-shadow:inset 0 -2px 0 var(--accent)}
.draft-chip{margin-left:auto;padding:3px 9px;border:1px solid var(--crit);color:#F3A6A8;border-radius:4px;font-size:11px;
font-weight:650;letter-spacing:.06em;white-space:nowrap}
#timeline{display:flex;align-items:center;gap:10px;padding:0 16px;background:#18191C;border-bottom:1px solid var(--line)}
.icon-btn{width:32px;height:30px;border-radius:6px;border:1px solid var(--line);background:var(--panel2);cursor:pointer;
display:grid;place-items:center;flex:none}
.icon-btn:hover{border-color:#4A4D54}
.icon-btn.on{background:var(--accent);border-color:var(--accent);color:#1A1A1A}
.sel{background:var(--panel2);border:1px solid var(--line);border-radius:6px;padding:5px 6px;flex:none}
#date-slider{flex:1;min-width:120px;accent-color:var(--accent)}
#date-label{min-width:150px;font-weight:650;text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
#date-sub{color:var(--muted);font-size:11px;white-space:nowrap}
.tl-kpi{display:flex;flex-direction:column;align-items:flex-end;line-height:1.2;min-width:150px;white-space:nowrap}
.tl-kpi b{font-variant-numeric:tabular-nums}
.ghost-btn{background:none;border:1px solid var(--line);border-radius:6px;padding:5px 10px;cursor:pointer;color:var(--ink);flex:none}
.ghost-btn:hover{border-color:#4A4D54}
main{position:relative;min-height:0}
.tab{position:absolute;inset:0;display:none;overflow:auto}
.tab.on{display:block}
#tab-building{overflow:hidden}
#viewport{position:absolute;inset:0;background:#cfd3cf}
#viewport canvas{display:block}
.float{position:absolute;background:rgba(27,28,32,.93);border:1px solid var(--line);border-radius:10px;
box-shadow:0 6px 24px rgba(0,0,0,.35);backdrop-filter:blur(6px);overflow:auto}
#left-panel{top:12px;left:12px;width:248px;max-height:calc(100% - 70px);padding:12px}
#right-panel{top:12px;right:12px;width:330px;max-height:calc(100% - 70px);padding:12px}
h4{margin:12px 0 6px;font-size:10.5px;text-transform:uppercase;letter-spacing:.12em;color:var(--muted);font-weight:650}
h4:first-child{margin-top:0}
.sw-row{display:flex;align-items:center;gap:8px;padding:3px 0;cursor:pointer;user-select:none}
.sw-row input{accent-color:var(--accent);margin:0}
.swatch{width:11px;height:11px;border-radius:3px;flex:none;border:1px solid rgba(255,255,255,.15)}
.sw-row .lbl{flex:1}.sw-row .cnt{color:var(--faint);font-variant-numeric:tabular-nums;font-size:12px}
.switch{display:flex;align-items:center;justify-content:space-between;padding:4px 0;cursor:pointer;user-select:none}
.switch input{appearance:none;width:30px;height:17px;border-radius:9px;background:#3A3D43;position:relative;cursor:pointer;margin:0;transition:.15s}
.switch input::after{content:"";position:absolute;top:2px;left:2px;width:13px;height:13px;border-radius:50%;background:#C9C6BF;transition:.15s}
.switch input:checked{background:var(--accent)}.switch input:checked::after{left:15px;background:#1A1A1A}
.cams{display:grid;grid-template-columns:1fr 1fr;gap:5px}
.cams button{background:var(--panel2);border:1px solid var(--line);border-radius:6px;padding:6px 6px;cursor:pointer;font-size:12px;
text-align:left;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.cams button:hover{border-color:var(--accent)}
.legend{display:flex;flex-direction:column;gap:4px;font-size:12px;color:var(--muted)}
.legend span{display:flex;align-items:center;gap:7px}
.big{font-size:20px;font-weight:650;font-variant-numeric:tabular-nums;letter-spacing:-.01em}
.sub{color:var(--muted);font-size:12px}
.bar{height:6px;background:#33363C;border-radius:3px;overflow:hidden;margin:6px 0}
.bar i{display:block;height:100%;background:var(--accent);border-radius:3px}
.kv{display:grid;grid-template-columns:auto 1fr;gap:3px 10px;font-size:12.5px}
.kv dt{color:var(--muted)}.kv dd{margin:0;text-align:right;font-variant-numeric:tabular-nums}
.act-list{display:flex;flex-direction:column;gap:2px;margin:0;padding:0;list-style:none}
.act-list li{padding:6px 7px;border-radius:6px;cursor:pointer;border:1px solid transparent}
.act-list li:hover{background:#26282D;border-color:var(--line)}
.act-list .t{display:flex;gap:6px;align-items:baseline}.act-list .id{color:var(--faint);font-size:11px;flex:none}
.act-list .nm{flex:1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.crit-dot{width:7px;height:7px;border-radius:50%;background:var(--crit);flex:none;display:inline-block}
.pct{color:var(--muted);font-size:11px;font-variant-numeric:tabular-nums}
#sel-card{border-top:1px solid var(--line);margin-top:12px;padding-top:10px;display:none}
.sel-h{display:flex;align-items:center;gap:8px;justify-content:space-between}
.sel-h b{font-size:14px;word-break:break-all}
.tag{display:inline-block;padding:1px 6px;border-radius:4px;background:#2E3136;color:var(--muted);font-size:11px;margin-right:4px}
.tag.crit{background:rgba(229,72,77,.15);color:#F3A6A8}.tag.act{background:rgba(214,162,76,.18);color:var(--accent2)}
.tag.done{background:rgba(98,168,110,.16);color:#9FD3A8}
.x-btn{background:none;border:0;color:var(--muted);cursor:pointer;font-size:16px;line-height:1}
.link{color:var(--accent2);cursor:pointer;text-decoration:none;border-bottom:1px dotted var(--accent2)}
#hud{position:absolute;left:12px;bottom:46px;font-size:11px;color:#3A3A3A;background:rgba(255,255,255,.55);padding:2px 7px;
border-radius:4px;font-variant-numeric:tabular-nums;pointer-events:none}
#stamp{position:fixed;left:50%;bottom:10px;transform:translateX(-50%);z-index:50;background:rgba(20,21,24,.9);color:#F0E9DA;
border:1px solid var(--accent);padding:4px 14px;border-radius:4px;font-weight:650;letter-spacing:.05em;font-size:11.5px;
pointer-events:none;white-space:nowrap}
#offline{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);max-width:440px;padding:18px;text-align:center;display:none;
background:var(--panel);border:1px solid var(--crit);border-radius:10px;z-index:5}
.page{padding:18px 20px 70px;max-width:1500px;margin:0 auto}
.page h2{font-size:17px;margin:0 0 2px;font-weight:650}
.page .lead{color:var(--muted);margin:0 0 14px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:10px;margin-bottom:14px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:12px 14px;min-width:0}
.card .k{color:var(--muted);font-size:11px;text-transform:uppercase;letter-spacing:.1em;font-weight:600}
.card .v{font-size:19px;font-weight:650;font-variant-numeric:tabular-nums;margin-top:3px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.card .s{color:var(--muted);font-size:12px;font-variant-numeric:tabular-nums}
.card .d-up{color:#F3A6A8}.card .d-dn{color:#9FD3A8}
.box{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:12px 14px;margin-bottom:14px;min-width:0;overflow-x:auto}
.box h3{margin:0 0 8px;font-size:13px;font-weight:650;display:flex;justify-content:space-between;align-items:center;gap:10px}
.box h3 .sub{font-weight:400}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:14px}
canvas.chart{width:100%;height:300px;display:block;cursor:crosshair}
table.t{width:100%;border-collapse:collapse;font-size:12.5px}
table.t th{text-align:left;color:var(--muted);font-weight:600;font-size:11px;text-transform:uppercase;letter-spacing:.06em;
padding:6px 8px;border-bottom:1px solid var(--line);position:sticky;top:0;background:var(--panel)}
table.t td{padding:6px 8px;border-bottom:1px solid #2A2D32;vertical-align:top}
table.t th.n,table.t td.n{text-align:right;white-space:nowrap}
table.t tr.click{cursor:pointer}table.t tr.click:hover td{background:#25282D}
table.t tr.sel td{background:rgba(214,162,76,.12)}
table.t tfoot td{font-weight:650;border-top:1px solid var(--line);border-bottom:0}
.mini{display:inline-block;width:70px;height:5px;background:#33363C;border-radius:3px;overflow:hidden;vertical-align:middle;margin-right:6px}
.mini i{display:block;height:100%;background:var(--accent)}
.banner{border:1px solid var(--warn);background:rgba(224,162,59,.08);color:#F1D29B;border-radius:8px;padding:8px 12px;margin-bottom:14px;font-weight:600}
#gantt-wrap{position:relative;background:var(--panel);border:1px solid var(--line);border-radius:10px;overflow:auto}
#gantt{display:block}
#gantt-tip{position:fixed;pointer-events:none;background:#0F1012;border:1px solid var(--line);border-radius:6px;padding:6px 9px;
font-size:12px;display:none;z-index:60;max-width:340px;box-shadow:0 4px 14px rgba(0,0,0,.4)}
.lg{display:flex;flex-wrap:wrap;gap:14px;color:var(--muted);font-size:12px;align-items:center}
.lg i{display:inline-block;width:18px;height:8px;border-radius:2px;margin-right:6px;vertical-align:middle}
#gantt-detail{margin-bottom:12px;display:none}
.ok{color:#9FD3A8}.bad{color:#F3A6A8}
ul.plain{margin:4px 0 0;padding-left:18px}ul.plain li{margin:3px 0}
.foot{color:var(--faint);font-size:11.5px;margin-top:18px}
@media (max-width:900px){.grid2{grid-template-columns:1fr}.tl-kpi{display:none}#right-panel{width:280px}}
@media (max-width:700px){body{grid-template-rows:auto 48px 1fr}header{flex-wrap:wrap;padding:8px 12px;gap:8px}
nav{order:3;width:100%;margin:0}.psub{display:none}#date-sub,#speed{display:none}#date-label{min-width:0}
#left-panel{width:calc(100% - 24px);max-height:34%;}#right-panel{top:auto;bottom:46px;left:12px;width:calc(100% - 24px);max-height:36%}
#hud{display:none}.page{padding:14px 12px 70px}#stamp{font-size:10px;padding:3px 8px}}
"""

CORE_JS = r"""
(function (root) {
  'use strict';
  var DAY = 86400000;
  function dnum(iso) { var p = String(iso).slice(0, 10).split('-').map(Number); return Math.round(Date.UTC(p[0], p[1] - 1, p[2] || 1) / DAY); }
  function diso(n) { return new Date(n * DAY).toISOString().slice(0, 10); }
  function monthEnd(ym) { var p = String(ym).split('-').map(Number); return Math.round(Date.UTC(p[0], p[1], 0) / DAY); }
  var cache = typeof WeakMap !== 'undefined' ? new WeakMap() : null;
  // Prepared programme: activity day numbers + cost links in data order (same summation order as Python).
  function prepare(block) {
    if (!block) return null;
    if (cache && cache.has(block)) return cache.get(block);
    var acts = {}, links = [], byLine = {}, i, j;
    for (i = 0; i < block.activities.length; i++) {
      var a = block.activities[i];
      acts[a.id] = {a: a, s: dnum(a.start), f: dnum(a.finish)};
    }
    for (i = 0; i < block.cost_lines.length; i++) {
      var c = block.cost_lines[i], ls = c.activities || [];
      byLine[c.id] = [];
      for (j = 0; j < ls.length; j++) {
        var x = acts[ls[j].id];
        if (!x) continue;
        var L = {line: c, act: x, share: ls[j].share, budget: c.budget_usd};
        links.push(L); byLine[c.id].push(L);
      }
    }
    var P = {block: block, acts: acts, links: links, byLine: byLine};
    if (cache) cache.set(block, P);
    return P;
  }
  // Fraction of an activity complete at the END of day d: linear in calendar days, start/finish inclusive.
  function fraction(s, f, d) {
    if (d < s) return 0;
    if (d >= f) return 1;
    return (d - s + 1) / (f - s + 1);
  }
  function spendAt(block, d) {
    var P = prepare(block), t = 0;
    for (var i = 0; i < P.links.length; i++) {
      var L = P.links[i];
      t += L.budget * L.share * fraction(L.act.s, L.act.f, d);
    }
    return t;
  }
  function lineSpendAt(block, lineId, d) {
    var P = prepare(block), t = 0, ls = P.byLine[lineId] || [];
    for (var i = 0; i < ls.length; i++) t += ls[i].budget * ls[i].share * fraction(ls[i].act.s, ls[i].act.f, d);
    return t;
  }
  function actFraction(block, id, d) {
    var x = prepare(block).acts[id];
    return x ? fraction(x.s, x.f, d) : null;
  }
  // 'done' | 'active' | 'todo' (ghost) | 'hidden' (temporary works outside install..remove window)
  function elementState(e, P, d) {
    var a = e.activity ? P.acts[e.activity] : null;
    if (!a) return 'done';
    var r = e.remove_activity ? P.acts[e.remove_activity] : null;
    if (e.kind === 'temp' || r) {
      if (d < a.s || (r && d > r.f)) return 'hidden';
      if (d < a.f || (r && d >= r.s)) return 'active';
      return 'done';
    }
    return d < a.s ? 'todo' : d < a.f ? 'active' : 'done';
  }
  function selfTest(block, tol) {
    if (!block) return null;
    tol = tol || 0.01;
    var rows = [], worst = 0, cf = block.cashflow || [];
    for (var i = 0; i < cf.length; i++) {
      var v = spendAt(block, monthEnd(cf[i].month)), diff = v - cf[i].cum_usd;
      worst = Math.max(worst, Math.abs(diff));
      rows.push({month: cf[i].month, spend: v, cum: cf[i].cum_usd, diff: diff, ok: Math.abs(diff) <= tol});
    }
    return {months: cf.length, matched: rows.filter(function (r) { return r.ok; }).length, max_diff_usd: worst, rows: rows};
  }
  root.FiveD = {dnum: dnum, diso: diso, monthEnd: monthEnd, prepare: prepare, fraction: fraction, spendAt: spendAt,
                lineSpendAt: lineSpendAt, actFraction: actFraction, elementState: elementState, selfTest: selfTest};
})(typeof globalThis !== 'undefined' ? globalThis : this);
"""

UI_JS = r"""
(function () {
'use strict';
const D = JSON.parse(document.getElementById('fived-data').textContent);
const CFG = JSON.parse(document.getElementById('fived-config').textContent);
const F = window.FiveD;
const BASE = D.baseline, CUR = D.current || null, DEV = D.developer || null;
const RATE = (D.currency && D.currency.rate) || CFG.rate, ALT = CFG.alt || 'XCG';
const $ = id => document.getElementById(id);
const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const nf0 = new Intl.NumberFormat('en-US', {maximumFractionDigits: 0});
const usd = v => 'USD ' + nf0.format(Math.round(v));
const xcg = v => ALT + ' ' + nf0.format(Math.round(v * RATE));
const mny = v => `${usd(v)}<div class="sub">${xcg(v)}</div>`;
const comp = v => { const a = Math.abs(v); return a >= 1e6 ? (v / 1e6).toFixed(2) + 'M' : a >= 1e3 ? (v / 1e3).toFixed(0) + 'k' : v.toFixed(0); };
const pct = v => (v * 100).toFixed(1) + '%';
const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const WD = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
function fdate(d, wd) { const t = new Date(d * 86400000); return (wd ? WD[t.getUTCDay()] + ' ' : '') + String(t.getUTCDate()).padStart(2, '0') + ' ' + MON[t.getUTCMonth()] + ' ' + t.getUTCFullYear(); }
const fiso = iso => iso ? fdate(F.dnum(iso)) : '—';
const natural = (a, b) => String(a).localeCompare(String(b), undefined, {numeric: true});

// ---- shared date / selection state ------------------------------------------------------------
const allActs = BASE.activities.concat(CUR ? CUR.activities : []);
const R0 = Math.min(...allActs.map(a => F.dnum(a.start))) - 7;
const R1 = Math.max(...allActs.map(a => F.dnum(a.finish))) + 14;
const TODAY = F.dnum((CUR && CUR.data_date) || D.generated || BASE.activities[0].start);
const App = window.App = {
  data: D, cfg: CFG, R0, R1, today: TODAY, day: Math.min(Math.max(TODAY, R0), R1), prog: CUR ? 'current' : 'baseline',
  tab: 'building', sel: null, layers: {facade: true, ghosts: true, xray: false, trade: {}}, ls: {}, drawn: {},
  on(ev, fn) { (this.ls[ev] ||= []).push(fn); },
  emit(ev, x) { (this.ls[ev] || []).forEach(fn => fn(x)); },
  block() { return this.prog === 'current' && CUR ? CUR : BASE; },
  P() { return F.prepare(this.block()); },
  setDate(d, src) { d = Math.round(Math.min(Math.max(d, R0), R1)); if (d === this.day && src !== 'force') return; this.day = d; this.emit('date', src); },
  select(s) { this.sel = s; this.emit('select'); },
  selectedElements() {
    const s = this.sel; if (!s) return [];
    const E = D.elements, out = [];
    if (s.type === 'element') return [s.idx];
    if (s.type === 'activity') { E.forEach((e, i) => { if (e.activity === s.id || e.remove_activity === s.id) out.push(i); }); return out; }
    if (s.type === 'cost') {
      E.forEach((e, i) => { if (e.cost_line === s.id) out.push(i); });
      if (!out.length) { const L = (this.P().byLine[s.id] || []).map(l => l.act.a.id); E.forEach((e, i) => { if (L.includes(e.activity)) out.push(i); }); }
      return out;
    }
    return out;
  },
  syncState() { return {app: this.day, slider: +$('date-slider').value, gantt: this.drawn.gantt, charts: this.drawn.charts, three: this.drawn.three}; },
};
CFG.trades.forEach(t => { App.layers.trade[t.key] = true; });

// ---- tabs ------------------------------------------------------------------------------------------
document.querySelectorAll('.tab-btn').forEach(b => b.addEventListener('click', () => showTab(b.dataset.tab)));
function showTab(t) {
  App.tab = t;
  document.querySelectorAll('.tab-btn').forEach(b => b.classList.toggle('on', b.dataset.tab === t));
  document.querySelectorAll('.tab').forEach(s => s.classList.toggle('on', s.id === 'tab-' + t));
  redrawVisible();
  App.emit('tab', t);
}
App.showTab = showTab;

// ---- timeline --------------------------------------------------------------------------------------
const slider = $('date-slider');
slider.min = R0; slider.max = R1; slider.value = App.day;
slider.addEventListener('input', () => { stopPlay(); App.setDate(+slider.value, 'slider'); });
$('btn-today').onclick = () => { stopPlay(); App.setDate(TODAY, 'today'); };
$('btn-start').onclick = () => { stopPlay(); App.setDate(R0, 'start'); };
$('btn-end').onclick = () => { stopPlay(); App.setDate(R1, 'end'); };
if (CUR) {
  const ps = $('prog-select'); ps.style.display = '';
  ps.onchange = () => { App.prog = ps.value; App.emit('programme'); App.emit('date', 'programme'); };
}
let playing = false, acc = 0, last = 0;
function stopPlay() { playing = false; $('play').classList.remove('on'); $('play').innerHTML = ICON_PLAY; }
$('play').onclick = () => {
  if (playing) return stopPlay();
  if (App.day >= R1) App.setDate(R0, 'play');
  playing = true; acc = App.day; last = performance.now();
  $('play').classList.add('on'); $('play').innerHTML = ICON_PAUSE;
  requestAnimationFrame(stepPlay);
};
function stepPlay(now) {
  if (!playing) return;
  const dt = Math.min(0.1, (now - last) / 1000); last = now;
  acc += dt * (+$('speed').value);
  if (acc >= R1) { App.setDate(R1, 'play'); stopPlay(); return; }
  App.setDate(Math.floor(acc), 'play');
  requestAnimationFrame(stepPlay);
}
const ICON_PLAY = '<svg width="12" height="12" viewBox="0 0 12 12"><path d="M2 1l9 5-9 5z" fill="currentColor"/></svg>';
const ICON_PAUSE = '<svg width="12" height="12" viewBox="0 0 12 12"><path d="M2 1h3v10H2zM7 1h3v10H7z" fill="currentColor"/></svg>';
$('play').innerHTML = ICON_PLAY;

function updateTimeline() {
  const d = App.day; slider.value = d;
  $('date-label').textContent = fdate(d, true);
  const P = App.P(), s0 = Math.min(...App.block().activities.map(a => F.dnum(a.start)));
  const wk = Math.floor((d - s0) / 7) + 1, tot = Math.ceil((F.dnum(App.block().completion) - s0 + 1) / 7);
  $('date-sub').textContent = (d < s0 ? 'before start' : d > F.dnum(App.block().completion) ? 'after completion' : `week ${wk} of ${tot}`) + (d === TODAY ? ' · today' : '');
  const base = F.spendAt(BASE, d);
  $('tl-spend').innerHTML = `<span class="sub">Planned spend to date</span><b>${usd(base)}</b>`;
}

// ---- building side panel ------------------------------------------------------------------------
function buildLayers() {
  const box = $('trade-list');
  box.innerHTML = CFG.trades.map(t => `<label class="sw-row"><input type="checkbox" data-trade="${esc(t.key)}" checked>
    <span class="swatch" style="background:${esc(t.colour)}"></span><span class="lbl">${esc(t.label)}</span><span class="cnt">${t.count}</span></label>`).join('');
  box.querySelectorAll('input').forEach(cb => cb.onchange = () => { App.layers.trade[cb.dataset.trade] = cb.checked; App.emit('layers'); });
  $('tg-facade').onchange = ev => { App.layers.facade = ev.target.checked; App.emit('layers'); };
  $('tg-ghosts').onchange = ev => { App.layers.ghosts = ev.target.checked; App.emit('layers'); };
  $('tg-xray').onchange = ev => { App.layers.xray = ev.target.checked; App.emit('layers'); };
  $('btn-mep').onclick = () => {
    $('tg-facade').checked = false; App.layers.facade = false; $('tg-xray').checked = true; App.layers.xray = true;
    box.querySelectorAll('input').forEach(cb => { const on = cb.dataset.trade.startsWith('mep') || cb.dataset.trade === 'structure'; cb.checked = on; App.layers.trade[cb.dataset.trade] = on; });
    App.emit('layers');
  };
  $('btn-all').onclick = () => {
    $('tg-facade').checked = true; App.layers.facade = true; $('tg-xray').checked = false; App.layers.xray = false;
    box.querySelectorAll('input').forEach(cb => { cb.checked = true; App.layers.trade[cb.dataset.trade] = true; });
    App.emit('layers');
  };
}
function updateSidePanel() {
  const d = App.day, b = F.spendAt(BASE, d), bt = BASE.total_usd || BASE.cost_lines.reduce((s, c) => s + c.budget_usd, 0);
  let h = `<h4>Planned spend to date (baseline)</h4><div class="big">${usd(b)}</div><div class="sub">${xcg(b)} · ${pct(b / bt)} of ${usd(bt)}</div>
    <div class="bar"><i style="width:${Math.min(100, b / bt * 100).toFixed(2)}%"></i></div>`;
  if (CUR) {
    const c = F.spendAt(CUR, d), ct = CUR.total_usd, dv = c - b;
    h += `<dl class="kv"><dt>Current programme (value done)</dt><dd>${usd(c)}</dd><dt></dt><dd class="sub">${xcg(c)}</dd>
      <dt>Difference vs baseline</dt><dd class="${dv < 0 ? 'bad' : 'ok'}">${dv < 0 ? '−' : '+'}${usd(Math.abs(dv)).slice(4)}</dd>
      <dt>Current forecast total</dt><dd>${usd(ct)}</dd></dl>`;
  }
  const P = App.P();
  const act = Object.values(P.acts).filter(x => x.s <= d && d < x.f).sort((p, q) => p.f - q.f);
  h += `<h4>Activities in progress (${act.length}) · ${App.prog}</h4><ul class="act-list">` + (act.length ? act.map(x => {
    const fr = F.fraction(x.s, x.f, d);
    return `<li data-act="${esc(x.a.id)}"><div class="t">${x.a.critical ? '<span class="crit-dot" title="critical"></span>' : ''}<span class="id">${esc(x.a.id)}</span><span class="nm">${esc(x.a.name)}</span><span class="pct">${(fr * 100).toFixed(0)}%</span></div>
      <div class="bar" style="margin:4px 0 0"><i style="width:${(fr * 100).toFixed(1)}%;background:${x.a.critical ? 'var(--crit)' : 'var(--accent)'}"></i></div>
      <div class="pct">finish ${fdate(x.f)}</div></li>`;
  }).join('') : '<li class="sub" style="cursor:default">None on this date</li>') + '</ul>';
  const st = App.drawn.stats;
  if (st) h += `<div class="sub" style="margin-top:8px">${st.done} complete · ${st.active} in progress · ${st.todo} not started${st.hidden ? ' · ' + st.hidden + ' temp. off site' : ''}</div>`;
  $('spend-panel').innerHTML = h;
  $('spend-panel').querySelectorAll('li[data-act]').forEach(li => li.onclick = () => App.select({type: 'activity', id: li.dataset.act}));
}

// ---- selection details ------------------------------------------------------------------------------
function stateTag(st, fr) {
  return st === 'done' ? '<span class="tag done">complete</span>' : st === 'active' ? `<span class="tag act">in progress${fr != null ? ' ' + (fr * 100).toFixed(0) + '%' : ''}</span>`
    : st === 'hidden' ? '<span class="tag">not on site</span>' : '<span class="tag">not started</span>';
}
function actBlock(id, label) {
  const P = App.P(), x = P.acts[id]; if (!x) return `<div class="sub">${label}: ${esc(id)} (not in programme)</div>`;
  const a = x.a, d = App.day, fr = F.fraction(x.s, x.f, d);
  let base = '';
  if (CUR && App.prog === 'current') {
    const bx = F.prepare(BASE).acts[id];
    if (bx && (bx.s !== x.s || bx.f !== x.f)) base = `<dt>Baseline</dt><dd>${fdate(bx.s)} → ${fdate(bx.f)} <span class="${x.f > bx.f ? 'bad' : 'ok'}">(${x.f - bx.f >= 0 ? '+' : ''}${x.f - bx.f} d)</span></dd>`;
  }
  return `<h4>${label}</h4><div><b>${esc(a.id)}</b> ${esc(a.name)} ${a.critical ? '<span class="tag crit">critical</span>' : ''}</div>
   <dl class="kv"><dt>WBS · trade</dt><dd>${esc(a.wbs || '—')} · ${esc(a.trade || '—')}</dd>
   <dt>Dates</dt><dd>${fdate(x.s)} → ${fdate(x.f)}</dd>${base}
   <dt>Duration · float</dt><dd>${a.duration_d ?? '—'} d · ${a.float_d ?? '—'} d</dd>
   <dt>Complete at date</dt><dd>${(fr * 100).toFixed(1)}%</dd></dl>`;
}
function linesBlock(actId, ownLine) {
  const blk = App.block(), P = App.P(), d = App.day;
  const lines = blk.cost_lines.filter(c => c.id === ownLine || (c.activities || []).some(l => l.id === actId));
  if (!lines.length) return '';
  return '<h4>Cost line(s)</h4><table class="t"><thead><tr><th>Line</th><th class="n">Budget</th><th class="n">Spend to date</th></tr></thead><tbody>' + lines.map(c => {
    const sp = F.lineSpendAt(blk, c.id, d), sh = (c.activities || []).find(l => l.id === actId);
    return `<tr class="click" data-line="${esc(c.id)}"><td><b>${esc(c.id)}</b> ${esc(c.element)}${c.id === ownLine ? ' <span class="tag">element</span>' : ''}${sh ? `<div class="sub">${(sh.share * 100).toFixed(0)}% on ${esc(actId)} = ${usd(c.budget_usd * sh.share)}</div>` : ''}</td>
      <td class="n">${usd(c.budget_usd)}<div class="sub">${xcg(c.budget_usd)}</div></td><td class="n">${usd(sp)}<div class="sub">${pct(c.budget_usd ? sp / c.budget_usd : 0)}</div></td></tr>`;
  }).join('') + '</tbody></table>';
}
function selectionHTML() {
  const s = App.sel; if (!s) return '';
  const P = App.P(), d = App.day;
  if (s.type === 'element') {
    const e = D.elements[s.idx], st = F.elementState(e, P, d), x = e.activity && P.acts[e.activity];
    const src = (D.sources || []).find(q => q.id === e.source);
    const tr = CFG.trades.find(t => t.key === e.trade);
    let h = `<div class="sel-h"><b>${esc(e.name || e.id)}</b><button class="x-btn" data-clear>×</button></div>
      <div style="margin:4px 0 6px"><span class="tag">${esc(e.kind)}</span><span class="tag">${esc(tr ? tr.label : e.trade)}</span>${e.level ? `<span class="tag">${esc(e.level)}</span>` : ''}${stateTag(st, x ? F.fraction(x.s, x.f, d) : null)}</div>
      <dl class="kv"><dt>ID</dt><dd>${esc(e.id)}</dd><dt>Material</dt><dd>${esc(e.material || '—')}</dd>
      <dt>Source</dt><dd>${src ? esc(src.file) + (src.sheet ? ' · ' + esc(src.sheet) : '') : esc(e.source || '—')}</dd></dl>`;
    if (e.activity) h += actBlock(e.activity, 'Activity'); else h += '<div class="sub" style="margin-top:6px">Existing / context — not in the programme.</div>';
    if (e.remove_activity) h += actBlock(e.remove_activity, 'Removed by');
    h += linesBlock(e.activity, e.cost_line);
    return h;
  }
  if (s.type === 'activity') {
    const n = App.selectedElements().length;
    return `<div class="sel-h"><b>Activity ${esc(s.id)}</b><button class="x-btn" data-clear>×</button></div>
      <div class="sub">${n} model element${n === 1 ? '' : 's'} highlighted</div>` + actBlock(s.id, 'Programme') + linesBlock(s.id, null);
  }
  if (s.type === 'cost') {
    const c = App.block().cost_lines.find(q => q.id === s.id); if (!c) return '';
    const sp = F.lineSpendAt(App.block(), c.id, d), n = App.selectedElements().length;
    return `<div class="sel-h"><b>${esc(c.id)} ${esc(c.element)}</b><button class="x-btn" data-clear>×</button></div>
      <div class="sub">${n} model element${n === 1 ? '' : 's'} highlighted</div>
      <dl class="kv" style="margin-top:6px"><dt>Budget</dt><dd>${usd(c.budget_usd)}</dd><dt></dt><dd class="sub">${xcg(c.budget_usd)}</dd>
      <dt>Spend to date</dt><dd>${usd(sp)} (${pct(c.budget_usd ? sp / c.budget_usd : 0)})</dd>
      <dt>Activities</dt><dd>${(c.activities || []).map(l => `<span class="link" data-act="${esc(l.id)}">${esc(l.id)}</span> ${(l.share * 100).toFixed(0)}%`).join(', ')}</dd>
      <dt>Sheets</dt><dd>${esc((c.sheets || []).join(', ') || '—')}</dd></dl>`;
  }
  return '';
}
function renderSelection() {
  const h = selectionHTML();
  for (const id of ['sel-card', 'gantt-detail']) {
    const el = $(id); el.innerHTML = h; el.style.display = h ? 'block' : 'none';
    el.querySelectorAll('[data-clear]').forEach(b => b.onclick = () => App.select(null));
    el.querySelectorAll('tr[data-line]').forEach(r => r.onclick = () => App.select({type: 'cost', id: r.dataset.line}));
    el.querySelectorAll('.link[data-act]').forEach(r => r.onclick = () => App.select({type: 'activity', id: r.dataset.act}));
  }
  if (h && App.tab === 'building') $('sel-card').scrollIntoView({block: 'nearest'});
}

// ---- canvas helpers ---------------------------------------------------------------------------------
function fitCanvas(cv, cssH) {
  const dpr = Math.min(window.devicePixelRatio || 1, 2), w = cv.parentElement.clientWidth - (cv.dataset.pad ? +cv.dataset.pad : 0);
  const h = cssH || cv.clientHeight || 300;
  cv.style.width = w + 'px'; cv.style.height = h + 'px';
  if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(h * dpr)) { cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr); }
  const g = cv.getContext('2d'); g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, w, h);
  return [g, w, h];
}
function niceStep(max, n) { const raw = max / n, p = Math.pow(10, Math.floor(Math.log10(raw))), m = raw / p; return (m < 1.5 ? 1 : m < 3 ? 2 : m < 7 ? 5 : 10) * p; }
function monthStarts(a, b) {
  const out = []; let t = new Date(a * 86400000); t = new Date(Date.UTC(t.getUTCFullYear(), t.getUTCMonth(), 1));
  while (t.getTime() / 86400000 <= b) { out.push(Math.round(t.getTime() / 86400000)); t = new Date(Date.UTC(t.getUTCFullYear(), t.getUTCMonth() + 1, 1)); }
  return out;
}
const C = {ink: '#E8E6E1', muted: '#9C998F', faint: '#6F6C66', line: '#34373D', grid: '#2A2D32', accent: '#D6A24C', crit: '#E5484D', base: '#8A877F', ok: '#62A86E'};
// S-curves: series [{label, block, colour, dash}] sampled from the spend function, month-end dots = cashflow rows.
function drawSCurve(cv, series, opts = {}) {
  const [g, W, H] = fitCanvas(cv, opts.h || 300);
  const L = 64, Rm = 16, T = 14, B = 28, x = d => L + (d - R0) / (R1 - R0) * (W - L - Rm);
  const ymax = Math.max(...series.map(s => s.block.total_usd || F.spendAt(s.block, R1))) * 1.08 || 1;
  const y = v => H - B - v / ymax * (H - T - B);
  g.font = '11px -apple-system,Segoe UI,sans-serif'; g.textBaseline = 'middle';
  const st = niceStep(ymax, 5);
  for (let v = 0; v <= ymax; v += st) { g.strokeStyle = C.grid; g.beginPath(); g.moveTo(L, y(v)); g.lineTo(W - Rm, y(v)); g.stroke(); g.fillStyle = C.muted; g.textAlign = 'right'; g.fillText(comp(v), L - 8, y(v)); }
  g.textAlign = 'center';
  const ms = monthStarts(R0, R1), every = Math.ceil(ms.length / Math.max(1, (W - L) / 56));
  ms.forEach((m, i) => { g.strokeStyle = C.grid; g.beginPath(); g.moveTo(x(m), T); g.lineTo(x(m), H - B); g.stroke(); if (i % every === 0) { const t = new Date(m * 86400000); g.fillStyle = C.muted; g.fillText(MON[t.getUTCMonth()] + ' ' + String(t.getUTCFullYear()).slice(2), x(m + 14), H - B + 14); } });
  if (opts.bars) {  // monthly spend bars of the first series
    const cf = series[0].block.cashflow || [], bmax = Math.max(...cf.map(r => r.spend_usd), 1);
    cf.forEach(r => { const a = F.dnum(r.month + '-01'), b = F.monthEnd(r.month), h = r.spend_usd / bmax * (H - T - B) * 0.35;
      g.fillStyle = 'rgba(214,162,76,.16)'; g.fillRect(x(a) + 2, H - B - h, x(b) - x(a) - 4, h); });
  }
  const step = Math.max(1, Math.floor((R1 - R0) / 500));
  series.forEach(s => {
    g.strokeStyle = s.colour; g.lineWidth = s.width || 2; g.setLineDash(s.dash || []); g.beginPath();
    for (let d = R0; d <= R1; d += step) { const v = F.spendAt(s.block, d); d === R0 ? g.moveTo(x(d), y(v)) : g.lineTo(x(d), y(v)); }
    g.stroke(); g.setLineDash([]); g.lineWidth = 1;
    (s.block.cashflow || []).forEach(r => { const d = F.monthEnd(r.month); g.fillStyle = s.colour; g.beginPath(); g.arc(x(d), y(r.cum_usd), 2.6, 0, 7); g.fill(); });
  });
  // today + date line
  g.strokeStyle = C.faint; g.setLineDash([3, 4]); g.beginPath(); g.moveTo(x(TODAY), T); g.lineTo(x(TODAY), H - B); g.stroke(); g.setLineDash([]);
  const dx = x(App.day); g.strokeStyle = C.accent; g.lineWidth = 1.5; g.beginPath(); g.moveTo(dx, T); g.lineTo(dx, H - B); g.stroke(); g.lineWidth = 1;
  const used = [];
  series.map(s => [s, F.spendAt(s.block, App.day)]).sort((p, q) => q[1] - p[1]).forEach(([s, v]) => { g.fillStyle = s.colour; g.beginPath(); g.arc(dx, y(v), 4, 0, 7); g.fill();
    const lbl = s.label + ' ' + comp(v); g.font = '600 11px -apple-system,Segoe UI,sans-serif'; const tw = g.measureText(lbl).width + 10;
    let ly = Math.max(T + 8, y(v) - 12); while (used.some(u => Math.abs(u - ly) < 18)) ly += 18; used.push(ly);
    const lx = dx + 8 + tw > W - Rm ? dx - 8 - tw : dx + 8;
    g.fillStyle = 'rgba(20,21,24,.88)'; g.fillRect(lx, ly - 8, tw, 16); g.fillStyle = s.colour; g.textAlign = 'left'; g.fillText(lbl, lx + 5, ly); });
  cv.onclick = ev => { const r = cv.getBoundingClientRect(), px = ev.clientX - r.left; App.setDate(R0 + (px - L) / (W - L - Rm) * (R1 - R0), 'chart'); };
  App.drawn.charts = App.day;
}
// monthly bars (+ optional cumulative line) for draws / income
function drawMonthly(cv, sets, line) {
  const [g, W, H] = fitCanvas(cv, 260);
  const L = 64, Rm = 16, T = 14, B = 28, x = d => L + (d - R0b) / (R1b - R0b) * (W - L - Rm);
  const months = [...new Set(sets.flatMap(s => s.rows.map(r => r.month)))].sort();
  const R0b = Math.min(R0, F.dnum(months[0] + '-01')), R1b = Math.max(R1, F.monthEnd(months[months.length - 1]));
  const bmax = Math.max(...sets.flatMap(s => s.rows.map(r => r.amount_usd)), 1) * 1.1;
  const lmax = line ? Math.max(...line.rows.map(r => r.cum_usd), 1) * 1.08 : 1;
  const y = v => H - B - v / bmax * (H - T - B), yl = v => H - B - v / lmax * (H - T - B);
  g.font = '11px -apple-system,Segoe UI,sans-serif'; g.textBaseline = 'middle';
  const st = niceStep(bmax, 4);
  for (let v = 0; v <= bmax; v += st) { g.strokeStyle = C.grid; g.beginPath(); g.moveTo(L, y(v)); g.lineTo(W - Rm, y(v)); g.stroke(); g.fillStyle = C.muted; g.textAlign = 'right'; g.fillText(comp(v), L - 8, y(v)); }
  g.textAlign = 'center';
  const ms = monthStarts(R0b, R1b), every = Math.ceil(ms.length / Math.max(1, (W - L) / 56));
  ms.forEach((m, i) => { if (i % every === 0) { const t = new Date(m * 86400000); g.fillStyle = C.muted; g.fillText(MON[t.getUTCMonth()] + ' ' + String(t.getUTCFullYear()).slice(2), x(m + 14), H - B + 14); } });
  const n = sets.length;
  sets.forEach((s, k) => s.rows.forEach(r => { const a = F.dnum(r.month + '-01'), b = F.monthEnd(r.month), w = (x(b) - x(a) - 4) / n;
    g.fillStyle = s.colour; g.fillRect(x(a) + 2 + k * w, y(r.amount_usd), w - 1, H - B - y(r.amount_usd)); }));
  if (line) { g.strokeStyle = line.colour; g.lineWidth = 2; g.beginPath(); line.rows.forEach((r, i) => { const d = F.monthEnd(r.month); i ? g.lineTo(x(d), yl(r.cum_usd)) : g.moveTo(x(d), yl(r.cum_usd)); }); g.stroke(); g.lineWidth = 1;
    g.textAlign = 'right'; g.fillStyle = line.colour; g.fillText('cum ' + comp(lmax / 1.08), W - Rm, T + 4); }
  const dx = x(App.day); g.strokeStyle = C.accent; g.lineWidth = 1.5; g.beginPath(); g.moveTo(dx, T); g.lineTo(dx, H - B); g.stroke(); g.lineWidth = 1;
  cv.onclick = ev => { const r = cv.getBoundingClientRect(); App.setDate(R0b + (ev.clientX - r.left - L) / (W - L - Rm) * (R1b - R0b), 'chart'); };
}

// ---- Gantt ---------------------------------------------------------------------------------------------
const G = {rows: [], rowH: 26, head: 44, left: 310};
(function () {
  const main = CUR || BASE, bmap = CUR ? F.prepare(BASE).acts : {};
  G.rows = main.activities.slice().sort((a, b) => natural(a.wbs || a.id, b.wbs || b.id)).map(a => ({a, b: CUR ? (bmap[a.id] || null) : null}));
  if (CUR) BASE.activities.forEach(a => { if (!CUR.activities.some(c => c.id === a.id)) G.rows.push({a: null, b: bmap[a.id]}); });
})();
function drawGantt() {
  const cv = $('gantt'), wrap = $('gantt-wrap'), H = G.head + G.rows.length * G.rowH + 8;
  const W = Math.max(wrap.clientWidth - 2, 720);
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  cv.style.width = W + 'px'; cv.style.height = H + 'px'; cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr);
  const g = cv.getContext('2d'); g.setTransform(dpr, 0, 0, dpr, 0, 0);
  G.W = W; const L = G.left, Rm = 14, x = d => L + (d - R0) / (R1 - R0) * (W - L - Rm); G.x = x;
  g.fillStyle = '#1F2125'; g.fillRect(0, 0, W, H);
  g.font = '11px -apple-system,Segoe UI,sans-serif'; g.textBaseline = 'middle';
  const ms = monthStarts(R0, R1);
  g.fillStyle = '#1B1C20'; g.fillRect(0, 0, W, G.head);
  ms.forEach((m, i) => { const t = new Date(m * 86400000), nx = i + 1 < ms.length ? ms[i + 1] : R1;
    g.strokeStyle = C.line; g.beginPath(); g.moveTo(x(m), 0); g.lineTo(x(m), H); g.stroke();
    g.fillStyle = C.ink; g.textAlign = 'left'; if (x(nx) - x(m) > 30) g.fillText(MON[t.getUTCMonth()] + ' ' + t.getUTCFullYear(), x(m) + 5, 14);
    for (let w = m; w < nx; w += 7) { g.strokeStyle = '#2A2D32'; g.beginPath(); g.moveTo(x(w), 26); g.lineTo(x(w), G.head); g.stroke(); } });
  g.fillStyle = C.muted; g.textAlign = 'left'; g.fillText('WBS', 10, 34); g.fillText('Activity', 58, 34); g.textAlign = 'right'; g.fillText('Float', L - 10, 34);
  const P = App.P(), d = App.day, selSet = new Set();
  if (App.sel && App.sel.type === 'activity') selSet.add(App.sel.id);
  if (App.sel && App.sel.type === 'element') { const e = D.elements[App.sel.idx]; selSet.add(e.activity); if (e.remove_activity) selSet.add(e.remove_activity); }
  if (App.sel && App.sel.type === 'cost') { (App.P().byLine[App.sel.id] || []).forEach(l => selSet.add(l.act.a.id)); }
  G.rows.forEach((r, i) => {
    const y0 = G.head + i * G.rowH, a = r.a || r.b.a, id = a.id;
    if (selSet.has(id)) { g.fillStyle = 'rgba(214,162,76,.14)'; g.fillRect(0, y0, W, G.rowH); }
    else if (i % 2) { g.fillStyle = 'rgba(255,255,255,.018)'; g.fillRect(0, y0, W, G.rowH); }
    if (i === G.hover) { g.fillStyle = 'rgba(255,255,255,.04)'; g.fillRect(0, y0, W, G.rowH); }
    g.fillStyle = C.faint; g.textAlign = 'left'; g.fillText(a.wbs || '', 10, y0 + G.rowH / 2);
    g.fillStyle = a.critical ? '#F3A6A8' : C.ink;
    let nm = id + '  ' + a.name; while (g.measureText(nm).width > L - 108 && nm.length > 4) nm = nm.slice(0, -2);
    if (nm !== id + '  ' + a.name) nm += '…';
    g.fillText(nm, 58, y0 + G.rowH / 2);
    g.fillStyle = a.float_d === 0 ? '#F3A6A8' : C.muted; g.textAlign = 'right'; g.fillText((a.float_d ?? '') + (a.float_d != null ? ' d' : ''), L - 10, y0 + G.rowH / 2);
    // baseline bar (grey, under)
    if (r.b) { const bs = r.b.s, bf = r.b.f; g.fillStyle = '#5B5E64';
      if (bf === bs && (r.b.a.duration_d === 0)) { diamond(g, x(bs), y0 + G.rowH - 6, 4, '#5B5E64'); } else g.fillRect(x(bs), y0 + G.rowH - 8, Math.max(2, x(bf + 1) - x(bs)), 4); }
    if (r.a) {
      const xa = P.acts[id] || F.prepare(CUR || BASE).acts[id], s = xa.s, f = xa.f, top = y0 + 5, h = r.b ? G.rowH - 15 : G.rowH - 10;
      const col = a.critical ? C.crit : '#8D877C', fill = a.critical ? '#F28B8E' : '#D8CFBD';
      if (a.duration_d === 0 && s === f) diamond(g, x(s), top + h / 2, 6, col);
      else { const w = Math.max(2, x(f + 1) - x(s)); g.fillStyle = col; roundRect(g, x(s), top, w, h, 3); g.fill();
        const fr = F.fraction(s, f, d); if (fr > 0) { g.fillStyle = fill; roundRect(g, x(s), top, w * fr, h, 3); g.fill(); }
        if (selSet.has(id)) { g.strokeStyle = C.accent; g.lineWidth = 2; roundRect(g, x(s) - 1, top - 1, w + 2, h + 2, 4); g.stroke(); g.lineWidth = 1; } }
      r.bar = [x(s), x(f + 1), top, top + h];
    }
  });
  // today + date lines
  g.strokeStyle = '#8A877F'; g.setLineDash([3, 4]); g.beginPath(); g.moveTo(x(TODAY), 26); g.lineTo(x(TODAY), H); g.stroke(); g.setLineDash([]);
  g.fillStyle = '#8A877F'; g.textAlign = 'center'; g.fillText('today', x(TODAY), 34);
  const dx = x(d); g.strokeStyle = C.accent; g.lineWidth = 2; g.beginPath(); g.moveTo(dx, 22); g.lineTo(dx, H); g.stroke(); g.lineWidth = 1;
  const lbl = fdate(d); g.font = '600 11px -apple-system,Segoe UI,sans-serif'; const tw = g.measureText(lbl).width + 12;
  g.fillStyle = C.accent; roundRect(g, Math.min(Math.max(dx - tw / 2, L), W - tw - 2), 18, tw, 16, 3); g.fill(); g.fillStyle = '#1A1A1A'; g.fillText(lbl, Math.min(Math.max(dx, L + tw / 2), W - tw / 2 - 2), 26);
  App.drawn.gantt = d;
}
function roundRect(g, x, y, w, h, r) { r = Math.min(r, w / 2, h / 2); g.beginPath(); g.moveTo(x + r, y); g.arcTo(x + w, y, x + w, y + h, r); g.arcTo(x + w, y + h, x, y + h, r); g.arcTo(x, y + h, x, y, r); g.arcTo(x, y, x + w, y, r); g.closePath(); }
function diamond(g, x, y, r, col) { g.fillStyle = col; g.beginPath(); g.moveTo(x, y - r); g.lineTo(x + r, y); g.lineTo(x, y + r); g.lineTo(x - r, y); g.closePath(); g.fill(); }
(function ganttEvents() {
  const cv = $('gantt'), tip = $('gantt-tip'); let drag = false;
  const rowAt = ev => { const r = cv.getBoundingClientRect(), py = ev.clientY - r.top, px = ev.clientX - r.left; return [Math.floor((py - G.head) / G.rowH), px, py]; };
  const dayAt = px => R0 + (px - G.left) / (G.W - G.left - 14) * (R1 - R0);
  cv.addEventListener('mousedown', ev => { const [i, px, py] = rowAt(ev); const row = G.rows[i];
    if (px < G.left && row) { App.select({type: 'activity', id: (row.a || row.b.a).id}); return; }
    if (row && row.bar && px >= row.bar[0] - 3 && px <= row.bar[1] + 3 && py >= row.bar[2] - 2 && py <= row.bar[3] + 2) { App.select({type: 'activity', id: row.a.id}); return; }
    if (px >= G.left) { drag = true; stopPlay(); App.setDate(dayAt(px), 'gantt'); } });
  addEventListener('mouseup', () => { drag = false; });
  cv.addEventListener('mousemove', ev => { const [i, px] = rowAt(ev);
    if (drag) { App.setDate(dayAt(px), 'gantt'); return; }
    if (i !== G.hover) { G.hover = i; drawGantt(); }
    const row = G.rows[i];
    if (!row) { tip.style.display = 'none'; return; }
    const a = row.a || row.b.a, cx = row.a ? (App.P().acts[a.id] || F.prepare(CUR || BASE).acts[a.id]) : row.b;
    let h = `<b>${esc(a.id)} ${esc(a.name)}</b><br>${fdate(cx.s)} → ${fdate(cx.f)} · ${a.duration_d ?? '—'} d · float ${a.float_d ?? '—'} d${a.critical ? ' · <span class="bad">critical</span>' : ''}`;
    if (row.b && row.a) h += `<br><span class="sub">baseline ${fdate(row.b.s)} → ${fdate(row.b.f)} (${cx.f - row.b.f >= 0 ? '+' : ''}${cx.f - row.b.f} d)</span>`;
    if (a.preds && a.preds.length) h += `<br><span class="sub">after ${esc(a.preds.join(', '))}</span>`;
    tip.innerHTML = h; tip.style.display = 'block'; tip.style.left = Math.min(ev.clientX + 14, innerWidth - 350) + 'px'; tip.style.top = (ev.clientY + 14) + 'px'; });
  cv.addEventListener('mouseleave', () => { tip.style.display = 'none'; G.hover = -1; drawGantt(); });
})();

// ---- Cost plan tab --------------------------------------------------------------------------------
function costTab() {
  const blk = App.block(), d = App.day, P = App.P();
  const bl = CUR ? Object.fromEntries(BASE.cost_lines.map(c => [c.id, c])) : null;
  const tot = blk.cost_lines.reduce((s, c) => s + c.budget_usd, 0), sp = F.spendAt(blk, d);
  $('cost-cards').innerHTML = [
    ['Budget (' + App.prog + ')', usd(tot), xcg(tot)],
    ['Spend to date', usd(sp), xcg(sp) + ' · ' + fdate(d)],
    ['Complete by value', pct(tot ? sp / tot : 0), usd(tot - sp) + ' to go'],
    CUR ? ['Baseline budget', usd(BASE.total_usd), (CUR.total_usd - BASE.total_usd >= 0 ? '+' : '−') + usd(Math.abs(CUR.total_usd - BASE.total_usd)).slice(4) + ' current vs baseline'] : ['Cost lines', String(blk.cost_lines.length), 'elements ' + D.elements.length],
  ].map(([k, v, s]) => `<div class="card"><div class="k">${esc(k)}</div><div class="v">${v}</div><div class="s">${s}</div></div>`).join('');
  const sel = App.sel && App.sel.type === 'cost' ? App.sel.id : null;
  let rows = blk.cost_lines.map(c => {
    const s = F.lineSpendAt(blk, c.id, d), f = c.budget_usd ? s / c.budget_usd : 0, b0 = bl && bl[c.id];
    return `<tr class="click${sel === c.id ? ' sel' : ''}" data-line="${esc(c.id)}"><td><b>${esc(c.id)}</b></td><td>${esc(c.element)}</td><td>${esc(c.trade || '')}</td>
      ${CUR ? `<td class="n">${b0 ? usd(b0.budget_usd) : '—'}</td>` : ''}
      <td class="n">${usd(c.budget_usd)}<div class="sub">${xcg(c.budget_usd)}</div></td>
      <td class="n">${usd(s)}<div class="sub">${xcg(s)}</div></td>
      <td class="n"><span class="mini"><i style="width:${(f * 100).toFixed(1)}%"></i></span>${pct(f)}</td>
      <td class="sub">${(c.activities || []).map(l => esc(l.id) + ' ' + (l.share * 100).toFixed(0) + '%').join(', ')}</td></tr>`;
  }).join('');
  $('cost-table').innerHTML = `<thead><tr><th>Line</th><th>Element</th><th>Trade</th>${CUR ? '<th class="n">Baseline budget</th>' : ''}<th class="n">Budget</th><th class="n">Spend to date</th><th class="n">%</th><th>Activities (share)</th></tr></thead>
    <tbody>${rows}</tbody><tfoot><tr><td></td><td>Total</td><td></td>${CUR ? `<td class="n">${usd(BASE.total_usd)}</td>` : ''}<td class="n">${usd(tot)}<div class="sub">${xcg(tot)}</div></td><td class="n">${usd(sp)}<div class="sub">${xcg(sp)}</div></td><td class="n">${pct(tot ? sp / tot : 0)}</td><td></td></tr></tfoot>`;
  $('cost-table').querySelectorAll('tr[data-line]').forEach(r => r.onclick = () => App.select({type: 'cost', id: r.dataset.line}));
  drawSCurve($('cost-chart'), [{label: App.prog === 'current' ? 'Current' : 'Baseline', block: blk, colour: C.accent}], {bars: true});
}

// ---- Baseline tab -------------------------------------------------------------------------------------
function baselineTab() {
  if (!CUR) return;
  const d = App.day, b = F.spendAt(BASE, d), c = F.spendAt(CUR, d);
  const bc = F.dnum(BASE.completion), cc = F.dnum(CUR.completion), dd = cc - bc, dt = CUR.total_usd - BASE.total_usd;
  const card = (k, v, s, cls) => `<div class="card"><div class="k">${k}</div><div class="v">${v}</div><div class="s ${cls || ''}">${s}</div></div>`;
  $('bl-cards').innerHTML = card('Completion', fdate(cc), `${dd >= 0 ? '+' : ''}${dd} days vs baseline ${fdate(bc)}`, dd > 0 ? 'd-up' : 'd-dn')
    + card('Total cost', usd(CUR.total_usd), `${dt >= 0 ? '+' : '−'}${usd(Math.abs(dt)).slice(4)} vs baseline (${pct(dt / BASE.total_usd)})`, dt > 0 ? 'd-up' : 'd-dn')
    + card('Value done at date', usd(c), `planned ${usd(b)} · ${c - b >= 0 ? '+' : '−'}${usd(Math.abs(c - b)).slice(4)}`, c < b ? 'd-up' : 'd-dn')
    + card('Complete by value', pct(c / CUR.total_usd), `planned ${pct(b / BASE.total_usd)}`);
  drawSCurve($('bl-chart'), [{label: 'Baseline', block: BASE, colour: C.base, dash: [6, 4]}, {label: 'Current', block: CUR, colour: C.accent}]);
  const bcrit = new Set(BASE.activities.filter(a => a.critical).map(a => a.id)), ccrit = new Set(CUR.activities.filter(a => a.critical).map(a => a.id));
  const name = id => (CUR.activities.find(a => a.id === id) || BASE.activities.find(a => a.id === id) || {}).name || '';
  const now = [...ccrit].filter(i => !bcrit.has(i)), gone = [...bcrit].filter(i => !ccrit.has(i));
  const cpm = [['Completion', fdate(bc), fdate(cc), `${dd >= 0 ? '+' : ''}${dd} d`],
    ['Total cost', usd(BASE.total_usd) + `<div class="sub">${xcg(BASE.total_usd)}</div>`, usd(CUR.total_usd) + `<div class="sub">${xcg(CUR.total_usd)}</div>`, (dt >= 0 ? '+' : '−') + usd(Math.abs(dt)).slice(4)],
    ['Value done at ' + fdate(d), usd(b) + `<div class="sub">${xcg(b)}</div>`, usd(c) + `<div class="sub">${xcg(c)}</div>`, (c - b >= 0 ? '+' : '−') + usd(Math.abs(c - b)).slice(4)],
    ['Complete by value at date', pct(b / BASE.total_usd), pct(c / CUR.total_usd), ((c / CUR.total_usd - b / BASE.total_usd) * 100).toFixed(1) + ' pts'],
    ['Critical activities', String(bcrit.size), String(ccrit.size), `${now.length} new · ${gone.length} off`]];
  $('bl-table').innerHTML = '<thead><tr><th>Measure</th><th class="n">Baseline</th><th class="n">Current</th><th class="n">Change</th></tr></thead><tbody>'
    + cpm.map(r => `<tr><td>${r[0]}</td><td class="n">${r[1]}</td><td class="n">${r[2]}</td><td class="n">${r[3]}</td></tr>`).join('') + '</tbody>';
  $('bl-crit').innerHTML = (now.length || gone.length ? '' : '<div class="sub">Critical path unchanged.</div>')
    + (now.length ? '<div><b class="bad">Now critical</b><ul class="plain">' + now.map(i => `<li><span class="link" data-act="${esc(i)}">${esc(i)}</span> ${esc(name(i))}</li>`).join('') + '</ul></div>' : '')
    + (gone.length ? '<div style="margin-top:8px"><b class="ok">No longer critical</b><ul class="plain">' + gone.map(i => `<li><span class="link" data-act="${esc(i)}">${esc(i)}</span> ${esc(name(i))}</li>`).join('') + '</ul></div>' : '');
  const bm = F.prepare(BASE).acts, cm = F.prepare(CUR).acts;
  const moved = Object.keys(cm).filter(i => bm[i] && (bm[i].s !== cm[i].s || bm[i].f !== cm[i].f)).sort(natural);
  $('bl-moves').innerHTML = '<thead><tr><th>Activity</th><th class="n">Baseline finish</th><th class="n">Current finish</th><th class="n">Δ finish</th><th class="n">Float now</th></tr></thead><tbody>'
    + (moved.length ? moved.map(i => { const df = cm[i].f - bm[i].f; return `<tr class="click" data-act="${esc(i)}"><td><b>${esc(i)}</b> ${esc(cm[i].a.name)}</td><td class="n">${fdate(bm[i].f)}</td><td class="n">${fdate(cm[i].f)}</td><td class="n ${df > 0 ? 'bad' : 'ok'}">${df >= 0 ? '+' : ''}${df} d</td><td class="n">${cm[i].a.float_d ?? '—'} d</td></tr>`; }).join('') : '<tr><td colspan="5" class="sub">No activity dates changed.</td></tr>') + '</tbody>';
  document.querySelectorAll('#tab-baseline [data-act]').forEach(el => el.onclick = () => App.select({type: 'activity', id: el.dataset.act}));
}

// ---- Developer tab ----------------------------------------------------------------------------------
function developerTab() {
  if (!DEV) return;
  const two = v => v == null ? '—' : `${usd(v)}<div class="s">${xcg(v)}</div>`;
  const inc = (DEV.income || []).reduce((s, r) => s + r.amount_usd, 0);
  const card = (k, v, s) => `<div class="card"><div class="k">${k}</div><div class="v">${v}</div>${s ? `<div class="s">${s}</div>` : ''}</div>`;
  $('dev-cards').innerHTML = card('Total development cost', usd(DEV.tdc_usd), xcg(DEV.tdc_usd))
    + card('Cost to complete', usd(DEV.cost_to_complete_usd), xcg(DEV.cost_to_complete_usd))
    + (inc ? card('Income (as given)', usd(inc), xcg(inc)) : '')
    + card('Profit', usd(DEV.profit_usd), xcg(DEV.profit_usd))
    + card('Margin', DEV.margin_pct == null ? '—' : DEV.margin_pct.toFixed(1) + '%', 'as given in the 5D data')
    + card('IRR (simple)', DEV.irr_pct == null ? '—' : DEV.irr_pct.toFixed(1) + '%', 'as given in the 5D data');
  const parts = [['Land', DEV.land_usd, '#8A5A3B'], ['Hard cost', DEV.hard_usd, '#D6A24C'], ['Soft cost', DEV.soft_usd, '#9DB8B0'], ['Finance', DEV.finance_usd, '#8D877C'], ['Contingency', DEV.contingency_usd, '#C0562F']].filter(p => p[1] != null);
  const tdc = DEV.tdc_usd || parts.reduce((s, p) => s + p[1], 0);
  let acc = 0;
  $('dev-tdc').innerHTML = `<svg viewBox="0 0 1000 34" preserveAspectRatio="none" style="width:100%;height:34px;display:block;border-radius:6px;overflow:hidden">${parts.map(p => { const w = p[1] / tdc * 1000, r = `<rect x="${acc}" y="0" width="${w}" height="34" fill="${p[2]}"><title>${esc(p[0])} ${usd(p[1])}</title></rect>`; acc += w; return r; }).join('')}</svg>
    <table class="t" style="margin-top:10px"><thead><tr><th>Component</th><th class="n">USD</th><th class="n">${ALT}</th><th class="n">Share</th></tr></thead><tbody>
    ${parts.map(p => `<tr><td><span class="swatch" style="display:inline-block;background:${p[2]};margin-right:8px"></span>${esc(p[0])}</td><td class="n">${usd(p[1]).slice(4)}</td><td class="n">${nf0.format(Math.round(p[1] * RATE))}</td><td class="n">${pct(p[1] / tdc)}</td></tr>`).join('')}
    </tbody><tfoot><tr><td>Total development cost</td><td class="n">${usd(tdc).slice(4)}</td><td class="n">${nf0.format(Math.round(tdc * RATE))}</td><td class="n">100%</td></tr></tfoot></table>`;
  const draws = DEV.draws || [], income = DEV.income || [];
  if (draws.length || income.length) drawMonthly($('dev-chart'), [{rows: draws, colour: '#8D877C'}, {rows: income, colour: '#62A86E'}], draws.length ? {rows: draws, colour: C.accent} : null);
  const dToDate = draws.filter(r => F.monthEnd(r.month) <= App.day).reduce((s, r) => s + r.amount_usd, 0);
  $('dev-draw-sum').textContent = `drawn by ${fdate(App.day)}: ${usd(dToDate)} · ${xcg(dToDate)}`;
  $('dev-draws').innerHTML = '<thead><tr><th>Month</th><th class="n">Draw USD</th><th class="n">Draw ' + ALT + '</th><th class="n">Cumulative USD</th></tr></thead><tbody>'
    + draws.map(r => `<tr class="${F.monthEnd(r.month) <= App.day ? '' : 'sub'}"><td>${esc(r.month)}</td><td class="n">${usd(r.amount_usd).slice(4)}</td><td class="n">${nf0.format(Math.round(r.amount_usd * RATE))}</td><td class="n">${usd(r.cum_usd).slice(4)}</td></tr>`).join('') + '</tbody>';
  $('dev-income').innerHTML = '<thead><tr><th>Month</th><th class="n">Income USD</th><th class="n">Income ' + ALT + '</th></tr></thead><tbody>'
    + (income.length ? income.map(r => `<tr><td>${esc(r.month)}</td><td class="n">${usd(r.amount_usd).slice(4)}</td><td class="n">${nf0.format(Math.round(r.amount_usd * RATE))}</td></tr>`).join('') : '<tr><td colspan="3" class="sub">No sales or rental prices given.</td></tr>')
    + `</tbody>${income.length ? `<tfoot><tr><td>Total</td><td class="n">${usd(inc).slice(4)}</td><td class="n">${nf0.format(Math.round(inc * RATE))}</td></tr></tfoot>` : ''}`;
}

// ---- Sources & limits tab ----------------------------------------------------------------------------
function sourcesTab() {
  const src = Object.fromEntries((D.sources || []).map(s => [s.id, s]));
  const st = n => { const t = F.selfTest(n === 'baseline' ? BASE : CUR, CFG.tolerance), py = CFG.selftest[n];
    if (!t) return '';
    const ok = t.matched === t.months && (!py || py.mismatches.length === 0);
    return `<tr><td>${n}</td><td class="n ${ok ? 'ok' : 'bad'}">${t.matched}/${t.months} ${ok ? '✓' : '✗'}</td><td class="n">${t.max_diff_usd.toFixed(4)}</td><td class="n">${py ? py.matched + '/' + py.months : '—'}</td></tr>`; };
  $('src-selftest').innerHTML = '<thead><tr><th>Programme</th><th class="n">Month-ends matched (browser)</th><th class="n">Max diff USD</th><th class="n">Build-time check (Python)</th></tr></thead><tbody>' + st('baseline') + (CUR ? st('current') : '') + '</tbody>';
  $('src-kinds').innerHTML = '<thead><tr><th>Element kind</th><th class="n">Count</th><th>Source(s)</th></tr></thead><tbody>' + Object.entries(CFG.kinds).sort().map(([k, v]) =>
    `<tr><td>${esc(k)}</td><td class="n">${v.count}</td><td>${Object.entries(v.sources).map(([s, n]) => { const q = src[s]; return `<div><b>${esc(s)}</b> ${q ? esc(q.file) + (q.sheet ? ' · ' + esc(q.sheet) : '') + ' <span class="tag">' + esc(q.kind) + '</span>' : '<span class="bad">no source</span>'} <span class="sub">(${n})</span></div>`; }).join('')}</td></tr>`).join('') + '</tbody>';
  $('src-list').innerHTML = '<thead><tr><th>ID</th><th>File</th><th>Kind</th><th>Sheet</th><th>Notes</th></tr></thead><tbody>' + (D.sources || []).map(s => `<tr><td><b>${esc(s.id)}</b></td><td>${esc(s.file)}</td><td>${esc(s.kind)}</td><td>${esc(s.sheet || '')}</td><td class="sub">${esc(s.notes || '')}</td></tr>`).join('') + '</tbody>';
  $('src-assump').innerHTML = (D.assumptions || []).map(a => `<li>${esc(a)}</li>`).join('') || '<li class="sub">None stated in the 5D data.</li>';
  $('src-limits').innerHTML = CFG.limits.map(a => `<li>${esc(a)}</li>`).join('') + (CFG.warnings || []).map(w => `<li class="bad">${esc(w)}</li>`).join('');
  $('src-judge').innerHTML = '<thead><tr><th>ID</th><th>Topic</th><th>Decision</th><th>Source</th></tr></thead><tbody>' + ((D.judgement_log || []).map(j => `<tr><td><b>${esc(j.id)}</b></td><td>${esc(j.topic)}</td><td>${esc(j.decision)}</td><td class="sub">${esc(j.source || '')}</td></tr>`).join('') || '<tr><td colspan="4" class="sub">Empty.</td></tr>') + '</tbody>';
  $('src-exc').innerHTML = '<thead><tr><th>Type</th><th>Ref</th><th class="n">Value</th><th>Proposed mapping</th><th>Status</th></tr></thead><tbody>' + ((D.exceptions || []).map(x => `<tr><td>${esc(String(x.type).replace(/_/g, ' '))}</td><td><b>${esc(x.ref)}</b></td><td class="n">${usd(x.value_usd || 0)}<div class="sub">${xcg(x.value_usd || 0)}</div></td><td>${esc(x.proposed_mapping || '')}</td><td><span class="tag">${esc(x.status || '')}</span></td></tr>`).join('') || '<tr><td colspan="5" class="sub">No exceptions.</td></tr>') + '</tbody>';
}

// ---- wiring ---------------------------------------------------------------------------------------------
function redrawVisible() {
  const t = App.tab;
  if (t === 'programme') drawGantt();
  else if (t === 'cost') costTab();
  else if (t === 'baseline') baselineTab();
  else if (t === 'developer') developerTab();
  else if (t === 'building') updateSidePanel();
  if (t !== 'cost' && t !== 'baseline') App.drawn.charts = App.day;  // no chart on screen: nothing out of sync
}
App.on('date', () => { updateTimeline(); redrawVisible(); renderSelection(); });
App.on('programme', () => { redrawVisible(); renderSelection(); });
App.on('select', () => { renderSelection(); redrawVisible(); });
App.on('stats', () => { if (App.tab === 'building') updateSidePanel(); });
let rz; addEventListener('resize', () => { clearTimeout(rz); rz = setTimeout(redrawVisible, 80); });
buildLayers(); sourcesTab(); updateTimeline(); redrawVisible();
App.selfTest = () => ({baseline: F.selfTest(BASE, CFG.tolerance), current: F.selfTest(CUR, CFG.tolerance), sync: App.syncState()});
setTimeout(() => { if (!App.threeReady) $('offline').style.display = 'block'; }, 9000);
})();
"""

THREE_JS = r"""
const App = window.App, D = App.data, CFG = App.cfg, F = window.FiveD;
let THREE, OrbitControls;
try {
  THREE = await import('three');
  ({OrbitControls} = await import('three/addons/controls/OrbitControls.js'));
} catch (err) { document.getElementById('offline').style.display = 'block'; throw err; }
App.threeReady = true;
const host = document.getElementById('viewport');
const renderer = new THREE.WebGLRenderer({antialias: true, powerPreference: 'high-performance'});
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.PCFSoftShadowMap;
renderer.toneMapping = THREE.ACESFilmicToneMapping; renderer.toneMappingExposure = 1.0;
host.appendChild(renderer.domElement);
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(42, 1, 0.3, 4000);
camera.up.set(0, 0, 1);
const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true; controls.dampingFactor = 0.08; controls.maxPolarAngle = Math.PI * 0.49; controls.screenSpacePanning = true;

// ---- elements ---------------------------------------------------------------------------------------
const E = D.elements, N = E.length;
const bld = new THREE.Box3(), work = new THREE.Box3(), all = new THREE.Box3();
const mn = [], mx = [];
E.forEach((e, i) => {
  const a = new THREE.Vector3(...e.box.min), b = new THREE.Vector3(...e.box.max);
  mn[i] = a; mx[i] = b; all.expandByPoint(a); all.expandByPoint(b);
  if (e.kind !== 'site') { work.expandByPoint(a); work.expandByPoint(b); }
  if (e.kind !== 'site' && e.kind !== 'temp') { bld.expandByPoint(a); bld.expandByPoint(b); }
});
if (bld.isEmpty()) bld.copy(all);
if (work.isEmpty()) work.copy(bld);
const BC = bld.getCenter(new THREE.Vector3()), BS = bld.getSize(new THREE.Vector3());
const R = Math.max(BS.length() / 2, 5);
function colourOf(e) {
  if (e.colour) return e.colour;
  if (e.material === 'mep' || String(e.trade).startsWith('mep:')) { const k = String(e.trade).split(':')[1]; if (CFG.mep_colours[k]) return CFG.mep_colours[k]; }
  return CFG.palette[e.material] || '#C8C2B6';
}
// procedural textures (asphalt / paving / grass / ground)
function srgb(hex) { const c = parseInt(hex.slice(1), 16); return [(c >> 16) & 255, (c >> 8) & 255, c & 255]; }
function noiseTex(hex, amp, kind) {
  const S = 256, cv = document.createElement('canvas'); cv.width = cv.height = S; const g = cv.getContext('2d');
  const img = g.createImageData(S, S), [r, gg, b] = srgb(hex); let seed = 7;
  const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) {
    const lf = Math.sin(x * 0.049 + Math.sin(y * 0.031) * 2) * Math.sin(y * 0.043 + Math.sin(x * 0.027) * 2);
    const n = (rnd() - 0.5) * amp + lf * amp * 0.35, k = (y * S + x) * 4;
    img.data[k] = r + n; img.data[k + 1] = gg + n * (kind === 'grass' ? 1.25 : 1); img.data[k + 2] = b + n * (kind === 'grass' ? 0.6 : 1); img.data[k + 3] = 255;
  }
  g.putImageData(img, 0, 0);
  if (kind === 'paving') { g.strokeStyle = 'rgba(70,64,56,.45)'; g.lineWidth = 2; for (let i = 0; i <= 4; i++) { g.beginPath(); g.moveTo(0, i * 64); g.lineTo(S, i * 64); g.stroke(); for (let j = 0; j < 4; j++) { const o = (i % 2) * 32; g.beginPath(); g.moveTo(j * 64 + o, i * 64); g.lineTo(j * 64 + o, i * 64 + 64); g.stroke(); } } }
  const t = new THREE.CanvasTexture(cv); t.wrapS = t.wrapT = THREE.RepeatWrapping; t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = Math.min(8, renderer.capabilities.getMaxAnisotropy()); return t;
}
const TEX_TILE = {asphalt: 6, paving: 2, grass: 8};
const TEX = {asphalt: noiseTex(CFG.palette.asphalt, 26, 'asphalt'), paving: noiseTex(CFG.palette.paving, 14, 'paving'), grass: noiseTex(CFG.palette.grass, 34, 'grass')};
const MATP = {concrete: {roughness: 0.92}, render: {roughness: 0.82}, steel: {roughness: 0.42, metalness: 0.55}, timber: {roughness: 0.78},
  glass: {roughness: 0.06, metalness: 0.25, transparent: true, opacity: 0.42, depthWrite: false},
  mep: {roughness: 0.45, toneMapped: false}, screen: {roughness: 0.6, metalness: 0.3, transparent: true, opacity: 0.28, depthWrite: false}, asphalt: {roughness: 0.95}, paving: {roughness: 0.9}, grass: {roughness: 1}, tree: {roughness: 0.9}};
const ghostMat = new THREE.MeshBasicMaterial({color: '#F4F1EA', transparent: true, opacity: 0.075, depthWrite: false});
const ACTIVE_EMISSIVE = new THREE.Color('#E0791C');
const unit = new THREE.BoxGeometry(1, 1, 1);
const kindOf = [], groupKey = [];
const M = new Float32Array(N * 16), COL = new Float32Array(N * 3);
const m4 = new THREE.Matrix4(), q0 = new THREE.Quaternion(), v3 = new THREE.Vector3(), s3 = new THREE.Vector3(), col = new THREE.Color();
const groupsByKey = {}; let poolCount = 0;
E.forEach((e, i) => {
  kindOf[i] = e.mesh ? 'mesh' : e.material === 'tree' ? 'tree' : (TEX_TILE[e.material] && !e.colour) ? 'tex' : 'pool';
  v3.addVectors(mn[i], mx[i]).multiplyScalar(0.5); s3.subVectors(mx[i], mn[i]).max(new THREE.Vector3(0.01, 0.01, 0.01));
  m4.compose(v3, q0, s3); M.set(m4.elements, i * 16);
  col.set(colourOf(e)); COL[i * 3] = col.r; COL[i * 3 + 1] = col.g; COL[i * 3 + 2] = col.b;
  // scaffold / edge protection / screens: thin tall temporary steel -> see-through so the build stays visible
  const thin = Math.min(s3.x, s3.y) < 1.0 && s3.z > 0.9 && e.kind === 'temp' && e.material === 'steel';
  if (kindOf[i] === 'pool') { const k = thin ? 'screen' : MATP[e.material] ? e.material : 'concrete'; groupKey[i] = k; groupsByKey[k] = (groupsByKey[k] || 0) + 1; poolCount++; }
});
function makeInst(mat, cap, shadows) {
  const m = new THREE.InstancedMesh(unit, mat, Math.max(cap, 1));
  m.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
  m.instanceColor = new THREE.InstancedBufferAttribute(new Float32Array(Math.max(cap, 1) * 3), 3); m.instanceColor.setUsage(THREE.DynamicDrawUsage);
  m.castShadow = shadows; m.receiveShadow = shadows; m.count = 0; m.userData.ids = new Int32Array(Math.max(cap, 1));
  scene.add(m); return m;
}
const solid = {};
for (const [k, n] of Object.entries(groupsByKey)) solid[k] = makeInst(new THREE.MeshStandardMaterial({color: 0xffffff, ...MATP[k]}), n, k !== 'glass' && k !== 'screen');
const activeMesh = makeInst(new THREE.MeshStandardMaterial({color: 0xffffff, roughness: 0.6, emissive: ACTIVE_EMISSIVE, emissiveIntensity: 0.55}), poolCount, true);
const ghostMesh = makeInst(ghostMat, poolCount, false); ghostMesh.instanceColor = null; ghostMesh.renderOrder = 2;
// individual objects: textured ground surfaces, trees, explicit meshes
const objs = {};
const barkMat = new THREE.MeshStandardMaterial({color: '#6B5139', roughness: 0.95});
function activeVariant(m) { const a = m.clone(); a.emissive = ACTIVE_EMISSIVE.clone(); a.emissiveIntensity = 0.5; return a; }
function addObj(i, meshes) {
  const g = new THREE.Group();
  meshes.forEach(m => { m.userData.idx = i; m.userData.done = m.material; m.userData.active = activeVariant(m.material); m.castShadow = m.receiveShadow = true; g.add(m); });
  g.userData.idx = i; scene.add(g); objs[i] = g;
}
E.forEach((e, i) => {
  const k = kindOf[i]; if (k === 'pool') return;
  const a = mn[i], b = mx[i], c = new THREE.Vector3().addVectors(a, b).multiplyScalar(0.5), s = new THREE.Vector3().subVectors(b, a);
  if (k === 'tex') {
    const geo = new THREE.BoxGeometry(Math.max(s.x, .01), Math.max(s.y, .01), Math.max(s.z, .01)); geo.translate(c.x, c.y, c.z);
    const p = geo.attributes.position, uv = geo.attributes.uv, t = TEX_TILE[e.material];
    for (let j = 0; j < p.count; j++) uv.setXY(j, p.getX(j) / t, p.getY(j) / t);
    addObj(i, [new THREE.Mesh(geo, new THREE.MeshStandardMaterial({map: TEX[e.material], ...MATP[e.material]}))]);
    objs[i].children[0].castShadow = false;
  } else if (k === 'tree') {
    const h = s.z, tr = new THREE.Mesh(new THREE.CylinderGeometry(0.12, 0.2, h * 0.45, 7).rotateX(Math.PI / 2).translate(c.x, c.y, a.z + h * 0.225), barkMat);
    const can = new THREE.Mesh(new THREE.IcosahedronGeometry(1, 1).scale(s.x / 2, s.y / 2, h * 0.34).translate(c.x, c.y, a.z + h * 0.64),
      new THREE.MeshStandardMaterial({color: colourOf(e), roughness: 0.9, flatShading: true}));
    addObj(i, [tr, can]);
  } else {
    const vs = e.mesh.vertices.flat ? e.mesh.vertices.flat() : e.mesh.vertices, fs = e.mesh.faces.flat ? e.mesh.faces.flat() : e.mesh.faces;
    const geo = new THREE.BufferGeometry(); geo.setAttribute('position', new THREE.Float32BufferAttribute(vs, 3)); geo.setIndex(fs); geo.computeVertexNormals();
    const k2 = MATP[e.material] ? e.material : 'concrete';
    addObj(i, [new THREE.Mesh(geo, new THREE.MeshStandardMaterial({color: colourOf(e), side: THREE.DoubleSide, ...MATP[k2]}))]);
  }
});

// ---- ground, pit, lights ---------------------------------------------------------------------------
const span = Math.max(all.max.x - all.min.x, all.max.y - all.min.y, R * 4) * 2.2, AC = all.getCenter(new THREE.Vector3());
const below = new THREE.Box3(); E.forEach((e, i) => { if (e.kind !== 'site' && e.kind !== 'temp' && mn[i].z < -0.05) { below.expandByPoint(mn[i]); below.expandByPoint(new THREE.Vector3(mx[i].x, mx[i].y, 0)); } });
const gz = -0.06, shape = new THREE.Shape();
shape.moveTo(AC.x - span, AC.y - span); shape.lineTo(AC.x + span, AC.y - span); shape.lineTo(AC.x + span, AC.y + span); shape.lineTo(AC.x - span, AC.y + span); shape.closePath();
const groundTex = noiseTex('#A19A7C', 22, 'grass'); groundTex.repeat.set(1 / 10, 1 / 10);
if (!below.isEmpty()) {
  const p0 = below.min.clone().addScalar(-1), p1 = below.max.clone().addScalar(1), hole = new THREE.Path();
  hole.moveTo(p0.x, p0.y); hole.lineTo(p0.x, p1.y); hole.lineTo(p1.x, p1.y); hole.lineTo(p1.x, p0.y); hole.closePath(); shape.holes.push(hole);
  const pz = below.min.z - 0.15, earth = new THREE.MeshStandardMaterial({color: '#7E6A50', roughness: 1, side: THREE.DoubleSide});
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(p1.x - p0.x, p1.y - p0.y), earth); floor.position.set((p0.x + p1.x) / 2, (p0.y + p1.y) / 2, pz); floor.receiveShadow = true; scene.add(floor);
  const dz = gz - pz;
  [[p0.x, (p0.y + p1.y) / 2, p1.y - p0.y, 'y'], [p1.x, (p0.y + p1.y) / 2, p1.y - p0.y, 'y'], [(p0.x + p1.x) / 2, p0.y, p1.x - p0.x, 'x'], [(p0.x + p1.x) / 2, p1.y, p1.x - p0.x, 'x']].forEach(([x, y, w, ax]) => {
    const wall = new THREE.Mesh(new THREE.PlaneGeometry(w, dz), earth); wall.rotation.x = Math.PI / 2; if (ax === 'y') wall.rotation.y = Math.PI / 2;
    wall.position.set(x, y, pz + dz / 2); wall.receiveShadow = true; scene.add(wall); });
}
const ground = new THREE.Mesh(new THREE.ShapeGeometry(shape), new THREE.MeshStandardMaterial({map: groundTex, roughness: 1}));
ground.position.z = gz; ground.receiveShadow = true; scene.add(ground);
scene.background = new THREE.Color('#CDD3D0'); scene.fog = new THREE.Fog('#CDD3D0', R * 7, span * 1.1);
scene.add(new THREE.HemisphereLight('#F4F2EA', '#7D7461', 1.05));
const sun = new THREE.DirectionalLight('#FFF1DC', 2.4);
const sunDir = new THREE.Vector3(0.45, -0.6, 0.85).normalize();
const WC = work.getCenter(new THREE.Vector3()), WR = work.getSize(new THREE.Vector3()).length() / 2 + 12;
sun.position.copy(WC).addScaledVector(sunDir, WR * 3); sun.target.position.copy(WC); scene.add(sun, sun.target);
sun.castShadow = true; sun.shadow.mapSize.set(2048, 2048);
Object.assign(sun.shadow.camera, {left: -WR, right: WR, top: WR, bottom: -WR, near: 1, far: WR * 6}); sun.shadow.camera.updateProjectionMatrix();
sun.shadow.bias = -0.0004; sun.shadow.normalBias = 0.03;

// ---- state refresh -------------------------------------------------------------------------------------
const meshesAll = [...Object.values(solid), activeMesh, ghostMesh];
const XRAY_KEYS = ['concrete', 'render', 'timber', 'steel'];
function applyXray() {
  XRAY_KEYS.forEach(k => { const m = solid[k] && solid[k].material; if (!m) return;
    const on = App.layers.xray; m.transparent = on; m.opacity = on ? 0.16 : 1; m.depthWrite = !on; m.needsUpdate = true;
    solid[k].castShadow = !on; });
}
function layerOn(e) { if (App.layers.trade[e.trade] === false) return false; if (!App.layers.facade && (e.kind === 'facade' || e.kind === 'window')) return false; return true; }
function put(m, i) { const n = m.count; m.instanceMatrix.array.set(M.subarray(i * 16, i * 16 + 16), n * 16); if (m.instanceColor) m.instanceColor.array.set(COL.subarray(i * 3, i * 3 + 3), n * 3); m.userData.ids[n] = i; m.count = n + 1; }
const state = new Array(N);
function refresh() {
  const d = App.day, P = App.P(), ghosts = App.layers.ghosts, st = {done: 0, active: 0, todo: 0, hidden: 0};
  meshesAll.forEach(m => { m.count = 0; }); applyXray();
  for (let i = 0; i < N; i++) {
    const e = E[i], s = F.elementState(e, P, d); state[i] = s; st[s]++;
    const vis = s !== 'hidden' && layerOn(e) && (s !== 'todo' || ghosts);
    if (kindOf[i] === 'pool') { if (vis) put(s === 'done' ? solid[groupKey[i]] : s === 'active' ? activeMesh : ghostMesh, i); }
    else { const g = objs[i]; g.visible = vis; if (vis) g.children.forEach(c => { c.material = s === 'done' ? c.userData.done : s === 'active' ? c.userData.active : ghostMat; c.castShadow = s !== 'todo' && kindOf[i] !== 'tex'; }); }
  }
  meshesAll.forEach(m => { m.instanceMatrix.needsUpdate = true; if (m.instanceColor) m.instanceColor.needsUpdate = true; m.boundingSphere = null; m.visible = m.count > 0; });
  updateSelection();
  App.drawn.three = d; App.drawn.stats = st; App.emit('stats');
}
// ---- selection overlay ---------------------------------------------------------------------------------
const selMesh = new THREE.InstancedMesh(unit, new THREE.MeshBasicMaterial({color: '#FFC861', transparent: true, opacity: 0.42, depthWrite: false, toneMapped: false}), Math.max(N, 1));
selMesh.count = 0; selMesh.renderOrder = 5; scene.add(selMesh);
const selEdges = new THREE.LineSegments(new THREE.EdgesGeometry(unit), new THREE.LineBasicMaterial({color: '#FFF6E0', toneMapped: false, depthTest: false}));
selEdges.renderOrder = 6; selEdges.visible = false; scene.add(selEdges);
const grow = new THREE.Matrix4();
function updateSelection() {
  const ids = App.selectedElements(); selMesh.count = 0; selEdges.visible = false;
  ids.forEach(i => { if (state[i] === 'hidden' || !layerOn(E[i])) return;
    v3.addVectors(mn[i], mx[i]).multiplyScalar(0.5); s3.subVectors(mx[i], mn[i]).addScalar(0.06);
    grow.compose(v3, q0, s3); selMesh.setMatrixAt(selMesh.count++, grow);
    if (ids.length === 1) { selEdges.position.copy(v3); selEdges.scale.copy(s3); selEdges.visible = true; } });
  selMesh.instanceMatrix.needsUpdate = true; selMesh.boundingSphere = null;
}
// ---- picking -------------------------------------------------------------------------------------------
const ray = new THREE.Raycaster(), ptr = new THREE.Vector2();
function idxOf(h) { return h.object.isInstancedMesh ? h.object.userData.ids[h.instanceId] : h.object.userData.idx; }
function pickAt(cx, cy) {
  const r = renderer.domElement.getBoundingClientRect();
  ptr.set((cx - r.left) / r.width * 2 - 1, -(cy - r.top) / r.height * 2 + 1); ray.setFromCamera(ptr, camera);
  const solidList = [...Object.values(solid), activeMesh, ...Object.values(objs).filter(o => o.visible && state[o.userData.idx] !== 'todo')];
  let hits = ray.intersectObjects(solidList.filter(o => o.visible), true);
  if (!hits.length && App.layers.ghosts) hits = ray.intersectObjects([ghostMesh, ...Object.values(objs).filter(o => o.visible && state[o.userData.idx] === 'todo')], true);
  if (!hits.length) return null;
  // see-through scaffold/screens and glass do not block what is behind them (pick them where nothing is behind)
  const thru = h => h.object.isInstancedMesh && (h.object === solid.screen || h.object === solid.glass ||
    (App.layers.xray && XRAY_KEYS.some(k => solid[k] === h.object)));
  return idxOf(hits.find(h => !thru(h)) || hits[0]);
}
let down = null;
renderer.domElement.addEventListener('pointerdown', ev => { down = [ev.clientX, ev.clientY]; });
renderer.domElement.addEventListener('pointerup', ev => {
  if (!down || Math.hypot(ev.clientX - down[0], ev.clientY - down[1]) > 5) return;
  const i = pickAt(ev.clientX, ev.clientY);
  App.select(i == null ? null : {type: 'element', idx: i});
});
// ---- cameras -------------------------------------------------------------------------------------------
const EYE = 1.7, tgt = BC.clone().setZ(Math.max(BS.z * 0.42, 2));
const streets = E.map((e, i) => [e, i]).filter(([e]) => e.kind === 'site' && e.material === 'asphalt').map(([e, i]) => {
  const along = (mx[i].x - mn[i].x) >= (mx[i].y - mn[i].y) ? 'x' : 'y', cross = along === 'x' ? 'y' : 'x';
  return {e, i, along, cross, c: (mn[i][cross] + mx[i][cross]) / 2, half: (mx[i][cross] - mn[i][cross]) / 2, lo: mn[i][along], hi: mx[i][along]};
}).sort((p, q) => Math.abs(p.c - BC[p.cross]) - Math.abs(q.c - BC[q.cross]));
const views = [{name: 'Aerial 3/4', pos: () => new THREE.Vector3(BC.x + R * 1.9, BC.y - R * 2.5, BC.z + R * 1.7), tgt: () => BC.clone()}];
const sx = streets.find(s => s.along === 'x'), sy = streets.find(s => s.along === 'y');
views.push({name: 'Street corner', pos: () => {
  if (sx && sy) { const p = new THREE.Vector3(sy.c, sx.c, EYE); const dx = Math.sign(BC.x - p.x) || 1, dy = Math.sign(BC.y - p.y) || 1;
    return new THREE.Vector3(p.x - dx * (sy.half + 2.5), p.y - dy * (sx.half + 2.5), EYE); }  // far pavement corner
  return new THREE.Vector3(bld.max.x + R * 0.9, bld.min.y - R * 0.9, EYE); }, tgt: () => tgt.clone()});
views.push({name: 'From above', pos: () => new THREE.Vector3(WC.x, WC.y - 0.5, WC.z + Math.max(R * 3.4, 60)), tgt: () => WC.clone().setZ(0)});
streets.forEach(s => views.push({name: s.e.name || s.e.id, pos: () => {
  const al = Math.min(Math.max(BC[s.along] - R * 1.1, s.lo + 2), s.hi - 2), p = new THREE.Vector3(); p[s.along] = al; p[s.cross] = s.c; p.z = EYE; return p; }, tgt: () => tgt.clone()}));
let tween = null;
function flyTo(v, ms = 900) { tween = {p0: camera.position.clone(), t0: controls.target.clone(), p1: v.pos(), t1: v.tgt(), s: performance.now(), ms}; }
const camBox = document.getElementById('cams');
camBox.innerHTML = views.map((v, k) => `<button data-cam="${k}" title="${v.name.replace(/"/g, '&quot;')}">${v.name.replace(/</g, '&lt;')}</button>`).join('');
camBox.querySelectorAll('button').forEach(b => b.onclick = () => flyTo(views[+b.dataset.cam]));
camera.position.copy(views[0].pos()); controls.target.copy(views[0].tgt()); controls.update();
App.views = views.map(v => v.name); App.flyTo = k => flyTo(views[k], 1);
// ---- loop ------------------------------------------------------------------------------------------------
function resize() { const w = host.clientWidth, h = host.clientHeight; if (!w || !h) return; renderer.setSize(w, h); camera.aspect = w / h; camera.updateProjectionMatrix(); }
new ResizeObserver(resize).observe(host); resize();
let frames = 0, t0 = performance.now(); const hud = document.getElementById('hud');
App.fps = 0;
renderer.setAnimationLoop(now => {
  if (App.tab !== 'building') return;
  if (tween) { const k = Math.min(1, (now - tween.s) / tween.ms), e = k < .5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2;
    camera.position.lerpVectors(tween.p0, tween.p1, e); controls.target.lerpVectors(tween.t0, tween.t1, e); if (k >= 1) tween = null; }
  controls.update(); renderer.render(scene, camera); frames++;
  if (now - t0 >= 1000) { App.fps = Math.round(frames * 1000 / (now - t0)); frames = 0; t0 = now;
    hud.textContent = `${App.fps} fps · ${N.toLocaleString('en-US')} elements · ${renderer.info.render.calls} draw calls`; }
});
App.on('date', refresh); App.on('layers', refresh); App.on('programme', refresh); App.on('select', updateSelection);
App.on('tab', t => { if (t === 'building') resize(); });
// browser self-test helpers: pick the centre of visible complete elements and report what the ray hits
App.pickTest = (n = 40) => {
  const r = renderer.domElement.getBoundingClientRect(), out = {tested: 0, direct: 0, occluded: 0, wrong: 0};
  const cand = []; for (let i = 0; i < N; i++) if (state[i] === 'done' && layerOn(E[i]) && kindOf[i] === 'pool') cand.push(i);
  for (let k = 0; k < Math.min(n, cand.length); k++) {
    const i = cand[Math.floor(k * cand.length / Math.min(n, cand.length))];
    const p = new THREE.Vector3().addVectors(mn[i], mx[i]).multiplyScalar(0.5), dist = p.distanceTo(camera.position); p.project(camera);
    if (Math.abs(p.x) > 1 || Math.abs(p.y) > 1 || p.z > 1) continue;
    const got = pickAt(r.left + (p.x + 1) / 2 * r.width, r.top + (1 - p.y) / 2 * r.height); out.tested++;
    if (got === i) out.direct++;
    else if (got != null) { const c = new THREE.Vector3().addVectors(mn[got], mx[got]).multiplyScalar(0.5); const b = new THREE.Box3(mn[got], mx[got]);
      const hitD = ray.ray.intersectBox(b, new THREE.Vector3()); (hitD && hitD.distanceTo(camera.position) <= dist + 1e-3) ? out.occluded++ : out.wrong++; }
    else out.wrong++;
  }
  return out;
};
// frame cost without rAF throttling: render n frames, force GPU sync with a 1-px read, return ms per frame
App.bench = (n = 60) => {
  const gl = renderer.getContext(), px = new Uint8Array(4), t = performance.now();
  for (let k = 0; k < n; k++) { controls.update(); renderer.render(scene, camera); gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px); }
  const ms = (performance.now() - t) / n; return {ms_per_frame: +ms.toFixed(2), fps_capacity: Math.round(1000 / ms), draw_calls: renderer.info.render.calls, triangles: renderer.info.render.triangles};
};
App.pickFirst = () => { const i = pickAt(innerWidth / 2, innerHeight / 2); return i == null ? null : E[i].id; };
refresh();
"""

HTML_TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>%%TITLE%%</title>
<style>%%CSS%%</style>
<script type="importmap">{"imports":{"three":"%%CDN%%/build/three.module.js","three/addons/":"%%CDN%%/examples/jsm/"}}</script>
</head>
<body>
<header>
  <div class="brand"><div class="logo">5D</div><div><div class="pname">%%PROJECT%%</div><div class="psub">Toolkit · 3D model + programme + cost</div></div></div>
  <nav id="tabs" role="tablist">%%TABS%%</nav>
  <div class="draft-chip" title="%%DRAFT%%">DRAFT</div>
</header>
<div id="timeline">
  <button class="icon-btn" id="btn-start" title="Programme start"><svg width="12" height="12" viewBox="0 0 12 12"><path d="M1 1h2v10H1zM11 1L4 6l7 5z" fill="currentColor"/></svg></button>
  <button class="icon-btn" id="play" title="Play / pause"></button>
  <button class="icon-btn" id="btn-end" title="Programme end"><svg width="12" height="12" viewBox="0 0 12 12"><path d="M9 1h2v10H9zM1 1l7 5-7 5z" fill="currentColor"/></svg></button>
  <select class="sel" id="speed" title="Playback speed"><option value="7">1 week / s</option><option value="14" selected>2 weeks / s</option><option value="30">1 month / s</option></select>
  <input type="range" id="date-slider" step="1" aria-label="Programme date">
  <div><div id="date-label"></div><div id="date-sub"></div></div>
  <button class="ghost-btn" id="btn-today">Today</button>
  <select class="sel" id="prog-select" style="display:none" title="Programme driving the model"><option value="current">Current programme</option><option value="baseline">Baseline programme</option></select>
  <div class="tl-kpi" id="tl-spend"></div>
</div>
<main>
<section class="tab on" id="tab-building">
  <div id="viewport"></div>
  <aside class="float" id="left-panel">
    <h4>Layers</h4>
    <label class="switch">Facade &amp; windows<input type="checkbox" id="tg-facade" checked></label>
    <label class="switch">Not-started ghosts<input type="checkbox" id="tg-ghosts" checked></label>
    <label class="switch">X-ray structure<input type="checkbox" id="tg-xray"></label>
    <div class="cams" style="margin:6px 0 4px"><button id="btn-mep">MEP view</button><button id="btn-all">Show all</button></div>
    <h4>Trades &amp; systems</h4><div id="trade-list"></div>
    <h4>Cameras</h4><div class="cams" id="cams"></div>
    <h4>On the slider date</h4>
    <div class="legend"><span><i class="swatch" style="background:#D1C8B5"></i>Complete — material</span>
      <span><i class="swatch" style="background:#E0791C"></i>In progress — highlighted</span>
      <span><i class="swatch" style="background:rgba(244,241,234,.25)"></i>Not started — ghost</span></div>
  </aside>
  <aside class="float" id="right-panel"><div id="spend-panel"></div><div id="sel-card"></div></aside>
  <div id="hud">loading 3D…</div>
  <div id="offline"><b>3D view could not load.</b><br>This page loads three.js %%THREEV%% from cdn.jsdelivr.net. You appear to be
  offline (or the CDN is blocked). Connect and reload — the Programme, Cost plan and other tabs work without it.</div>
</section>
<section class="tab" id="tab-programme"><div class="page">
  <h2>Programme</h2><p class="lead">Gantt linked to the model. Click a bar or name to highlight its elements; click or drag on the timeline to move the date.</p>
  <div class="lg" style="margin-bottom:10px"><span><i style="background:#8D877C"></i>Activity</span><span><i style="background:#E5484D"></i>Critical path</span>
    <span><i style="background:#D8CFBD"></i>Complete at date</span><span><i style="background:#5B5E64;height:4px"></i>Baseline (when updated)</span>
    <span><i style="background:#D6A24C;width:2px;height:12px"></i>Slider date</span><span><i style="border-left:2px dashed #8A877F;width:0;height:12px"></i>Today</span></div>
  <div class="box" id="gantt-detail"></div>
  <div id="gantt-wrap"><canvas id="gantt"></canvas></div>
  <div id="gantt-tip"></div>
</div></section>
<section class="tab" id="tab-cost"><div class="page">
  <h2>Cost plan</h2><p class="lead">Elements, budget and spend to date on the slider date (value earned, contract spend rule). Click a line to highlight its elements.</p>
  <div class="cards" id="cost-cards"></div>
  <div class="box"><h3>Cumulative spend (S-curve) <span class="sub">dots = month-end cash flow · bars = monthly spend · click to set date</span></h3><canvas class="chart" id="cost-chart"></canvas></div>
  <div class="box"><table class="t" id="cost-table"></table></div>
</div></section>
<section class="tab" id="tab-baseline"><div class="page">
  <h2>Baseline vs current</h2><p class="lead">Baseline is never overwritten; the current programme and cost plan come from the latest site update.</p>
  <div class="cards" id="bl-cards"></div>
  <div class="box"><h3>S-curves <span class="sub">grey dashed = baseline · brass = current</span></h3><canvas class="chart" id="bl-chart"></canvas></div>
  <div class="grid2"><div class="box"><h3>Comparison</h3><table class="t" id="bl-table"></table></div>
  <div class="box"><h3>Critical path changes</h3><div id="bl-crit"></div></div></div>
  <div class="box"><h3>Activities that moved</h3><table class="t" id="bl-moves"></table></div>
</div></section>
<section class="tab" id="tab-developer"><div class="page">
  <h2>Developer view</h2><div class="banner">%%DEVLABEL%%</div>
  <div class="cards" id="dev-cards"></div>
  <div class="box"><h3>Total development cost breakdown</h3><div id="dev-tdc"></div></div>
  <div class="box"><h3>Bank draws and income <span class="sub" id="dev-draw-sum"></span></h3>
    <div class="lg" style="margin-bottom:6px"><span><i style="background:#8D877C"></i>Draw</span><span><i style="background:#62A86E"></i>Income</span><span><i style="background:#D6A24C;height:2px"></i>Cumulative draws</span></div>
    <canvas class="chart" id="dev-chart"></canvas></div>
  <div class="grid2"><div class="box"><h3>Draw schedule</h3><table class="t" id="dev-draws"></table></div>
  <div class="box"><h3>Income</h3><table class="t" id="dev-income"></table></div></div>
  <p class="foot">%%DEVLABEL%%. Amounts in USD with %%THREEV_ALT%% at the rate stored in the 5D data.</p>
</div></section>
<section class="tab" id="tab-sources"><div class="page">
  <h2>Sources &amp; limits</h2><p class="lead">Where every part of the model comes from, what was assumed, and what this page can and cannot show.</p>
  <div class="box"><h3>Self-test: spend function vs cash flow at every month-end</h3><table class="t" id="src-selftest"></table></div>
  <div class="grid2"><div class="box"><h3>Source per element kind</h3><table class="t" id="src-kinds"></table></div>
  <div class="box"><h3>Sources</h3><table class="t" id="src-list"></table></div></div>
  <div class="grid2"><div class="box"><h3>Assumptions (5D data)</h3><ul class="plain" id="src-assump"></ul></div>
  <div class="box"><h3>Limits of this page</h3><ul class="plain" id="src-limits"></ul></div></div>
  <div class="box"><h3>Judgement log</h3><table class="t" id="src-judge"></table></div>
  <div class="box"><h3>Exceptions (alignment)</h3><table class="t" id="src-exc"></table></div>
  <p class="foot">%%DRAFT%%</p>
</div></section>
</main>
<div id="stamp">%%STAMP%%</div>
<script type="application/json" id="fived-data">%%DATA%%</script>
<script type="application/json" id="fived-config">%%CONFIG%%</script>
<script id="fived-core">%%CORE%%</script>
<script id="fived-ui">%%UI%%</script>
<script type="module" id="fived-3d">%%THREEJS%%</script>
</body>
</html>
"""
HTML_TEMPLATE = HTML_TEMPLATE.replace("%%THREEV_ALT%%", "XCG")

if __name__ == "__main__":
    raise SystemExit(main())
