---
name: learn-from-video
description: Learn a workflow from a tutorial video file offline (ffmpeg, OCR, whisper), list what is NEW versus the existing toolkit and draft a skill plan for approval. Use when given a tutorial video or 'learn this workflow from the video'.
argument-hint: <video file> [lang] [source URL or author]
model: sonnet
context: fork
---
# /learn-from-video $ARGUMENTS

Local only: nothing is uploaded, no API keys. Ideas only — never copy paid or copyrighted material.

## Required inputs
- Path to the video file (ask if missing; a URL is not enough — ask the user to download it themselves).
- Optional: spoken language (`en`, `nl`, `es`, `pap`… default `auto`), where the video came from (URL, author, course name).

## Steps
1. **Analyse** (slug = short kebab-case of the file name, date = today):
   `ca run engine/video_learn.py analyse --video "<file>" --out docs/video-learnings/<YYYY-MM-DD>-<slug> --lang auto --every 2.0`
   - First run downloads the Whisper "small" model (~500 MB, Hugging Face) into `.cache/whisper`; tell the user before starting. After that it runs offline.
   - Long video (> 20 min) or a fast scan: add `--every 4` or `--model base`; screen recording with tiny UI changes: `--scene 0.02`. No speech needed: `--no-transcribe`.
2. **Read** `<out>/analysis_input.md` (merged timeline: time, speech, on-screen text) and open 3–6 keyframes from `<out>/keyframes/` at the key moments (menus, settings dialogs, results).
   Skip everything tagged `[PROMO - excluded …]` (link in bio, course, discount, DM me, sign up, …) and any other sales pitch you notice.
3. **Summarise the workflow step by step** in your own words: goal, tools/software, inputs, numbered steps (with timestamps), outputs, tips/pitfalls. Ideas only: no verbatim scripts, prompts, slides, templates or assets; at most a short quote (< 15 words) where wording matters.
4. **Compare with the toolkit**: read `README.md`, list `.claude/skills/*/SKILL.md` (name + description) and `.claude/agents/*.md`. Produce a table of ONLY what is new or better than what exists (idea · closest existing skill/agent · gap · value for the user · effort). If nothing is new, say so and stop after step 6.
5. **Draft the plan and SHOW it to the user** — new skill or upgrade of an existing one: name, trigger description, inputs, steps, engine module/CLI changes, tests, data files, risks/licensing notes. Do **not** build anything yet. Ask for approval.
6. **Log**: append a row to `docs/video-learnings.md` (date, file name, source if known, what was learned in one or two lines, `not built (pending approval)` or `nothing new`).
7. **Only after the user approves**: build per README §7 (engine module + tests + SKILL.md → `python -m pytest -q tests/` green), then update the log row's "Built" column with the skill/files created.

## Outputs
`docs/video-learnings/<date>-<slug>/`: `analysis_input.md`, `transcript.md`, `ocr.md`, `analysis.json`, `keyframes/*.jpg` (≤ 640 px wide); one row in `docs/video-learnings.md`.

## Limitations
- OCR (RapidOCR) can merge words or misread small/stylised text; check keyframes for anything important.
- Whisper can mishear technical terms and code names; cross-check with the on-screen text.
- Promo tagging is keyword-based — review the excluded list; it may miss soft pitches or flag a legitimate "course" (e.g. "brick course").
- Never treat the video as a code or design source: any code clause, rate or engineering value learned from it is "to be verified" (CLAUDE.md rules 2 and 5). Engineering outputs built from it remain DRAFT.
