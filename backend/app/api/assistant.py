from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.ai.assistant_graph import run_assistant
from app.core.deps import Actor, get_actor
from app.db.session import get_db
from app.schemas.assistant import AssistantRequest, AssistantResponse

router = APIRouter()


@router.post("", response_model=AssistantResponse)
def ask_assistant(
    body: AssistantRequest,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> AssistantResponse:
    """Single entry point that routes between clinic-policy Q&A (RAG), triage, and real
    appointment booking, based on what the message is asking."""
    try:
        result = run_assistant(db, body.message, actor)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI assistant is unavailable right now. Check GROQ_API_KEY and try again.",
        ) from exc

    return AssistantResponse(
        intent=result["intent"] or "policy", reply=result["reply"] or "", booking=result.get("booking")
    )
