# SketchUp drawing SPEC (v1)

DRAFT — concept geometry, not for construction. Used by `ca sketchup validate|preview|ruby|mock|run`.
Units: **metres**. **x east, y north, z up.** Example: `tests/fixtures/sketchup_demo_villa.json` (DEMO only).

## Top level (unknown keys are rejected)
| key | required | meaning |
|---|---|---|
| `spec_version` | yes | must be `1` |
| `name` | yes | `[A-Za-z0-9][A-Za-z0-9_-]{0,62}`; becomes `<name>.skp` |
| `objects` | yes | list of objects (below), max 5000, groups nest max 8 deep |
| `description` | no | text; the model description always gets "DRAFT — concept, not for construction" appended |
| `units` | no | only `"m"` |
| `materials` | no | `{name: {"rgb":[r,g,b] 0..255, "alpha": 0.05..1}}`; objects may only use names defined here |
| `scenes` | no | `[{"name","eye":[x,y,z],"target":[x,y,z]}]` (max 20); default scene `ISO` is added if none |
| `export` | no | `{"png":bool,"dae":bool,"width":100..4096,"height":100..4096}` |

Validation: every number finite (no NaN/Inf/bool/strings), coordinates and sizes within ±2000 m, polygons 3..500 points,
simple (no crossing edges) and non-degenerate, openings must fit inside their wall segment and height.
All problems are listed at once, with a path such as `objects[3].openings[0].offset`.

## Common keys (all objects except text)
`type` (required), `name`, `layer` (SketchUp tag, created on demand; inherited from the parent group),
`material` (name from `materials`; inherited from the parent group).

## Object types
- **extrude** `footprint:[[x,y],...]`, `z0` (default 0), `height`. Face at z0, push-pulled up.
- **box** `origin:[x,y,z]` (minimum corner), `size:[dx,dy,dz]`.
- **slab** `footprint`, `z0` (underside, default 0), `thickness`.
- **wall** `path:[[x,y],...]` centre line (first = last point closes a loop), `thickness`, `height`, `z0`, `openings`.
  Opening: `kind` window|door, `segment` (index of the path segment, default 0), `offset` (m from segment start), `width`,
  `height`, `sill` (default 0.9 window, 0 door), optional `glass` (material name -> a 20 mm pane is added).
  Openings are made by splitting the wall into solid pieces (no boolean ops). Joints overlap by half a thickness: exact at 90°.
- **roof** `kind` flat|gable, `footprint`, `z0` (underside / eaves level).
  flat: `thickness`, optional `parapet:{height,thickness,material}` (mitre-offset ring, exact for rectilinear footprints).
  gable: axis-aligned rectangle footprint, `ridge_height` (above z0), `ridge_dir` x|y (ridge parallel to that axis), optional `overhang`; built as a solid.
- **pool** `origin:[x,y]` and `size:[lx,ly]` of the INTERNAL clear water area, `depth`, `z0` (coping level), `wall_thickness` (0.25),
  `freeboard` (water below coping, 0.15), `water_material`. Sunk shell: floor + 4 walls + thin water surface.
- **text** `text` (max 200 chars), `point:[x,y,z]`, `layer`. Becomes a SketchUp text label.
- **group** `objects:[...]` nesting; passes layer/material down.

## What is lowered
`ca sketchup ruby|run|mock` first converts the spec to a *lowered* document (`ca_package/scene.json`) with only
`group | prism | mesh | text` nodes. The Ruby builder and the Python preview both read that same document.
An automatic label "DRAFT — concept, not for construction" is added on layer `CA_DRAFT`.
