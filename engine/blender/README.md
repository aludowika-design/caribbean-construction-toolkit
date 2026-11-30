# Shared Blender assets (concept visualisation only)

- `paver_pattern.py` — generic concrete block paver generator: rectangular 6 cm black block (~210×105×60 mm, ~45/m²),
  real per-stone geometry, 90° herringbone (parking/courts) or stretcher bond, soldier course on edges, sand joints,
  per-stone tone and offsets, tyre wear, a few weeds. Use inside Blender:
  `import sys; sys.path.insert(0, "<toolkit>/engine/blender"); import paver_pattern as pb` then `pb.lay(...)`
  (see the module docstring; `gain` calibrates albedo to the scene exposure — the stone must read dark charcoal, never black).
  Confirm the real block size with your supplier.
