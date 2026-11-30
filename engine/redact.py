"""redact.py — keep client personal data out of the conversation.

  ca redact mask <file> [--out masked.txt] [--map logs/pii/<project>.json]
      Replace e-mails, phone numbers, ID/passport numbers, IBAN/bank numbers and listed names with tokens
      like [EMAIL_1], [PHONE_1], [CLIENT_1]. Prints the masked text (or writes --out). The real values are
      stored ONLY in the local map file (git-ignored, never shown).
  ca redact unmask <file> --map <map.json> --out <file>
      Put the real values back into an output file written to disk (never print it).
  ca redact names add "Jan de Vries" --map <map.json>
      Register client names so they are masked too.

Regex detection is a safety net, not a guarantee: review masked text before sharing.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MAP = ROOT / "logs" / "pii" / "default.json"
PATTERNS = [  # (kind, regex) — order matters: most specific first
    ("EMAIL", r"[\w.+-]+@[\w-]+\.[\w.-]+"),
    ("IBAN", r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b"),
    ("PHONE", r"(?<!\w)(?:\+\d{1,3}[\s-]?)?(?:\(?\d{2,4}\)?[\s-]?)?\d{3}[\s-]?\d{4}(?!\w)"),
    ("ID", r"\b(?:passport|paspoort|ID|cedula|sedula|BSN)[\s:#nro.]*([A-Z0-9]{6,12})\b"),
    ("ACCOUNT", r"\b(?:account|rekening|acct)[\s:#nro.]*(\d[\d\s-]{6,20}\d)\b"),
]


def load_map(path: Path) -> dict:
    return json.loads(path.read_text()) if path.exists() else {"names": [], "tokens": {}}


def save_map(path: Path, m: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(m, indent=1, ensure_ascii=False))
    try:
        path.chmod(0o600)
    except OSError:
        pass


def _token(m: dict, kind: str, value: str) -> str:
    rev = {v: k for k, v in m["tokens"].items()}
    if value in rev:
        return rev[value]
    n = 1 + sum(1 for k in m["tokens"] if k.startswith(f"[{kind}_"))
    tok = f"[{kind}_{n}]"
    m["tokens"][tok] = value
    return tok


def mask(text: str, m: dict) -> str:
    for name in sorted(m.get("names", []), key=len, reverse=True):
        text = re.sub(re.escape(name), lambda mm: _token(m, "CLIENT", mm.group(0)), text, flags=re.I)
    for kind, pat in PATTERNS:
        def rep(mm, kind=kind):
            val = mm.group(1) if mm.groups() else mm.group(0)
            return mm.group(0).replace(val, _token(m, kind, val))
        text = re.sub(pat, rep, text, flags=re.I if kind in ("ID", "ACCOUNT") else 0)
    return text


def unmask(text: str, m: dict) -> str:
    for tok, val in sorted(m["tokens"].items(), key=lambda kv: -len(kv[0])):
        text = text.replace(tok, val)
    return text


def _read(path: Path) -> str:
    if path.suffix.lower() in (".xlsx", ".xlsm", ".csv"):
        import pandas as pd
        frames = pd.read_excel(path, sheet_name=None, header=None) if path.suffix.lower() != ".csv" else {"csv": pd.read_csv(path, header=None)}
        return "\n".join(f"## {n}\n" + df.to_csv(index=False, header=False) for n, df in frames.items())
    if path.suffix.lower() == ".pdf":
        import pymupdf
        return "\n".join(p.get_text() for p in pymupdf.open(path))
    if path.suffix.lower() == ".docx":
        import docx
        return "\n".join(p.text for p in docx.Document(path).paragraphs)
    return path.read_text(errors="ignore")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    a1 = sub.add_parser("mask"); a1.add_argument("file"); a1.add_argument("--out"); a1.add_argument("--map")
    a2 = sub.add_parser("unmask"); a2.add_argument("file"); a2.add_argument("--map", required=True); a2.add_argument("--out", required=True)
    a3 = sub.add_parser("names"); a3.add_argument("action", choices=["add"]); a3.add_argument("name"); a3.add_argument("--map")
    a = p.parse_args(argv)
    mp = Path(a.map) if getattr(a, "map", None) else DEFAULT_MAP
    m = load_map(mp)
    if a.cmd == "names":
        if a.name not in m["names"]:
            m["names"].append(a.name)
        save_map(mp, m)
        print(f"registered 1 name (map: {mp})")
        return 0
    text = _read(Path(a.file))
    if a.cmd == "mask":
        out = mask(text, m)
        save_map(mp, m)
        if a.out:
            Path(a.out).write_text(out)
            print(f"masked → {a.out} ({len(m['tokens'])} tokens in map {mp})")
        else:
            print(out[:20000] + ("\n… (truncated; use --out)" if len(out) > 20000 else ""))
        return 0
    Path(a.out).write_text(unmask(text, m))
    print(f"unmasked → {a.out} (real values written to disk only)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
