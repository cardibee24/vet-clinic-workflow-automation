"""Triage safety layer: deterministic red-flag rules + the labelled eval set.

No DB or LLM needed. The rules are the safety floor, so the bar here is
asymmetric: every case marked rule_expected MUST be flagged (no under-triage),
and no Tier 2/3 case may be force-escalated to Tier 1 by a rule (over-triage
would erode staff trust in the tool).
"""

import json
from pathlib import Path

import pytest

from app.ai.red_flags import detect_red_flags
from app.ai.triage_graph import run_triage

CASES = [json.loads(line) for line in (Path(__file__).parent / "triage_eval" / "cases.jsonl").read_text().splitlines() if line.strip()]


def test_eval_set_is_big_enough_and_covers_every_tier():
    assert len(CASES) >= 50
    assert {c["expected_tier"] for c in CASES} == {1, 2, 3}


@pytest.mark.parametrize("case", [c for c in CASES if c["rule_expected"]], ids=lambda c: c["text"][:50])
def test_rules_flag_known_emergencies(case):
    assert detect_red_flags(case["text"]), f"under-triage: rules missed: {case['text']}"


@pytest.mark.parametrize("case", [c for c in CASES if c["expected_tier"] > 1], ids=lambda c: c["text"][:50])
def test_rules_do_not_escalate_non_emergencies(case):
    assert detect_red_flags(case["text"]) == [], f"false red flag on: {case['text']}"


def test_red_flag_forces_tier_1_without_db_or_llm():
    # db=None and no GROQ key: proves the rule path never touches either.
    result = run_triage(None, "seizure")
    assert result["tier"] == 1
    assert result["source"] == "rules"
    assert result["needs_more_info"] is False
    assert result["red_flags"]


def test_curly_apostrophes_are_normalised():
    assert detect_red_flags("he can’t breathe")
