"""Deterministic Tier-1 red-flag rules.

These run BEFORE the LLM and force Tier 1 whatever the model would say (and
still work when the model/API is down). They mirror the Tier 1 list in
knowledge/triage_protocol.md; if that protocol changes, change this too.

Deliberately biased toward over-triage: a false Tier 1 costs a vet a glance,
a missed one can cost a life. So there is no negation handling ("no seizures"
still flags) - staff confirm and can downgrade.
"""

import re

DISCLAIMER = (
    "Decision support only - not a diagnosis. Clinic staff must confirm the urgency "
    "tier before acting on it."
)

_INGESTED = r"(ate|eaten|eating|swallowed|ingested|licked|got into|chewed)"
_TOXINS = (
    r"(antifreeze|rat poison|rodenticide|bleach|pills?|medication|medicine|ibuprofen|"
    r"paracetamol|acetaminophen|tylenol|xylitol|chocolate|grapes|raisins|lil(y|ies)|"
    r"batter(y|ies)|detergent|pesticide|insecticide|snail bait|mushrooms?)"
)

# (label, compiled regex). Labels are shown to staff.
_RULES: list[tuple[str, re.Pattern[str]]] = [
    (
        "Seizure / convulsions",
        re.compile(r"\b(seiz\w*|convuls\w*|fitting|having (a )?fits?|had (a )?fits?)\b"),
    ),
    (
        "Collapse / unresponsive",
        re.compile(
            r"\b(collaps\w*|unresponsive|unconscious|not responding|won'?t wake|wont wake|"
            r"can'?t wake|cant wake|passed out|fainted|not moving at all)\b"
        ),
    ),
    (
        "Breathing difficulty",
        re.compile(
            r"(can'?t breathe|cannot breathe|cant breathe|not breathing|stopped breathing|"
            r"trouble breathing|difficulty breathing|difficult to breathe|struggling to breathe|"
            r"hard to breathe|labou?red breathing|gasping|open[- ]mouth breathing|"
            r"breathing with (his|her|its) mouth open|blue (gums|tongue|lips)|choking)"
        ),
    ),
    (
        "Suspected poisoning / toxin",
        re.compile(
            r"(poison\w*|toxic|toxin|overdos\w*|"
            + _INGESTED
            + r"\b.{0,40}\b"
            + _TOXINS
            + r")"
        ),
    ),
    (
        "Major trauma",
        re.compile(
            r"(hit by (a |an )?(car|vehicle|truck|motorbike|bike|bus)|struck by (a |an )?(car|vehicle)|"
            r"run over|ran over|fell (from|off) (a |the |an |our |my )?(\w+ ){0,3}(balcony|window|roof|height|ledge|tree)|"
            r"fall from (a |the )?(\w+ ){0,3}(balcony|window|roof|height)|"
            r"attacked by (a |another )?(dog|animal)|major trauma|hit by a car)"
        ),
    ),
    (
        "Active / uncontrolled bleeding",
        re.compile(
            r"(uncontrolled bleeding|bleeding (heavily|profusely|a lot|badly|everywhere)|"
            r"(won'?t|wont|will not|doesn'?t|not) stop bleeding|bleeding (and )?(won'?t|wont) stop|"
            r"blood (everywhere|pouring|gushing)|hemorrhag\w*|haemorrhag\w*|spurting)"
        ),
    ),
    (
        "Possible bloat / GDV",
        re.compile(
            r"(bloat\w*|(distended|swollen|hard|tight|enlarged) (abdomen|belly|stomach|tummy)|"
            r"(abdomen|belly|stomach|tummy) (is |looks )?(distended|swollen|bloated)|"
            r"(retching|dry[- ]?heav\w*|trying to vomit).{0,40}(nothing|unproductive|nothing comes|no vomit)|"
            r"unproductive (retching|vomiting))"
        ),
    ),
]


def _normalise(text: str) -> str:
    return text.lower().replace("’", "'").replace("‘", "'")


def detect_red_flags(symptoms: str) -> list[str]:
    """Labels of every Tier-1 red-flag rule matching `symptoms` (empty = none)."""
    text = _normalise(symptoms)
    return [label for label, pattern in _RULES if pattern.search(text)]
