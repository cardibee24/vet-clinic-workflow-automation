import { useEffect, useState } from "react";
import { useToken } from "../auth/AuthContext";
import { listAuditLogs, type AuditLogEntry } from "../api/admin";

const ENTITY_TYPES = ["", "appointment", "invoice", "owner", "user"];

export function AuditLogPage() {
  const token = useToken();
  const [entries, setEntries] = useState<AuditLogEntry[]>([]);
  const [entityType, setEntityType] = useState("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    listAuditLogs(token, { entity_type: entityType || undefined })
      .then((rows) => {
        setEntries(rows);
        setError(null);
      })
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load audit log"));
  }, [token, entityType]);

  return (
    <>
      <h2>Audit log</h2>
      <p className="muted">Who changed visit notes, invoices, prices and statuses. Newest first, latest 200.</p>
      <div className="field" style={{ maxWidth: 240 }}>
        <label htmlFor="audit-entity">Record type</label>
        <select id="audit-entity" value={entityType} onChange={(e) => setEntityType(e.target.value)}>
          {ENTITY_TYPES.map((type) => (
            <option key={type} value={type}>
              {type || "All"}
            </option>
          ))}
        </select>
      </div>
      {error && <p className="error-text">{error}</p>}
      <div className="card">
        <table>
          <thead>
            <tr>
              <th>When (UTC)</th>
              <th>Who</th>
              <th>Action</th>
              <th>Record</th>
              <th>Changes</th>
            </tr>
          </thead>
          <tbody>
            {entries.map((entry) => (
              <tr key={entry.id}>
                <td>{new Date(entry.at + "Z").toISOString().replace("T", " ").slice(0, 19)}</td>
                <td>{entry.actor_name ?? "client (self check-in)"}</td>
                <td>{entry.action}</td>
                <td>
                  {entry.entity_type} {entry.entity_id?.slice(0, 8)}
                </td>
                <td>
                  <code style={{ whiteSpace: "pre-wrap" }}>
                    {entry.changes ? JSON.stringify(entry.changes) : ""}
                  </code>
                </td>
              </tr>
            ))}
            {entries.length === 0 && (
              <tr>
                <td colSpan={5} className="muted">
                  Nothing recorded yet.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </>
  );
}
