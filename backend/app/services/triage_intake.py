"""Triage of the symptoms a client types at the self check-in kiosk.

Order matters: the deterministic red-flag rules run first and need no network. Only if
none match do we ask the language model, and if the model is down or unsure the visit is
simply left untriaged for staff - a kiosk check-in must never fail because AI did.

The result is decision support for the front desk, who can confirm or change the tier
when they acknowledge the alert.
"""

import logging
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app.ai.red_flags import detect_red_flags
from app.models.appointment import Appointment

logger = logging.getLogger(__name__)

MAX_SYMPTOMS_CHARS = 1000


@dataclass
class Assessment:
    tier: int | None = None
    source: str | None = None  # rules | ai
    reasoning: str | None = None
    red_flags: list[str] = field(default_factory=list)


def assess_symptoms(db: Session, symptoms: str) -> Assessment:
    text = symptoms.strip()[:MAX_SYMPTOMS_CHARS]
    if not text:
        return Assessment()

    flags = detect_red_flags(text)
    if flags:
        return Assessment(
            tier=1, source="rules", red_flags=flags,
            reasoning="Red-flag rule matched: " + "; ".join(flags) + ". Tier 1 per clinic protocol.",
        )

    try:
        from app.ai.triage_graph import run_triage

        result = run_triage(db, text)
    except Exception:
        logger.exception("AI triage failed at self check-in; leaving the visit for staff to triage")
        return Assessment(reasoning="Automatic triage was unavailable - staff should review the symptoms.")

    if result.get("needs_more_info") or result.get("tier") not in (1, 2, 3):
        return Assessment(reasoning="Not enough detail to triage automatically - staff should review the symptoms.")
    return Assessment(
        tier=result["tier"], source=result.get("source", "ai"), reasoning=result.get("reasoning"),
        red_flags=list(result.get("red_flags") or []),
    )


def apply_assessment(appointment: Appointment, symptoms: str, assessment: Assessment) -> None:
    appointment.symptoms = symptoms.strip()[:MAX_SYMPTOMS_CHARS]
    appointment.triage_tier = assessment.tier
    appointment.triage_source = assessment.source
    appointment.triage_red_flags = assessment.red_flags or None
    appointment.triage_reasoning = assessment.reasoning
