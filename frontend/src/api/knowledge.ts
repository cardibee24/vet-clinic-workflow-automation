import { apiFetch } from "./client";

export interface KnowledgeDocumentSummary {
  name: string;
  title: string;
  updated_at: string;
  chunk_count: number;
  protected: boolean;
}

export interface KnowledgeDocument extends KnowledgeDocumentSummary {
  content: string;
  index_warning: string | null;
}

export function listKnowledgeDocuments(token: string): Promise<KnowledgeDocumentSummary[]> {
  return apiFetch("/api/knowledge/documents", { token });
}

export function getKnowledgeDocument(token: string, name: string): Promise<KnowledgeDocument> {
  return apiFetch(`/api/knowledge/documents/${name}`, { token });
}

export function saveKnowledgeDocument(
  token: string,
  name: string,
  body: { title: string; content: string },
): Promise<KnowledgeDocument> {
  return apiFetch(`/api/knowledge/documents/${name}`, { method: "PUT", token, body });
}

export function deleteKnowledgeDocument(token: string, name: string): Promise<void> {
  return apiFetch(`/api/knowledge/documents/${name}`, { method: "DELETE", token });
}

export function reindexKnowledge(token: string): Promise<{ chunks: number }> {
  return apiFetch("/api/knowledge/reindex", { method: "POST", token });
}

/** "Boarding Policy!" -> "boarding-policy": the URL-safe document name the API requires. */
export function slugify(title: string): string {
  return title
    .toLowerCase()
    .replace(/\.[a-z0-9]+$/, "")
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 64);
}
