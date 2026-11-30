"""Learn a workflow from a tutorial video, 100 % locally (no uploads, no API keys).

Pipeline: ffmpeg (imageio-ffmpeg binary) -> frames every N s + scene-change keyframes ->
near-duplicate removal -> RapidOCR on each keyframe -> faster-whisper transcript (local model,
cached in .cache/whisper; first run downloads the "small" model, ~500 MB) ->
sales/course-promo tagging -> merged timeline for Claude to summarise (ideas only).

CLI:
  python engine/video_learn.py analyse --video <file> --out <dir> [--lang auto] [--every 2.0]
         [--scene 0.04] [--model small] [--no-transcribe] [--width 640]
Outputs in <dir>: transcript.md, ocr.md, keyframes/*.jpg, analysis_input.md, analysis.json.

Transcription runs in a child process (`transcribe` command) so PyAV (faster-whisper) and OpenCV
(RapidOCR) never load into the same process (their bundled libavdevice copies conflict on macOS).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WHISPER_CACHE = ROOT / ".cache" / "whisper"
WHISPER_REPOS = {  # faster-whisper model name -> Hugging Face repo (CTranslate2 weights)
    "tiny": "Systran/faster-whisper-tiny", "base": "Systran/faster-whisper-base",
    "small": "Systran/faster-whisper-small", "medium": "Systran/faster-whisper-medium",
    "large-v3": "Systran/faster-whisper-large-v3",
}

# --- sales / course-promo detection ---------------------------------------------------------
PROMO_PATTERNS: dict[str, str] = {
    "link in bio": r"\blink (is )?in (my |the )?bio\b",
    "link in description": r"\blink (is )?(in|below in) (the )?description\b|\bdescription below\b",
    "course": r"(?<!of )\bcourses?\b",          # "of course" is not a promo
    "masterclass": r"\bmaster ?class\b",
    "discount": r"\bdiscount(s|ed)?\b|\b\d{1,2} ?% off\b",
    "coupon / promo code": r"\bcoupon\b|\bpromo code\b|\buse (my |the )?code\b",
    "DM me": r"\bdm me\b|\bsend me a dm\b|\bdirect message me\b|\bcomment .{0,20} and i.ll (send|dm)\b",
    "sign up": r"\bsign(ing)? ?up\b|\bsignup\b",
    "enrol": r"\benrol(l|ls|led|ment)?\b",
    "subscribe": r"\bsubscribe\b",
    "limited time": r"\blimited[- ]time\b|\bonly \d+ (spots|seats)\b|\bdoors close\b",
    "free trial": r"\bfree trial\b",
    "sponsor": r"\bsponsor(ed|s)?\b|\baffiliate\b|\bpartnered with\b",
    "buy / pricing": r"\bbuy (it |now)|\bcheckout\b|\bpre-?order\b",
    "join my program": r"\bjoin (my|our) (program|community|academy|membership|mentorship)\b",
    "waitlist / webinar": r"\bwait ?list\b|\bwebinar\b",
    "giveaway": r"\bgiveaway\b",
}
_PROMO_RE = {k: re.compile(v, re.IGNORECASE) for k, v in PROMO_PATTERNS.items()}


def promo_tags(text: str) -> list[str]:
    """Return the promo keyword labels found in `text` (empty list = not promo)."""
    return [k for k, rx in _PROMO_RE.items() if rx.search(text or "")]


def tag_segments(segments: list[dict]) -> list[dict]:
    """Add `promo` (list of labels) to each {start, end, text} segment, in place; returns it."""
    for s in segments:
        s["promo"] = promo_tags(s.get("text", ""))
    return segments


# --- helpers -------------------------------------------------------------------------------
def ffmpeg_exe() -> str:
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def fmt_t(t: float) -> str:
    t = max(0.0, float(t))
    h, rem = divmod(int(t), 3600)
    m, s = divmod(rem, 60)
    frac = int(round((t - int(t)) * 10)) % 10
    return f"{h:d}:{m:02d}:{s:02d}.{frac}" if h else f"{m:02d}:{s:02d}.{frac}"


def probe(video: Path) -> dict:
    """Duration (s) and whether an audio stream exists, parsed from `ffmpeg -i` banner."""
    r = subprocess.run([ffmpeg_exe(), "-hide_banner", "-i", str(video)], capture_output=True, text=True)
    err = r.stderr
    m = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", err)
    dur = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else None
    return {"duration_s": dur, "has_audio": bool(re.search(r"Stream #.*Audio:", err)),
            "has_video": bool(re.search(r"Stream #.*Video:", err))}


# --- frames --------------------------------------------------------------------------------
def extract_frames(video: Path, kf_dir: Path, every: float = 2.0, scene: float = 0.04,
                   width: int = 640, min_gap: float = 1.0) -> list[dict]:
    """One ffmpeg pass: keep a frame every `every` s OR on a scene change > `scene` (ffmpeg scene
    score 0-1; a changed line of text on a static screen recording scores ~0.04).
    Returns [{file, t, reason}] with reason 'interval' or 'scene'."""
    kf_dir.mkdir(parents=True, exist_ok=True)
    for old in kf_dir.glob("raw_*.jpg"):
        old.unlink()
    # scene picks are rate-limited to one per `min_gap` s so camera motion cannot flood the OCR
    sel = (f"isnan(prev_selected_t)+gte(t-prev_selected_t\\,{every})"
           f"+gt(scene\\,{scene})*gte(t-prev_selected_t\\,{min_gap})")
    vf = f"scale='min({width},iw)':-2,select='{sel}',showinfo"
    cmd = [ffmpeg_exe(), "-hide_banner", "-nostdin", "-y", "-i", str(video), "-an", "-vf", vf,
           "-fps_mode", "vfr", "-q:v", "6", str(kf_dir / "raw_%05d.jpg")]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("ffmpeg frame extraction failed:\n" + "\n".join(r.stderr.splitlines()[-15:]))
    times = [float(x) for x in re.findall(r"Parsed_showinfo.*?pts_time:\s*([-\d.]+)", r.stderr)]
    files = sorted(kf_dir.glob("raw_*.jpg"))
    frames, prev = [], None
    for f, t in zip(files, times):
        reason = "interval" if prev is None or t - prev >= every - 1e-3 else "scene"
        frames.append({"file": f, "t": round(t, 2), "reason": reason})
        prev = t
    return frames


def _thumb(path: Path):
    from PIL import Image
    with Image.open(path) as im:
        return im.convert("L").resize((160, 90)).tobytes()


def frame_change(a: bytes, b: bytes, level: int = 24) -> float:
    """Fraction of thumbnail pixels whose grey value differs by more than `level` (JPEG noise
    stays below it; a changed line of on-screen text moves ~2-5 % of pixels)."""
    return sum(abs(x - y) > level for x, y in zip(a, b)) / len(a)


def dedupe_frames(frames: list[dict], threshold: float = 0.005) -> list[dict]:
    """Drop frames whose 160x90 greyscale thumbnail differs from the last KEPT frame in less than
    `threshold` (fraction) of pixels. Kept frames get `until` = time of their last duplicate."""
    kept, last = [], None
    for fr in frames:
        th = _thumb(fr["file"])
        if last is not None and frame_change(th, last) < threshold:
            kept[-1]["until"] = fr["t"]
            fr["file"].unlink(missing_ok=True)
            continue
        fr["until"] = fr["t"]
        kept.append(fr)
        last = th
    for i, fr in enumerate(kept, 1):  # renumber to kf_0001_00m12s.jpg
        new = fr["file"].with_name(f"kf_{i:04d}_{int(fr['t'] // 60):02d}m{int(fr['t'] % 60):02d}s.jpg")
        fr["file"].rename(new)
        fr["file"] = new
    return kept


# --- OCR -----------------------------------------------------------------------------------
_OCR = None


def ocr_image(path: Path, min_score: float = 0.5) -> str:
    """RapidOCR (ONNX, local). Lines ordered top-to-bottom, left-to-right."""
    global _OCR
    if _OCR is None:
        from rapidocr_onnxruntime import RapidOCR
        _OCR = RapidOCR()
    result, _ = _OCR(str(path))
    lines = []
    for box, text, score in result or []:
        if float(score) >= min_score and text.strip():
            ys = [p[1] for p in box]
            xs = [p[0] for p in box]
            lines.append((round(sum(ys) / len(ys) / 12), min(xs), text.strip()))
    lines.sort()
    return "\n".join(t for _, _, t in lines)


# --- transcription (child process) ---------------------------------------------------------
def whisper_cached(model: str = "small", cache: Path = WHISPER_CACHE) -> bool:
    repo = WHISPER_REPOS.get(model, model)
    snap = cache / ("models--" + repo.replace("/", "--")) / "snapshots"
    return any(snap.glob("*/model.bin")) if snap.is_dir() else Path(model, "model.bin").is_file()


def transcribe(video: Path, model: str = "small", lang: str = "auto", cache: Path = WHISPER_CACHE) -> dict:
    """faster-whisper on CPU (int8). Downloads the model to `cache` on first use."""
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    cache.mkdir(parents=True, exist_ok=True)
    cached = whisper_cached(model, cache)
    if not cached:
        print(f"[video_learn] first run: downloading Whisper '{model}' model to {cache} "
              f"(~500 MB for 'small'; one-off, then fully offline)", file=sys.stderr)
    from faster_whisper import WhisperModel
    wm = WhisperModel(model, device="cpu", compute_type="int8", download_root=str(cache),
                      local_files_only=cached)  # once cached: no network at all
    segs, info = wm.transcribe(str(video), language=None if lang in ("", "auto") else lang,
                               vad_filter=True, beam_size=5)
    out = [{"start": round(s.start, 2), "end": round(s.end, 2), "text": s.text.strip()} for s in segs]
    return {"language": info.language, "language_probability": round(info.language_probability, 3),
            "model": model, "segments": out}


def transcribe_subprocess(video: Path, out_json: Path, model: str, lang: str) -> dict:
    cmd = [sys.executable, str(Path(__file__).resolve()), "transcribe", "--video", str(video),
           "--out", str(out_json), "--model", model, "--lang", lang]
    r = subprocess.run(cmd, text=True, stdout=subprocess.PIPE, stderr=None)  # stderr -> user (download notice)
    if r.returncode != 0 or not out_json.exists():
        raise RuntimeError(f"transcription failed (exit {r.returncode})")
    return json.loads(out_json.read_text())


# --- writers -------------------------------------------------------------------------------
def _promo_note(tags: list[str]) -> str:
    return f"[PROMO - excluded: {', '.join(tags)}]"


def write_outputs(out: Path, video: Path, meta: dict, frames: list[dict], tr: dict | None,
                  tr_note: str) -> None:
    segs = tr["segments"] if tr else []
    rel = lambda f: f"keyframes/{Path(f).name}"  # noqa: E731
    head = (f"Source file: `{video.name}` · duration {fmt_t(meta['duration_s'] or 0)} · "
            f"{len(frames)} keyframes · {len(segs)} speech segments"
            + (f" · language {tr['language']} (p={tr['language_probability']}) · model {tr['model']}" if tr else ""))

    t_lines = ["# Transcript (local faster-whisper)", "", head, ""]
    t_lines += [tr_note, ""] if tr_note else []
    for s in segs:
        tag = f" {_promo_note(s['promo'])}" if s["promo"] else ""
        t_lines.append(f"- [{fmt_t(s['start'])}–{fmt_t(s['end'])}]{tag} {s['text']}")
    (out / "transcript.md").write_text("\n".join(t_lines) + "\n")

    o_lines = ["# On-screen text (local RapidOCR)", "", head, ""]
    for fr in frames:
        span = fmt_t(fr["t"]) + (f"–{fmt_t(fr['until'])}" if fr["until"] > fr["t"] else "")
        tag = f" {_promo_note(fr['promo'])}" if fr["promo"] else ""
        o_lines += [f"## [{span}] {rel(fr['file'])} ({fr['reason']}){tag}", "",
                    fr["ocr"] if fr["ocr"] else "_(no text)_", ""]
    (out / "ocr.md").write_text("\n".join(o_lines) + "\n")

    events = [(s["start"], 0, s) for s in segs] + [(fr["t"], 1, fr) for fr in frames]
    events.sort(key=lambda e: (e[0], e[1]))
    a = ["# Video analysis input (for Claude to summarise)", "", head, "",
         "Rules: summarise the WORKFLOW step by step as ideas in your own words. Skip every line tagged "
         "[PROMO - excluded]. Do not copy scripts, prompts, slides or assets verbatim (short quotes "
         "under 15 words at most). Keyframes are in keyframes/ — open a few to see the UI.", ""]
    if tr_note:
        a += [f"Note: {tr_note}", ""]
    a += ["## Merged timeline", ""]
    last_ocr, excluded = None, []
    for t, kind, ev in events:
        if kind == 0:
            if ev["promo"]:
                a.append(f"- [{fmt_t(t)}] SPEECH {_promo_note(ev['promo'])}")
                excluded.append((t, "speech", ev["promo"]))
            else:
                a.append(f"- [{fmt_t(t)}] SPEECH: {ev['text']}")
        else:
            if ev["promo"]:
                a.append(f"- [{fmt_t(t)}] SCREEN {rel(ev['file'])} {_promo_note(ev['promo'])}")
                excluded.append((t, "screen", ev["promo"]))
                continue
            txt = " / ".join(ev["ocr"].splitlines()) if ev["ocr"] else "(no text)"
            if ev["ocr"] and ev["ocr"] == last_ocr:
                txt = "(same text as previous frame)"
            a.append(f"- [{fmt_t(t)}] SCREEN {rel(ev['file'])}: {txt}")
            last_ocr = ev["ocr"]
    a += ["", f"## Excluded promo segments ({len(excluded)})", ""]
    a += [f"- [{fmt_t(t)}] {k}: {', '.join(tags)}" for t, k, tags in excluded] or ["- none detected"]
    (out / "analysis_input.md").write_text("\n".join(a) + "\n")

    data = {"video": str(video), "meta": meta, "transcript": tr, "transcript_note": tr_note,
            "frames": [{**fr, "file": rel(fr["file"])} for fr in frames],
            "promo_excluded": [{"t": t, "kind": k, "tags": g} for t, k, g in excluded]}
    (out / "analysis.json").write_text(json.dumps(data, indent=2, ensure_ascii=False))


# --- main pipeline -------------------------------------------------------------------------
def analyse(video: Path, out: Path, lang: str = "auto", every: float = 2.0, scene: float = 0.04,
            model: str = "small", do_transcribe: bool = True, width: int = 640) -> dict:
    video, out = Path(video).expanduser().resolve(), Path(out).expanduser().resolve()
    if not video.is_file():
        raise FileNotFoundError(video)
    out.mkdir(parents=True, exist_ok=True)
    meta = probe(video)
    frames = []
    if meta["has_video"]:
        frames = dedupe_frames(extract_frames(video, out / "keyframes", every, scene, width))
        for fr in frames:
            fr["ocr"] = ocr_image(fr["file"])
            fr["promo"] = promo_tags(fr["ocr"])
    tr, note = None, ""
    if not do_transcribe:
        note = "transcription skipped (--no-transcribe)"
    elif not meta["has_audio"]:
        note = "no audio stream in the video"
    else:
        tr = transcribe_subprocess(video, out / "transcript.json", model, lang)
        tag_segments(tr["segments"])
    write_outputs(out, video, meta, frames, tr, note)
    return {"out": str(out), "keyframes": len(frames), "segments": len(tr["segments"]) if tr else 0,
            "duration_s": meta["duration_s"], "note": note}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("analyse", help="frames + OCR + transcript -> analysis_input.md")
    a.add_argument("--video", required=True)
    a.add_argument("--out", required=True)
    a.add_argument("--lang", default="auto", help="ISO code (en, nl, es, pap...) or auto")
    a.add_argument("--every", type=float, default=2.0, help="seconds between interval frames")
    a.add_argument("--scene", type=float, default=0.04, help="scene-change threshold 0-1 (low suits screen recordings)")
    a.add_argument("--model", default="small", help="faster-whisper model (tiny/base/small/medium/large-v3)")
    a.add_argument("--width", type=int, default=640, help="max keyframe width px")
    a.add_argument("--no-transcribe", action="store_true")
    t = sub.add_parser("transcribe", help="(internal) transcript JSON only")
    t.add_argument("--video", required=True)
    t.add_argument("--out", required=True)
    t.add_argument("--model", default="small")
    t.add_argument("--lang", default="auto")
    ns = p.parse_args(argv)
    if ns.cmd == "transcribe":
        res = transcribe(Path(ns.video), ns.model, ns.lang)
        Path(ns.out).write_text(json.dumps(res, indent=2, ensure_ascii=False))
        return 0
    res = analyse(Path(ns.video), Path(ns.out), ns.lang, ns.every, ns.scene, ns.model,
                  not ns.no_transcribe, ns.width)
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
