"""A single assistant that routes between three capabilities via LangGraph.

    classify_intent
          |
    +-----+------+------+
  policy       booking   triage
    |             |         |
answer_policy  handle_   handle_triage
  (RAG, from     booking   (calls app.ai.triage_graph.run_triage -
  knowledge_qa) (extract    a graph node reusing a whole other graph)
    |          date/time,      |
    |          then check/     |
    |          suggest slots)  |
    +-------------+------------+
                  v
                 END

This is the "router" pattern: one classifier node picks which branch handles
the request, rather than every message taking the same fixed path (that
fixed-path shape is what app.ai.knowledge_qa alone does).

The booking branch really books: the model only extracts fields (pet name, owner
last name, time, visit type, vet); app.ai.assistant_booking resolves the pet, checks the
vet's and room's calendars and creates the appointment - or asks / suggests other times.
"""

import logging
from datetime import datetime
from typing import Literal, TypedDict

from langchain_core.prompts import ChatPromptTemplate
from langchain_groq import ChatGroq
from langgraph.graph import END, StateGraph
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.ai.assistant_booking import attempt_booking
from app.ai.knowledge_qa import answer_question
from app.ai.red_flags import DISCLAIMER, detect_red_flags
from app.ai.triage_graph import run_triage
from app.core.clock import clinic_tz
from app.config import get_settings

logger = logging.getLogger(__name__)

_INTENT_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "Classify the user's message as one of:\n"
            "- `policy`: a question about clinic rules, vaccines, cancellations, "
            "or procedures\n"
            "- `booking`: a request to schedule, book, or check availability for "
            "an appointment\n"
            "- `triage`: describes a pet's symptoms or condition, asking how "
            "urgent it is or what to do about it\n\n"
            "Respond with ONLY a JSON object matching this schema, no other text:\n"
            '{{"intent": "policy" or "booking" or "triage"}}',
        ),
        ("human", "{message}"),
    ]
)

_BOOKING_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "Extract the appointment being requested from the message. Today's "
            "date is {today}. If the message doesn't clearly state a date and "
            "time, set needs_clarification to true and write a specific "
            "clarifying question rather than guessing. Never invent a pet name, "
            "owner name or vet that the message does not contain - use null.\n\n"
            "Respond with ONLY a JSON object matching this schema, no other text:\n"
            '{{"requested_datetime": ISO 8601 datetime string (no timezone) or null, '
            '"reason": one of checkup, vaccination, surgery, dental, follow_up, '
            'emergency, diagnostic, or null, "pet_name": string or null, '
            '"owner_last_name": string or null, "vet_name": string or null, '
            '"check_only": true if they only ask whether a time is free and do not ask to book, '
            'false if they want it booked, "needs_clarification": boolean, "clarifying_question": string or null}}',
        ),
        ("human", "{message}"),
    ]
)


class IntentClassification(BaseModel):
    intent: Literal["policy", "booking", "triage"]


class BookingExtraction(BaseModel):
    requested_datetime: datetime | None = None
    reason: str | None = None
    pet_name: str | None = None
    owner_last_name: str | None = None
    vet_name: str | None = None
    check_only: bool = False
    needs_clarification: bool = False
    clarifying_question: str | None = None


class AssistantState(TypedDict):
    message: str
    intent: str | None
    reply: str | None
    booking: dict | None


def _classify_intent(state: AssistantState) -> AssistantState:
    # An emergency description must reach triage even if the model would have
    # misread it as a policy question or a booking request.
    if detect_red_flags(state["message"]):
        return {**state, "intent": "triage"}
    settings = get_settings()
    llm = ChatGroq(model="llama-3.1-8b-instant", api_key=settings.GROQ_API_KEY)
    structured_llm = llm.with_structured_output(IntentClassification, method="json_mode")
    chain = _INTENT_PROMPT | structured_llm
    logger.info("Calling Groq (llama-3.1-8b-instant) to classify assistant intent")
    try:
        result: IntentClassification = chain.invoke({"message": state["message"]})
    except Exception:
        logger.exception("Groq call failed while classifying assistant intent")
        raise
    return {**state, "intent": result.intent}


def _route_by_intent(state: AssistantState) -> str:
    return state["intent"] or "policy"


def build_assistant_graph(db: Session, actor=None):
    def _answer_policy(state: AssistantState) -> AssistantState:
        result = answer_question(db, state["message"])
        reply = result.answer
        if result.sources:
            reply += f" (Source: {', '.join(result.sources)})"
        return {**state, "reply": reply}

    def _handle_booking(state: AssistantState) -> AssistantState:
        settings = get_settings()
        llm = ChatGroq(model="llama-3.1-8b-instant", api_key=settings.GROQ_API_KEY)
        structured_llm = llm.with_structured_output(BookingExtraction, method="json_mode")
        chain = _BOOKING_PROMPT | structured_llm
        logger.info("Calling Groq (llama-3.1-8b-instant) to extract booking details")
        try:
            extraction: BookingExtraction = chain.invoke(
                {"message": state["message"], "today": datetime.now(clinic_tz()).strftime("%A, %B %d %Y")}
            )
        except Exception:
            logger.exception("Groq call failed while extracting booking details")
            raise

        if extraction.needs_clarification and extraction.clarifying_question:
            return {**state, "reply": extraction.clarifying_question}

        outcome = attempt_booking(
            db,
            actor,
            requested=extraction.requested_datetime,
            reason_text=extraction.reason,
            pet_name=extraction.pet_name,
            owner_last_name=extraction.owner_last_name,
            vet_name=extraction.vet_name,
            check_only=extraction.check_only,
        )
        return {**state, "reply": outcome.reply, "booking": outcome.booking}

    def _handle_triage(state: AssistantState) -> AssistantState:
        result = run_triage(db, state["message"])
        if result["needs_more_info"]:
            reply = result["follow_up_question"] or "Can you describe the symptoms in more detail?"
        else:
            reply = f"Tier {result['tier']}. {result['reasoning']} ({DISCLAIMER})"
        return {**state, "reply": reply}

    graph = StateGraph(AssistantState)
    graph.add_node("classify_intent", _classify_intent)
    graph.add_node("answer_policy", _answer_policy)
    graph.add_node("handle_booking", _handle_booking)
    graph.add_node("handle_triage", _handle_triage)

    graph.set_entry_point("classify_intent")
    graph.add_conditional_edges(
        "classify_intent",
        _route_by_intent,
        {"policy": "answer_policy", "booking": "handle_booking", "triage": "handle_triage"},
    )
    graph.add_edge("answer_policy", END)
    graph.add_edge("handle_booking", END)
    graph.add_edge("handle_triage", END)

    return graph.compile()


def run_assistant(db: Session, message: str, actor=None) -> AssistantState:
    graph = build_assistant_graph(db, actor)
    initial_state: AssistantState = {"message": message, "intent": None, "reply": None, "booking": None}
    return graph.invoke(initial_state)
