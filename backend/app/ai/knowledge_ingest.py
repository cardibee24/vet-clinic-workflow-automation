"""Chunk + embed clinic policy documents into knowledge_chunks for RAG retrieval.

Documents are edited in the app (Knowledge base page -> app.api.knowledge), which
calls `index_document` on every save. The markdown files in app/ai/knowledge/ are
just the starter set: `seed_documents_from_disk` copies them into the database the
first time, and the command-line entry point below can rebuild everything:

    python -m app.ai.knowledge_ingest            # seed missing starter docs, re-index all
    python -m app.ai.knowledge_ingest --reset    # also overwrite edited docs with the starter files
"""

import sys
from pathlib import Path

from langchain_text_splitters import RecursiveCharacterTextSplitter
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.ai.embeddings import embed_texts
from app.db.session import SessionLocal
from app.models.knowledge import KnowledgeChunk, KnowledgeDocument

_DOCS_DIR = Path(__file__).parent / "knowledge"

_splitter = RecursiveCharacterTextSplitter(chunk_size=500, chunk_overlap=50)

# Triage retrieves from this document by name (app.ai.triage_graph), so it can't be deleted.
PROTECTED_DOCUMENTS = frozenset({"triage_protocol"})


def index_document(db: Session, name: str, content: str) -> int:
    """Replace the stored chunks for one document. Returns the new chunk count."""
    db.execute(delete(KnowledgeChunk).where(KnowledgeChunk.document == name))
    chunks = _splitter.split_text(content)
    if chunks:
        embeddings = embed_texts(chunks)
        for index, (chunk, embedding) in enumerate(zip(chunks, embeddings, strict=True)):
            db.add(KnowledgeChunk(document=name, chunk_index=index, content=chunk, embedding=embedding))
    db.flush()
    return len(chunks)


def _title_from(name: str, content: str) -> str:
    for line in content.splitlines():
        if line.startswith("#"):
            return line.lstrip("# ").strip() or name
    return name.replace("_", " ").replace("-", " ").title()


def seed_documents_from_disk(db: Session, overwrite: bool = False) -> list[str]:
    """Copy the starter markdown files into knowledge_documents (source text only,
    no embedding). Returns the names that were created or overwritten."""
    existing = {d.name: d for d in db.execute(select(KnowledgeDocument)).scalars()}
    touched: list[str] = []
    for path in sorted(_DOCS_DIR.glob("*.md")):
        name, content = path.stem, path.read_text(encoding="utf-8")
        doc = existing.get(name)
        if doc is None:
            db.add(KnowledgeDocument(name=name, title=_title_from(name, content), content=content))
            touched.append(name)
        elif overwrite:
            doc.content, doc.title = content, _title_from(name, content)
            touched.append(name)
    db.flush()
    return touched


def reindex_all(db: Session) -> int:
    """Re-chunk and re-embed every stored document. Returns the total chunk count."""
    total = 0
    for doc in db.execute(select(KnowledgeDocument).order_by(KnowledgeDocument.name)).scalars():
        total += index_document(db, doc.name, doc.content)
    return total


def ingest_documents(db: Session, overwrite: bool = False) -> int:
    """Seed the starter documents, then re-index everything. Returns the chunk count."""
    seed_documents_from_disk(db, overwrite=overwrite)
    total = reindex_all(db)
    db.commit()
    return total


if __name__ == "__main__":
    with SessionLocal() as session:
        count = ingest_documents(session, overwrite="--reset" in sys.argv)
        print(f"Indexed {count} chunks")
