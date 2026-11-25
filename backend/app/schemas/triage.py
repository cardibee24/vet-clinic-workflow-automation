from pydantic import BaseModel


DISCLAIMER = (
    "Decision support only - not a diagnosis. Clinic staff must confirm the urgency "
    "tier before acting on it."
)


class TriageRequest(BaseModel):
    symptoms: str


class TriageResponse(BaseModel):
    tier: int | None
    reasoning: str | None
    needs_more_info: bool
    follow_up_question: str | None
    red_flags: list[str] = []
    # "rules": a deterministic Tier 1 red-flag rule decided; "ai": the language model did.
    source: str = "ai"
    disclaimer: str = DISCLAIMER
