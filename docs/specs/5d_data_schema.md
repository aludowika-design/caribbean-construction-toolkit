# 5D data contract — `<project>/5d/5d_data.json`

DRAFT — must be reviewed and sealed by a licensed professional engineer before construction.

Produced by `engine/fived.py` (alignment, cost loading, updates, developer view). Consumed by
`engine/fived_html.py` (the self-contained `<project>-5D.html`). Dates ISO `YYYY-MM-DD`; money in USD
with XCG via `engine.common.fx_rate()` (rate also stored in `currency`). SI units, metres, z up.

```json
{
  "stamp": "DRAFT — ...", "project": "DEMO_5D_apartments", "generated": "2026-11-24",
  "currency": {"base": "USD", "alt": "XCG", "rate": 1.79},
  "assumptions": ["..."], "judgement_log": [{"id": "J1", "topic": "services split", "decision": "...", "source": "..."}],
  "sources": [{"id": "S1", "file": "drawings/A-101.pdf", "kind": "drawing|cost_plan|programme|ifc|site_plan", "sheet": "A-101", "notes": ""}],
  "baseline": {
    "activities": [{"id": "A100", "wbs": "2.1", "name": "Ground floor slab", "trade": "structure",
                    "start": "2027-02-01", "finish": "2027-02-19", "duration_d": 15, "preds": ["A090"],
                    "float_d": 0, "critical": true, "level": "L1"}],
    "cost_lines": [{"id": "C210", "element": "Frame - concrete", "trade": "structure", "budget_usd": 412000,
                    "activities": [{"id": "A100", "share": 0.35}], "sheets": ["S-201"], "levels": ["L1"]}],
    "cashflow": [{"month": "2027-02", "spend_usd": 123456, "cum_usd": 123456}],
    "completion": "2028-03-31", "total_usd": 9876543
  },
  "current": null,
  "elements": [{"id": "E-L1-SLAB", "kind": "slab|column|beam|wall|core|facade|window|roof|foundation|stair|mep|temp|site",
                "trade": "structure|facade|roof|mep:supply_air|mep:cold_water|...|temporary|site",
                "level": "L1", "box": {"min": [0,0,-0.3], "max": [24,15,0]} , "mesh": null,
                "material": "concrete|glass|render|steel|timber|asphalt|paving|grass|tree|mep",
                "colour": "#RRGGBB", "activity": "A100", "cost_line": "C210",
                "source": "S1", "remove_activity": null}],
  "developer": null,
  "exceptions": [{"type": "priced_not_programmed|programmed_not_priced|drawn_not_in_either",
                  "ref": "C410", "value_usd": 85000, "proposed_mapping": "...", "status": "assumed"}]
}
```

- `elements[].box` is an axis-aligned box (fast to render); `mesh` optional `{"vertices": [...], "faces": [...]}`
  for non-box shapes. Temporary works use `activity` (install) and `remove_activity` (dismantle).
- Geometry sources (first found): IFC > blueprint JSON > GLB/glTF/OBJ export (04_drawings, 05_bim, 10_site,
  5d_inputs and 02_design/**, asset/texture folders ignored; glTF Y-up converted to Z-up; ground planes dropped;
  one element per connected component, kind from node/material name; `pool` and `other` (FF&E / unrecognised,
  flagged, not priced) are extra kinds for these models; `context: true` marks model or generated site context)
  > DXF plan outlines (scaled by `$INSUNITS`, sheet frames/title blocks excluded, sanity limits). Levels from
  02_design/**/concept_model.json or project.yaml `levels:` when present, else 3.2 m z-bands (logged).
- Site context is limited to the building bbox + 60 m and at most 400 elements. A drafted cost plan whose
  total / GFA falls outside 100-10,000 USD/m2 raises a loud warning (assumptions, notices, questions).
- `current` has the same shape as `baseline` once `/update-5d` has run; the HTML then shows a Baseline tab.
- `developer` (optional): `{"land_usd", "hard_usd", "soft_usd", "finance_usd", "contingency_usd", "tdc_usd",
  "cost_to_complete_usd", "draws": [{"month","amount_usd","cum_usd"}], "income": [{"month","amount_usd"}],
  "profit_usd", "margin_pct", "irr_pct", "label": "Draft for own review — not financial advice"}`.
- Spend at any date = sum over cost lines of budget × share × fraction of linked activity complete at that date
  (linear within activity, unless the judgement log says otherwise). Month-end values MUST equal `cashflow`.
