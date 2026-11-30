# the toolkit building model JSON (shared by route-mep, code-check, mep-viewer)

DRAFT — must be reviewed and sealed by a licensed professional engineer before construction.

One file per project: `<project>/05_bim/building_model.json`. SI units (m, mm for sizes). Coordinates in metres,
x east, y north, z up; z of an element is ABSOLUTE (level elevation + height above floor).
Produced by `engine/route_mep.py`, read by `engine/code_check.py` and `engine/viewer.py`, exported to IFC
via `engine/bim.py` conventions.

```json
{
  "stamp": "DRAFT — ...",
  "project": "DEMO_5storey_apartments",
  "brief": {"use": "residential", "storeys": 5, "units_per_floor": 4, "code_family": "US",
            "jurisdiction": "US_generic", "floor_to_floor_m": 3.1},
  "assumptions": ["..."],
  "required_inputs": ["..."],
  "levels": [{"id": "L1", "name": "Level 1", "elevation_m": 0.0, "height_m": 3.1}],
  "spaces": [{"id": "L1-U1-BED1", "level": "L1", "unit": "U1", "type": "bedroom",
              "polygon_m": [[0,0],[3.5,0],[3.5,3.2],[0,3.2]], "area_m2": 11.2}],
  "walls": [{"id": "W1", "level": "L1", "start_m": [0,0], "end_m": [10,0], "thickness_mm": 200,
             "height_m": 3.1, "fire_rating_h": 0}],
  "doors": [{"id": "D1", "level": "L1", "wall": "W1", "at_m": [2,0], "width_mm": 900,
             "swing": "in|out", "from_space": "CORR", "to_space": "L1-U1-LIV", "exit": false}],
  "windows": [{"id": "WI1", "level": "L1", "space": "L1-U1-BED1", "at_m": [1,0], "width_mm": 1200,
               "height_mm": 1200, "sill_mm": 900, "openable_area_m2": 0.6, "egress": true}],
  "cores": [{"id": "STAIR1", "type": "stair|elevator|shaft", "polygon_m": [[..]], "levels": ["L1","L5"],
             "enclosure_rating_h": 2}],
  "fixtures": [{"id": "L1-U1-WC", "level": "L1", "space": "L1-U1-BATH", "type": "wc|basin|shower|tub|sink|washer|dishwasher|dryer|water_heater|pump",
                "at_m": [x,y], "dfu": 4, "wsfu_cold": 2.5, "wsfu_hot": 0}],
  "devices": [{"id": "L1-U1-SD1", "level": "L1", "space": "L1-U1-BED1",
               "type": "smoke_detector|sprinkler|pull_station|receptacle|light|switch|panel|hose_valve|fdc|register|exhaust_fan|submeter|cleanout",
               "system": "fire_alarm", "at_m": [x,y,z], "props": {"coverage_m2": 20}}],
  "segments": [{"id": "CW-R1-L1", "system": "cold_water|hot_water|drainage|vent|supply_air|return_air|exhaust|sprinkler|standpipe|electrical|fire_alarm",
                "kind": "pipe|duct|cable_tray|conduit", "role": "riser|main|branch|trap_arm",
                "start_m": [x,y,z], "end_m": [x,y,z], "size_mm": 50 or [400,250], "slope_pct": 2.0,
                "from": "element id or node id", "to": "element id or node id", "level": "L1"}],
  "connections": [{"fixture": "L1-U1-WC", "supply": ["CW-..."], "drain": "DR-...", "vent": "V-..."}],
  "counts": {"cold_water": {"placed": 0, "total": 0}}
}
```

Rules every producer follows:
- Every element has a unique `id`; every segment's `from`/`to` refers to an existing id (fixture, device, segment or a named node like `RISER-CW`).
- Risers: `role: "riser"`, identical x,y on every level they pass (alignment tolerance 0.01 m), inside a core of type `shaft`.
- Missing inputs go to `required_inputs`, never invented. Every file carries `stamp` and `assumptions`.
- Clash checks reuse `engine/clash.py`; quantities reuse `engine/quantities.py`; costs reuse `engine/cost.py`.

## Conventions used by engine/code_check.py (2026-11-24)
- `doors[].swing: "out"` = opens toward `to_space`. Exits = doors with `exit: true`, counted by distinct `to_space`.
- `cores[].levels: [first, last]` covers every level in that range; stairs/elevators carry `enclosure_rating_h`.
- Exhaust fans: `devices[].type = "exhaust_fan"`, airflow in `props.airflow_l_s`.
- Optional top-level `site` block: plot polygon, ground level, pools, fire access points. Needed for Curaçao
  setback rules and FDC access distance; without it those rules return CHECK with a Required input.
