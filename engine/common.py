"""Shared helpers for every Toolkit engine module.

Conventions (all modules):
- SI units only. Variable names carry units: L_m, w_kN_per_m, M_kNm, fck_MPa, As_mm2.
- Code family is "EC" (Eurocodes) or "US" (ACI/ASCE/AISC/IBC); never mixed in one design.
- Every result is a CalcResult with inputs, assumptions, steps, checks and a verdict.
- Code clauses are cited only if verified; otherwise use UNVERIFIED.
"""
from __future__ import annotations

import csv
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
DRAFT_STAMP = ("DRAFT — must be reviewed and sealed by a licensed professional "
               "engineer before construction.")
UNVERIFIED = "clause to be verified"
FAMILIES = ("EC", "US")


def check_family(family: str) -> str:
    if family not in FAMILIES:
        raise ValueError(f"code family must be one of {FAMILIES}, got {family!r}")
    return family


def verdict(utilization: float, check_band: float = 0.95) -> str:
    """PASS below check_band, CHECK up to 1.0, FAIL above."""
    if utilization > 1.0:
        return "FAIL"
    return "CHECK" if utilization > check_band else "PASS"


@dataclass
class Check:
    name: str
    demand: float
    capacity: float
    unit: str
    clause: str = UNVERIFIED

    @property
    def utilization(self) -> float:
        return self.demand / self.capacity if self.capacity else float("inf")

    @property
    def verdict(self) -> str:
        return verdict(self.utilization)


@dataclass
class CalcResult:
    title: str
    family: str
    inputs: dict
    assumptions: list[str] = field(default_factory=list)
    steps: list[str] = field(default_factory=list)   # "M_Ed = w L^2/8 = 45.0 kNm"
    checks: list[Check] = field(default_factory=list)
    outputs: dict = field(default_factory=dict)
    required_inputs: list[str] = field(default_factory=list)
    stamp: str = DRAFT_STAMP

    @property
    def verdict(self) -> str:
        """CHECK if inputs are missing; INFO if the result carries no checks (informational
        output such as a take-off, schedule or load value); else the worst check verdict."""
        if self.required_inputs:
            return "CHECK"
        if not self.checks:
            return "INFO"
        order = {"PASS": 0, "CHECK": 1, "FAIL": 2}
        return max((c.verdict for c in self.checks), key=order.get)

    def add_assumptions(self, items) -> "CalcResult":
        """Append user-supplied assumptions (e.g. the input JSON's top-level 'assumptions')."""
        for a in items or []:
            if a not in self.assumptions:
                self.assumptions.append(a)
        return self

    def to_dict(self) -> dict:
        d = asdict(self)
        d["verdict"] = self.verdict
        for c, cd in zip(self.checks, d["checks"]):
            cd["utilization"] = round(c.utilization, 3)
            cd["verdict"] = c.verdict
        return d

    def to_markdown(self) -> str:
        lines = [f"# {self.title}", f"_{self.stamp}_", "", f"Code family: {self.family}", "",
                 "## Inputs"] + [f"- {k}: {v}" for k, v in self.inputs.items()]
        lines += ["", "## Assumptions"] + [f"- {a}" for a in self.assumptions or ["none stated"]]
        if self.required_inputs:
            lines += ["", "## Required inputs"] + [f"- {r}" for r in self.required_inputs]
        lines += ["", "## Calculation"] + [f"- {s}" for s in self.steps]
        lines += ["", "## Checks", "| Check | Demand | Capacity | Unit | Util. | Verdict | Clause |",
                  "|---|---|---|---|---|---|---|"]
        lines += [f"| {c.name} | {c.demand:.3g} | {c.capacity:.3g} | {c.unit} | {c.utilization:.2f} | "
                  f"{c.verdict} | {c.clause} |" for c in self.checks]
        if not self.checks:
            lines += ["", "No design checks in this result (informational output)."]
        lines += ["", f"**Overall verdict: {self.verdict}**", "", f"_{self.stamp}_"]
        return "\n".join(lines)

    def save(self, out_dir: Path, stem: str) -> Path:
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / f"{stem}.json").write_text(json.dumps(self.to_dict(), indent=2))
        md = out_dir / f"{stem}.md"
        md.write_text(self.to_markdown())
        return md


def read_csv(name: str) -> list[dict]:
    with open(DATA / name, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def fx_rate(base: str = "USD", quote: str = "XCG") -> float:
    """Exchange rate from data/exchange_rates.csv (never hardcoded)."""
    for row in read_csv("exchange_rates.csv"):
        if row["base"] == base and row["quote"] == quote:
            return float(row["rate"])
    raise KeyError(f"no {base}->{quote} rate in data/exchange_rates.csv")


def usd_xcg(amount_usd: float) -> dict:
    return {"USD": round(amount_usd, 2), "XCG": round(amount_usd * fx_rate(), 2)}


def load_input_with_assumptions(path) -> tuple[dict, list[str]]:
    """Read a CLI input JSON and split off user assumptions.

    Returns (params, assumptions). Top-level keys starting with '_' are metadata (notes, DRAFT)
    and are dropped. The optional top-level key "assumptions" (list of strings, or one string)
    is removed from params so it never reaches the calculation functions; the CLI appends it to
    result.assumptions after the calculation (CalcResult.add_assumptions).
    """
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    extra: list[str] = []
    if isinstance(data, dict):
        raw = data.get("assumptions")
        if isinstance(raw, str):
            raw = [raw]
        if raw is not None:
            if not isinstance(raw, list) or not all(isinstance(a, str) for a in raw):
                raise ValueError("input key 'assumptions' must be a list of strings")
            extra = list(raw)
        data = {k: v for k, v in data.items()
                if not str(k).startswith("_") and k != "assumptions"}
    return data, extra


def load_input(path) -> dict:
    """Read a CLI input JSON without metadata ('_' keys) or the top-level 'assumptions' list
    (use load_input_with_assumptions to get that list)."""
    return load_input_with_assumptions(path)[0]


def add_name_arg(parser) -> None:
    """Add the optional `--name <stem>` CLI flag (output file stem; default unchanged)."""
    parser.add_argument("--name", default=None, metavar="STEM",
                        help="output file stem (default: the command's standard name); lets "
                             "several results live in one folder")
