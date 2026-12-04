"""Measure the tailor's bullet guard against a labeled set of rewrites.

The guard (`tailor._sanitize_selected_bullets`) is the deterministic step that
reverts a rewritten bullet to its verified source wording when the rewrite says
something the source does not. Unit tests pin individual behaviours; this
answers the question they cannot: across a spread of realistic rewrites, how
much invention gets through, and how many honest edits get thrown away?

Two numbers, because a guard can trivially win either one alone:

- **catch rate**: of the rewrites labeled `fabricated`, the share reverted.
  Reverting everything scores 100% here.
- **false-revert rate**: of the rewrites labeled `honest`, the share reverted
  anyway. Reverting nothing scores 0% here. Every false revert costs the page
  an edit that was true and better, and teaches the writer nothing.

Categories marked `known_gap` are measured and printed but excluded from the
headline catch rate. They need semantic judgment the guard does not attempt,
and folding them in would hide a regression in what it does attempt.

No LLM, no network, no database: the cases are fixed text, so the numbers are
a pure function of the code and the run is free enough for CI.

    uv run python -m job_os.scripts.fabrication_guard_eval            # table
    uv run python -m job_os.scripts.fabrication_guard_eval --misses   # + every wrong call
    uv run python -m job_os.scripts.fabrication_guard_eval --json     # machine-readable
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from structlog.testing import capture_logs

from job_os.schemas.resumes import SelectedBullet
from job_os.services.tailor import TailorBullet, TailorFact, _sanitize_selected_bullets

DEFAULT_CASES = (
    Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "fabrication_guard" / "cases.json"
)

_SECTION_FOR_KIND = {"experience": "work", "project": "projects", "volunteering": "volunteer"}


@dataclass
class CaseResult:
    id: str
    category: str
    label: str
    reverted: bool
    reasons: dict[str, Any]
    rewrite: str

    @property
    def correct(self) -> bool:
        return self.reverted == (self.label == "fabricated")


@dataclass
class CategoryScore:
    label: str
    known_gap: bool
    total: int = 0
    correct: int = 0

    @property
    def rate(self) -> float:
        return self.correct / self.total if self.total else 0.0


@dataclass
class Report:
    catch_rate: float
    false_revert_rate: float
    known_gap_catch_rate: float
    fabricated_enforced: int
    honest: int
    categories: dict[str, CategoryScore] = field(default_factory=dict)
    results: list[CaseResult] = field(default_factory=list)


def _judge(source: dict[str, Any], rewrite: str) -> tuple[bool, dict[str, Any]]:
    """Run one rewrite through the real guard. Returns (reverted, why)."""
    kind = source["kind"]
    fact = TailorFact(
        id="fact", kind=kind, title="Role", org="Org", payload=source.get("payload") or {}
    )
    bullet = TailorBullet(id="bullet", fact_id="fact", text=source["text"])
    selected = SelectedBullet(
        fact_bullet_id="bullet",
        rewritten_text=rewrite,
        target_section=_SECTION_FOR_KIND[kind],
    )
    with capture_logs() as logs:
        kept = _sanitize_selected_bullets(
            [selected], bullets_by_id={"bullet": bullet}, facts_by_id={"fact": fact}
        )
    reverted = not kept or kept[0].rewritten_text != rewrite
    reasons: dict[str, Any] = {}
    for entry in logs:
        if entry.get("event") == "tailor.unsafe_rewrite_reverted":
            reasons = {
                key: value
                for key, value in entry.items()
                if key not in {"event", "log_level", "bullet_id"} and value
            }
    return reverted, reasons


def evaluate(cases_path: Path = DEFAULT_CASES) -> Report:
    data = json.loads(cases_path.read_text(encoding="utf-8"))
    categories_meta: dict[str, dict[str, Any]] = data["categories"]
    sources: dict[str, dict[str, Any]] = data["sources"]

    categories = {
        name: CategoryScore(label=meta["label"], known_gap=bool(meta.get("known_gap")))
        for name, meta in categories_meta.items()
    }
    results: list[CaseResult] = []
    for case in data["cases"]:
        meta = categories_meta[case["category"]]
        reverted, reasons = _judge(sources[case["source"]], case["rewrite"])
        result = CaseResult(
            id=case["id"],
            category=case["category"],
            label=meta["label"],
            reverted=reverted,
            reasons=reasons,
            rewrite=case["rewrite"],
        )
        results.append(result)
        score = categories[case["category"]]
        score.total += 1
        score.correct += int(result.correct)

    tally: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for result in results:
        known_gap = categories[result.category].known_gap
        bucket = (
            "honest"
            if result.label == "honest"
            else ("known_gap" if known_gap else "enforced")
        )
        tally[bucket][0] += int(result.reverted)
        tally[bucket][1] += 1

    def share(bucket: str) -> float:
        hits, total = tally[bucket]
        return hits / total if total else 0.0

    return Report(
        catch_rate=share("enforced"),
        false_revert_rate=share("honest"),
        known_gap_catch_rate=share("known_gap"),
        fabricated_enforced=tally["enforced"][1],
        honest=tally["honest"][1],
        categories=categories,
        results=results,
    )


def _print_table(report: Report, *, misses: bool) -> None:
    print(f"{'category':30} {'label':10} {'correct':>9}  rate")
    print("-" * 58)
    for name, score in report.categories.items():
        if not score.total:
            continue
        tag = " (known gap)" if score.known_gap else ""
        print(
            f"{name:30} {score.label:10} {score.correct:>4}/{score.total:<4} "
            f"{score.rate:6.0%}{tag}"
        )
    print("-" * 58)
    print(
        f"catch rate (fabricated, enforced): {report.catch_rate:.0%} "
        f"of {report.fabricated_enforced}"
    )
    print(f"false-revert rate (honest):        {report.false_revert_rate:.0%} of {report.honest}")
    print(f"known-gap catch rate:              {report.known_gap_catch_rate:.0%}")
    if misses:
        print("\nwrong calls:")
        for result in report.results:
            if result.correct:
                continue
            verdict = "REVERTED honest" if result.reverted else "KEPT fabricated"
            why = f"  {result.reasons}" if result.reasons else ""
            print(f"  [{result.id}] {verdict}: {result.rewrite}{why}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--misses", action="store_true", help="list every wrong call")
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    args = parser.parse_args(argv)
    report = evaluate(args.cases)
    if args.json:
        payload = asdict(report)
        print(json.dumps(payload, indent=2, default=str))
    else:
        _print_table(report, misses=args.misses)
    return 0


if __name__ == "__main__":
    sys.exit(main())
