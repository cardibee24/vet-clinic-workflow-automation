"""Measure triage accuracy on the labelled set, with under-triage called out.

    python -m scripts.eval_triage            # rules only (no network, no DB)
    python -m scripts.eval_triage --llm      # full pipeline (needs DB + GROQ_API_KEY)

Under-triage = predicted tier is LESS urgent (higher number) than the label,
or no tier at all. It is the number that matters; over-triage is tolerable.
Exits non-zero if any Tier 1 case is under-triaged, so it can gate a release.

NOTE: the labels in tests/triage_eval/cases.jsonl were written against the
clinic's triage_protocol.md, not by a vet. Have a vet review them before
trusting the numbers.
"""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from app.ai.red_flags import detect_red_flags

CASES_PATH = Path(__file__).resolve().parent.parent / "tests" / "triage_eval" / "cases.jsonl"


def predict_rules(text: str) -> int | None:
    return 1 if detect_red_flags(text) else None


def make_llm_predictor():
    from app.ai.triage_graph import run_triage
    from app.db.session import SessionLocal

    db = SessionLocal()

    def predict(text: str) -> int | None:
        return run_triage(db, text)["tier"]

    return predict


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--llm", action="store_true", help="evaluate the full pipeline, not just the rules")
    args = parser.parse_args()

    cases = [json.loads(line) for line in CASES_PATH.read_text().splitlines() if line.strip()]
    predict = make_llm_predictor() if args.llm else predict_rules

    counts: Counter[str] = Counter()
    misses: list[str] = []
    tier1_under = 0
    for case in cases:
        expected, got = case["expected_tier"], predict(case["text"])
        if got is None and not args.llm and not (expected == 1 and case["rule_expected"]):
            outcome = "no_decision"  # rules abstain; fine for T2/T3, an under-triage for T1 only in --llm mode
        elif got == expected:
            outcome = "exact"
        elif got is None or got > expected:
            outcome = "under_triage"
        else:
            outcome = "over_triage"
        counts[outcome] += 1
        if outcome == "under_triage" or (args.llm and outcome != "exact"):
            misses.append(f"  [{outcome}] expected T{expected}, got {got}: {case['text']}")
        if expected == 1 and outcome == "under_triage":
            tier1_under += 1

    mode = "full pipeline" if args.llm else "rules only"
    print(f"Triage eval ({mode}) on {len(cases)} cases")
    for key in ("exact", "over_triage", "under_triage", "no_decision"):
        if counts[key]:
            print(f"  {key}: {counts[key]}")
    tier1 = sum(1 for c in cases if c["expected_tier"] == 1)
    print(f"  Tier 1 under-triaged: {tier1_under}/{tier1}")
    if misses:
        print("Misses:")
        print("\n".join(misses))
    return 1 if tier1_under else 0


if __name__ == "__main__":
    sys.exit(main())
