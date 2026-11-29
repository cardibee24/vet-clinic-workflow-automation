import { useCallback, useEffect, useState, type ChangeEvent } from "react";
import { useToken } from "../auth/AuthContext";
import {
  deleteKnowledgeDocument,
  getKnowledgeDocument,
  listKnowledgeDocuments,
  reindexKnowledge,
  saveKnowledgeDocument,
  slugify,
  type KnowledgeDocumentSummary,
} from "../api/knowledge";
import { formatDateTime } from "../lib/format";

function errorMessage(err: unknown, fallback: string): string {
  return err instanceof Error ? err.message : fallback;
}

interface Draft {
  name: string;
  title: string;
  content: string;
  isNew: boolean;
  protectedDoc: boolean;
}

export function KnowledgePage() {
  const token = useToken();
  const [docs, setDocs] = useState<KnowledgeDocumentSummary[]>([]);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const refresh = useCallback(() => {
    listKnowledgeDocuments(token)
      .then(setDocs)
      .catch((err) => setError(errorMessage(err, "Failed to load documents")));
  }, [token]);

  useEffect(refresh, [refresh]);

  async function open(name: string) {
    setError(null);
    setNotice(null);
    try {
      const doc = await getKnowledgeDocument(token, name);
      setDraft({ name: doc.name, title: doc.title, content: doc.content, isNew: false, protectedDoc: doc.protected });
    } catch (err) {
      setError(errorMessage(err, "Failed to open document"));
    }
  }

  async function handleUpload(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    const content = await file.text();
    const title = file.name.replace(/\.[^.]+$/, "").replace(/[-_]+/g, " ");
    setNotice("Review the text below, then save to add it to the knowledge base.");
    setError(null);
    setDraft({ name: slugify(file.name), title, content, isNew: true, protectedDoc: false });
  }

  async function handleSave() {
    if (!draft) return;
    if (!draft.name) {
      setError("Give the document a title first");
      return;
    }
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const saved = await saveKnowledgeDocument(token, draft.name, { title: draft.title, content: draft.content });
      if (saved.index_warning) {
        setError(saved.index_warning);
      } else {
        setNotice(`Saved and re-indexed (${saved.chunk_count} passages). The assistant and triage use the new text immediately.`);
      }
      setDraft({ ...draft, isNew: false });
      refresh();
    } catch (err) {
      setError(errorMessage(err, "Failed to save"));
    } finally {
      setSaving(false);
    }
  }

  async function handleDelete() {
    if (!draft || !window.confirm(`Delete "${draft.title}"? The assistant will no longer know about it.`)) return;
    setError(null);
    try {
      await deleteKnowledgeDocument(token, draft.name);
      setDraft(null);
      refresh();
    } catch (err) {
      setError(errorMessage(err, "Failed to delete"));
    }
  }

  async function handleReindex() {
    setError(null);
    setNotice("Re-indexing...");
    try {
      const { chunks } = await reindexKnowledge(token);
      setNotice(`Re-indexed ${chunks} passages.`);
      refresh();
    } catch (err) {
      setNotice(null);
      setError(errorMessage(err, "Failed to re-index"));
    }
  }

  return (
    <>
      <h2>Knowledge base</h2>
      <p className="muted">
        The clinic policies the assistant answers from, and the protocol triage follows. Edit the text or upload a .md / .txt
        file; it is re-indexed automatically when you save.
      </p>

      <div className="actions" style={{ marginBottom: 12 }}>
        <button
          type="button"
          onClick={() => {
            setNotice(null);
            setError(null);
            setDraft({ name: "", title: "", content: "", isNew: true, protectedDoc: false });
          }}
        >
          New document
        </button>
        <label className="file-button">
          Upload file
          <input type="file" accept=".md,.txt,text/markdown,text/plain" onChange={(e) => void handleUpload(e)} hidden />
        </label>
        <button type="button" className="secondary" onClick={() => void handleReindex()}>
          Re-index everything
        </button>
      </div>
      {error && <p className="error-text">{error}</p>}
      {notice && <p className="muted">{notice}</p>}

      <div className="card">
        <table>
          <thead>
            <tr>
              <th>Document</th>
              <th>Updated</th>
              <th>Indexed</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {docs.map((doc) => (
              <tr key={doc.name}>
                <td>
                  {doc.title}
                  {doc.protected && <span className="muted"> &middot; used by triage</span>}
                </td>
                <td>{formatDateTime(doc.updated_at)}</td>
                <td>{doc.chunk_count > 0 ? `${doc.chunk_count} passages` : <span className="price-missing">not indexed</span>}</td>
                <td className="actions">
                  <button type="button" className="secondary" onClick={() => void open(doc.name)}>
                    Edit
                  </button>
                </td>
              </tr>
            ))}
            {docs.length === 0 && (
              <tr>
                <td colSpan={4} className="muted">
                  No documents yet.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {draft && (
        <div className="card">
          <h3>{draft.isNew ? "New document" : "Edit document"}</h3>
          <div className="field">
            <label htmlFor="kb-title">Title</label>
            <input
              id="kb-title"
              value={draft.title}
              onChange={(e) =>
                setDraft({ ...draft, title: e.target.value, name: draft.isNew ? slugify(e.target.value) : draft.name })
              }
            />
          </div>
          {draft.isNew && draft.name && <p className="muted">Saved as: {draft.name}</p>}
          <div className="field" style={{ marginTop: 12 }}>
            <label htmlFor="kb-content">Text (Markdown)</label>
            <textarea id="kb-content" rows={16} value={draft.content} onChange={(e) => setDraft({ ...draft, content: e.target.value })} />
          </div>
          <div className="actions" style={{ marginTop: 12 }}>
            <button type="button" disabled={saving || !draft.title.trim() || !draft.content.trim()} onClick={() => void handleSave()}>
              {saving ? "Saving and indexing..." : "Save"}
            </button>
            <button type="button" className="secondary" onClick={() => setDraft(null)}>
              Close
            </button>
            {!draft.isNew && !draft.protectedDoc && (
              <button type="button" className="secondary" onClick={() => void handleDelete()}>
                Delete
              </button>
            )}
          </div>
        </div>
      )}
    </>
  );
}
