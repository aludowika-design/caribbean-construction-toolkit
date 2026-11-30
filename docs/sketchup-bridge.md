# Toolkit -> SketchUp bridge ("draw in SketchUp from code")

DRAFT / concept tooling. **Status: NOT tested in real SketchUp** (not installed on this Mac when written, 2026-11-28).
Tested: spec validation, Ruby syntax (`ruby -c`, 2.6), the builder against a recording MOCK of the SketchUp API, Python preview.

## Flow
```
prompt / drawings -> spec.json -> ca sketchup validate -> ca sketchup preview (PNG/OBJ/DAE, no SketchUp)
                                 -> ca sketchup run  -> SketchUp opens -> builder.rb draws -> <name>.skp/.png/.dae + done.json -> SketchUp quits
```
Commands (`ca sketchup ...`): `validate`, `preview`, `ruby` (write package only), `mock` (builder vs mock API), `status`, `run`.
Exit codes: 0 ok, 1 invalid spec, 3 SketchUp missing, 4 timeout, 5 build failed. Spec format: docs/sketchup-spec.md.

## How `run` starts SketchUp
1. spec -> lowered scene -> `<out>/ca_package/{scene.json, builder.rb, startup.rb, run_config.json}` (copied next to the output so SketchUp never
   needs to read the repo folder).
2. `open -n -a "/Applications/SketchUp <year>/SketchUp.app" --args -RubyStartup <out>/ca_package/startup.rb`
3. `startup.rb` reads run_config.json and loads `builder.rb`, which builds the model (one SketchUp Group per object, tags, materials, scenes),
   saves `<name>.skp`, exports PNG (`View#write_image`) and DAE (`Model#export`), writes `done.json` atomically (counts, bbox, errors, warnings,
   SketchUp version, `is_pro`), then calls `Sketchup.quit` (1 s timer). `ca` polls `done.json` (default 600 s).
4. The builder only reads the spec and writes inside `<out>`; no network; no eval; each object has its own begin/rescue.

## What the SketchUp docs say about `-RubyStartup` (checked 2026-11-28)
- It is NOT described on developer.sketchup.com / ruby.sketchup.com (the official pages fetched do not mention it). Evidence comes from SketchUp's own
  `SketchUp/sketchup-extension-vscode-project` (CLAUDE.md, "verified on Windows and macOS up to SketchUp 2027"): on macOS SketchUp **must be launched
  with `open`** (running the binary skips the switch); the file runs **after extensions load**; `-RubyStartupArg` exists (only the last one counts).
- SketchUp Community thread "Run SketchUp with command arguments RubyStartup ...": `open -n -a SketchUp.app model.skp --args -RubyStartup script.rb`
  works; with the screen locked / LaunchDaemon the window is not focused and the script does not run.
- `Sketchup.quit` is documented (ruby.sketchup.com): unsaved models show the usual save prompt; code after it may not run, hence done.json first.
- So no fallback was needed, but if it fails: SketchUp > Window > Ruby Console: `load '<out>/ca_package/startup.rb'` (printed on timeout), or copy a loader
  into the Plugins folder. Use `--keep-open` to leave SketchUp running for inspection (`CA_SKETCHUP_KEEP_OPEN=1`).

## Requirements / first-run checklist for the owner
- SketchUp desktop **Pro/Studio** (Ruby API; the Free web version cannot run Ruby). Install it, open it once, accept licence/welcome dialogs, sign in.
- macOS may ask whether SketchUp may access the Desktop/Documents folder (the repo lives under Desktop): allow it, or use `--out ~/Documents/...`.
- Keep the Mac unlocked while `ca sketchup run` works; do not click in SketchUp meanwhile.
- `ca sketchup status` should then show the app; run the demo: `ca sketchup run tests/fixtures/sketchup_demo_villa.json --out ~/Documents/sketchup_demo`.
- If it fails: send `<out>/done.json` and the Ruby Console text. Likely first-run fixes: `Face#pushpull` direction (the builder self-corrects and warns),
  `Model#export` option keys, `write_image` needing focus.

## Optional alternative: MCP route (live, interactive) — researched, NOT installed
| | zinin/sketchup-mcp2 | mhyrr/sketchup-mcp |
|---|---|---|
| Licence | MIT | README says MIT, GitHub shows no licence file (unclear) |
| Last push | 2026-11-26, 76 stars | 2026-04-25, 573 stars |
| Exposes | ~20 tools: create/delete/transform component, set_material, boolean, chamfer/fillet, export_scene, list/find components, layers, selection, viewport screenshot (SketchUp 2026+), undo, **eval_ruby** | 8 tools: scene info, selection, create/delete/transform component, set_material, export_scene, **eval_ruby** |
| Transport | extension runs a TCP server in SketchUp (127.0.0.1:9876), Python MCP server via `uvx` | same idea, port 9876 |
| Security | token (HMAC) auth, plain-text traffic, eval_ruby switchable off in Settings | no auth/bind-address info in README |
Security: both include `eval_ruby` = arbitrary Ruby with full file, network and shell access whenever a client can reach the socket. If you ever use one:
loopback only, eval_ruby OFF, review the .rbz source first, install from the official release, never on a shared machine.
Trade-off: MCP gives live back-and-forth editing; this bridge is batch, auditable (fixed builder, strict spec), reproducible and works offline.
