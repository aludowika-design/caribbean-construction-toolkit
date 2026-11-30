"""Tests for engine/video_learn.py with a tiny synthetic video (Pillow frames + 440 Hz sine tone,
encoded by the imageio-ffmpeg binary). No network; transcription only if the Whisper model is
already cached in .cache/whisper (otherwise skipped)."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from engine import video_learn as vl

ROOT = Path(__file__).resolve().parents[1]
PHRASE_1, PHRASE_2 = "OPEN THE MODEL", "EXPORT QUANTITIES"


def _norm(s: str) -> str:  # RapidOCR may drop spaces between words
    return "".join(s.split()).upper()


@pytest.fixture(scope="module")
def video(tmp_path_factory) -> Path:
    from PIL import Image, ImageDraw, ImageFont
    d = tmp_path_factory.mktemp("vid")
    font = ImageFont.load_default(size=40)
    for i, text in enumerate([PHRASE_1] * 3 + [PHRASE_2] * 3):  # 1 frame/s, cut at t = 3 s
        im = Image.new("RGB", (640, 360), "white")
        ImageDraw.Draw(im).text((30, 150), text, fill="black", font=font)
        im.save(d / f"f_{i:03d}.png")
    mp4 = d / "tutorial.mp4"
    subprocess.run([vl.ffmpeg_exe(), "-y", "-loglevel", "error", "-framerate", "1",
                    "-i", str(d / "f_%03d.png"), "-f", "lavfi", "-i", "sine=frequency=440:duration=6",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", "10", "-c:a", "aac", "-shortest",
                    str(mp4)], check=True)
    return mp4


@pytest.fixture(scope="module")
def analysed(video, tmp_path_factory):
    out = tmp_path_factory.mktemp("out")
    res = vl.analyse(video, out, every=2.0, do_transcribe=False)
    return out, res


def test_probe(video):
    m = vl.probe(video)
    assert m["has_video"] and m["has_audio"]
    assert m["duration_s"] == pytest.approx(6.0, abs=0.3)


def test_frames_scene_change_and_dedupe(analysed):
    out, res = analysed
    data = json.loads((out / "analysis.json").read_text())
    frames = data["frames"]
    # interval frames at 0,2,4 + scene frame at 3; 2 is a duplicate of 0 and 5 of 3 -> 2 kept
    assert res["keyframes"] == len(frames) == 2
    assert frames[0]["t"] == pytest.approx(0.0) and frames[0]["until"] == pytest.approx(2.0)
    assert frames[1]["t"] == pytest.approx(3.0, abs=0.15) and frames[1]["reason"] == "scene"
    jpgs = sorted((out / "keyframes").glob("kf_*.jpg"))
    assert len(jpgs) == 2 and not list((out / "keyframes").glob("raw_*.jpg"))
    assert all(f.stat().st_size < 150_000 for f in jpgs)  # small


def test_ocr_finds_phrases(analysed):
    out, _ = analysed
    frames = json.loads((out / "analysis.json").read_text())["frames"]
    assert _norm(PHRASE_1) in _norm(frames[0]["ocr"])
    assert _norm(PHRASE_2) in _norm(frames[1]["ocr"])
    assert _norm(PHRASE_1) in _norm((out / "ocr.md").read_text())


def test_output_files(analysed):
    out, _ = analysed
    for name in ("transcript.md", "ocr.md", "analysis_input.md", "analysis.json"):
        assert (out / name).is_file(), name
    a = (out / "analysis_input.md").read_text()
    assert "## Merged timeline" in a and "SCREEN keyframes/kf_0001" in a
    assert "transcription skipped" in a


def test_promo_tags():
    assert vl.promo_tags("Grab the link in bio for 20% off") == ["link in bio", "discount"]
    assert "course" in vl.promo_tags("My full course covers this")
    assert vl.promo_tags("Of course, now export the quantities to Excel.") == []
    assert "DM me" in vl.promo_tags("DM me the word BIM")
    assert "sign up" in vl.promo_tags("sign up before Friday")
    assert vl.promo_tags("Select the slab and set the thickness to 200 mm") == []


def test_promo_segments_excluded_from_timeline(tmp_path):
    segs = vl.tag_segments([
        {"start": 0.0, "end": 4.0, "text": "First open the IFC model in the viewer."},
        {"start": 4.0, "end": 8.0, "text": "Want the templates? Link in bio, use code BIM20 for a discount."},
        {"start": 8.0, "end": 12.0, "text": "Of course, then export the schedule to Excel."},
    ])
    assert [bool(s["promo"]) for s in segs] == [False, True, False]
    tr = {"language": "en", "language_probability": 0.99, "model": "test", "segments": segs}
    vl.write_outputs(tmp_path, Path("demo.mp4"), {"duration_s": 12.0}, [], tr, "")
    a = (tmp_path / "analysis_input.md").read_text()
    assert "open the IFC model" in a and "export the schedule" in a
    assert "BIM20" not in a and "[PROMO - excluded: link in bio" in a
    assert "## Excluded promo segments (1)" in a
    assert "[PROMO - excluded" in (tmp_path / "transcript.md").read_text()  # kept for audit


def test_cli_no_transcribe(video, tmp_path):
    r = subprocess.run([sys.executable, str(ROOT / "engine" / "video_learn.py"), "analyse",
                        "--video", str(video), "--out", str(tmp_path / "o"), "--no-transcribe"],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["keyframes"] == 2


@pytest.mark.skipif(not vl.whisper_cached("small"),
                    reason="Whisper 'small' model not cached in .cache/whisper (first real run downloads ~500 MB)")
def test_transcription_runs(video, tmp_path):
    tr = vl.transcribe_subprocess(video, tmp_path / "t.json", "small", "en")
    assert tr["model"] == "small" and isinstance(tr["segments"], list)  # sine tone: few or no words
