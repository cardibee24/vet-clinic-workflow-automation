"""Draft invoice line items from a vet's free-text visit notes.

This is a small LangChain "chain": a prompt template feeds the notes and the
clinic's service names to Llama 3.1 8B (via Groq), and `.with_structured_output(...)`
asks it to answer in a small JSON shape instead of a paragraph.

Nothing here is saved to the database - callers get back proposed line items
for a human to review before adding them to a real invoice. The model never
sets prices.
"""

import logging

from langchain_core.prompts import ChatPromptTemplate
from langchain_groq import ChatGroq
from pydantic import BaseModel, Field

from app.config import get_settings
from app.schemas.invoice import CommonLineItem, LineItemCreate

logger = logging.getLogger(__name__)

_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "You are a veterinary billing assistant. Read the vet's visit notes and "
            "list the SERVICES that were actually performed. When a service on the "
            "clinic's service list matches, use its name EXACTLY as written. If "
            "nothing on the list fits, write a short plain description. Use quantity "
            "1 unless the notes clearly call for more. Do not invent services the "
            "notes don't mention. Do NOT include medications (they are billed from "
            "the prescription) and do NOT include any prices - prices are applied by "
            "the system, not by you.\n\n"
            "Respond with ONLY a JSON object matching this schema, no other text:\n"
            '{{"items": [{{"description": string, "quantity": integer}}, ...]}}',
        ),
        (
            "human",
            "Clinic service list:\n{catalog}\n\n"
            "Visit notes:\n{notes}",
        ),
    ]
)


class _DraftedItem(BaseModel):
    description: str
    quantity: int = Field(default=1, ge=1)


class _DraftedLineItems(BaseModel):
    items: list[_DraftedItem]


def draft_line_items(notes: str, catalog: list[CommonLineItem]) -> list[LineItemCreate]:
    """Turn free-text visit notes into proposed invoice line items.

    The model only chooses WHAT was done and how many. Whatever it returns for
    price is ignored: items come back with a placeholder price and
    `price_pending=True`, and the caller prices them from the service catalog
    in code (see app.services.invoice_drafting.price_from_catalog).
    """
    settings = get_settings()
    llm = ChatGroq(model="llama-3.1-8b-instant", api_key=settings.GROQ_API_KEY)
    # json_mode, not the with_structured_output default (function_calling) - this
    # model unreliably formats tool calls on Groq, but is solid at plain JSON when
    # the schema is spelled out in the prompt (which json_mode requires anyway).
    structured_llm = llm.with_structured_output(_DraftedLineItems, method="json_mode")

    # Names only: the model never sees (or sets) prices.
    catalog_text = "\n".join(f"- {item.description}" for item in catalog)
    if not catalog_text:
        catalog_text = "(the clinic has not set up a service list yet)"

    chain = _PROMPT | structured_llm
    logger.info("Calling Groq (llama-3.1-8b-instant) to draft invoice line items (notes_len=%d)", len(notes))
    try:
        result = chain.invoke({"catalog": catalog_text, "notes": notes})
    except Exception:
        logger.exception("Groq call failed while drafting invoice line items")
        raise
    logger.info("Drafted %d invoice line item(s)", len(result.items))
    return [
        LineItemCreate(description=item.description.strip(), quantity=item.quantity, unit_price_cents=0, price_pending=True)
        for item in result.items
        if item.description.strip()
    ]
