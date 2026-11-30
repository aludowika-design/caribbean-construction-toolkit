---
name: sketchup-draw
description: Draw or model in SketchUp from a prompt or drawings (prompt to drawing, .skp file, massing, villa, walls, roof, pool). Writes a JSON drawing spec, previews it without SketchUp, then opens SketchUp, builds the model, saves .skp/.png/.dae. Use for "draw this in SketchUp", ".skp", "SketchUp model from code".
argument-hint: <request or path to blueprint JSON> [--out dir]
model: sonnet
---
# /sketchup-draw $ARGUMENTS
Delegate to the **cad-drafter** agent. Full docs: docs/sketchup-bridge.md (how it works) and docs/sketchup-spec.md (spec format, metres, x east / y north / z up).
1. Write the spec JSON (e.g. <project>/04_drawings/sketchup/<name>.json) from the user's request or from blueprint JSON / drawings. Start from tests/fixtures/sketchup_demo_villa.json. Objects: extrude, box, slab, wall (+openings), roof (flat/gable), pool, text, group; materials by name {rgb}. Dimensions only from the user or the drawings: never invent them; list assumptions.
2. `ca sketchup validate <spec.json>` (fix every message; the checker is strict).
3. `ca sketchup preview <spec.json> --out <dir>` then SHOW the PNG to the user and get a go-ahead. Also writes .obj/.dae so it can be inspected without SketchUp.
4. `ca sketchup status` (exit 3 = SketchUp not installed: stop, report, offer the preview files).
5. `ca sketchup run <spec.json> --out <dir> [--timeout 600]`: SketchUp opens by itself, builds, saves <name>.skp/.png/.dae in <dir>, writes done.json, quits. Report counts, errors and warnings from the summary; the .skp is a DRAFT.
Dry run of the builder logic without SketchUp: `ca sketchup mock <spec.json> --out <dir>`.
## Limitations (be honest to the user)
- Needs SketchUp desktop (Pro/Studio) with the Ruby API; the Free web version cannot run Ruby. Mac must be unlocked, SketchUp window able to take focus; first launch may show licence/welcome dialogs.
- UNVERIFIED against real SketchUp until the first real run (only a mock was tested). If the first run fails, send done.json and the SketchUp Ruby Console output.
- Concept massing only: openings are cut by splitting walls; corners exact at 90 degrees; gable roofs axis-aligned rectangles only.
- Every model carries "DRAFT — concept, not for construction" (model description + label on layer CA_DRAFT) and the engineering DRAFT rules still apply to anything derived from it.
- For live, interactive control instead: optional MCP route in docs/sketchup-bridge.md (not installed).
