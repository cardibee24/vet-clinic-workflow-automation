import logging
import re
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.ai.knowledge_ingest import PROTECTED_DOCUMENTS, index_document, reindex_all, seed_documents_from_disk
from app.ai.knowledge_qa import answer_question
from app.core.deps import Actor, get_actor, get_current_user
from app.db.session import get_db
from app.models.knowledge import KnowledgeChunk, KnowledgeDocument
from app.models.user import User
from app.schemas.knowledge import AskRequest, AskResponse
from app.services.audit import record_audit

logger = logging.getLogger(__name__)
router = APIRouter()

_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
MAX_DOCUMENT_CHARS = 100_000
_INDEX_UNAVAILABLE = (
    "Saved, but the search index could not be updated, so Q&A may still use the old text. "
    "Use Re-index on the Knowledge base page to retry."
)


class DocumentSummary(BaseModel):
    name: str
    title: str
    updated_at: datetime
    chunk_count: int
    protected: bool


class DocumentOut(DocumentSummary):
    content: str
    # Set when the text was saved but the search index could not be rebuilt.
    index_warning: str | None = None


class DocumentWrite(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=MAX_DOCUMENT_CHARS)


@router.post("/ask", response_model=AskResponse)
def ask(
    body: AskRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> AskResponse:
    """Answer a clinic-policy question, grounded in the ingested documents (RAG)."""
    try:
        return answer_question(db, body.question)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI answering is unavailable right now. Check GROQ_API_KEY and try again.",
        ) from exc


def _chunk_counts(db: Session) -> dict[str, int]:
    return dict(db.execute(select(KnowledgeChunk.document, func.count()).group_by(KnowledgeChunk.document)).all())


def _summary(doc: KnowledgeDocument, counts: dict[str, int]) -> DocumentSummary:
    return DocumentSummary(
        name=doc.name, title=doc.title, updated_at=doc.updated_at,
        chunk_count=counts.get(doc.name, 0), protected=doc.name in PROTECTED_DOCUMENTS,
    )


def _get_document_or_404(db: Session, name: str) -> KnowledgeDocument:
    doc = db.execute(select(KnowledgeDocument).where(KnowledgeDocument.name == name)).scalar_one_or_none()
    if doc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    return doc


@router.get("/documents", response_model=list[DocumentSummary])
def list_documents(db: Session = Depends(get_db), current_user: Actor = Depends(get_actor)) -> list[DocumentSummary]:
    # First visit: bring in the starter policies so the page isn't empty. Source text only -
    # no model is loaded here; they are already indexed if the ingest script was ever run.
    if db.execute(select(func.count()).select_from(KnowledgeDocument)).scalar_one() == 0:
        seed_documents_from_disk(db)
    counts = _chunk_counts(db)
    docs = db.execute(select(KnowledgeDocument).order_by(KnowledgeDocument.title)).scalars().all()
    return [_summary(d, counts) for d in docs]


@router.get("/documents/{name}", response_model=DocumentOut)
def read_document(name: str, db: Session = Depends(get_db), current_user: Actor = Depends(get_actor)) -> DocumentOut:
    doc = _get_document_or_404(db, name)
    return DocumentOut(**_summary(doc, _chunk_counts(db)).model_dump(), content=doc.content)


@router.put("/documents/{name}", response_model=DocumentOut)
def save_document(
    name: str,
    body: DocumentWrite,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> DocumentOut:
    """Create or replace a policy document and re-index it so Q&A and triage see it immediately."""
    if not _NAME_RE.match(name):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Name must be lowercase letters, digits, '-' or '_' (max 64 characters)",
        )
    if not body.content.strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Document is empty")
    doc = db.execute(select(KnowledgeDocument).where(KnowledgeDocument.name == name)).scalar_one_or_none()
    created = doc is None
    if doc is None:
        doc = KnowledgeDocument(name=name, title=body.title.strip(), content=body.content)
        db.add(doc)
    else:
        doc.title, doc.content = body.title.strip(), body.content
    db.flush()
    record_audit(db, current_user, "create" if created else "update", "knowledge_document", name, {"title": doc.title})

    # Index inside a savepoint: if the embedding step fails, the saved text is kept
    # (it is the source of truth) and the response says search is stale.
    warning = None
    savepoint = db.begin_nested()
    try:
        index_document(db, doc.name, doc.content)
        savepoint.commit()
    except Exception:
        logger.exception("Indexing knowledge document %s failed", name)
        savepoint.rollback()
        warning = _INDEX_UNAVAILABLE
    return DocumentOut(**_summary(doc, _chunk_counts(db)).model_dump(), content=doc.content, index_warning=warning)


@router.delete("/documents/{name}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(name: str, db: Session = Depends(get_db), current_user: Actor = Depends(get_actor)) -> None:
    if name in PROTECTED_DOCUMENTS:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Triage reads this document, so it can be edited but not deleted"
        )
    doc = _get_document_or_404(db, name)
    record_audit(db, current_user, "delete", "knowledge_document", name, {"title": doc.title})
    db.execute(delete(KnowledgeChunk).where(KnowledgeChunk.document == name))
    db.delete(doc)
    db.flush()


@router.post("/reindex")
def reindex(db: Session = Depends(get_db), current_user: Actor = Depends(get_actor)) -> dict[str, int]:
    """Rebuild the search index for every document (use after a failed save or a model change)."""
    try:
        total = reindex_all(db)
    except Exception as exc:
        logger.exception("Re-indexing knowledge documents failed")
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Could not re-index right now.") from exc
    record_audit(db, current_user, "reindex", "knowledge_document", None, {"chunks": total})
    return {"chunks": total}
