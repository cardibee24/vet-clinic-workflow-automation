import { useState, type ChangeEvent } from "react";
import type { ImportResult } from "../api/catalog";

interface Props {
  title: string;
  /** What each column means - shown above the file picker. */
  help: string;
  /** A tiny example file the user can download as a starting point. */
  sampleFilename: string;
  sampleCsv: string;
  run: (csv: string, dryRun: boolean) => Promise<ImportResult>;
  onImported?: () => void;
}

function downloadSample(filename: string, csv: string) {
  const url = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  URL.revokeObjectURL(url);
}

/** Pick a CSV, preview what would change (nothing is saved), then confirm. */
export function CsvImport({ title, help, sampleFilename, sampleCsv, run, onImported }: Props) {
  const [csv, setCsv] = useState<string | null>(null);
  const [filename, setFilename] = useState("");
  const [preview, setPreview] = useState<ImportResult | null>(null);
  const [done, setDone] = useState<ImportResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    setError(null);
    setDone(null);
    setPreview(null);
    setFilename(file.name);
    const text = await file.text();
    setCsv(text);
    await check(text);
  }

  async function check(text: string) {
    setBusy(true);
    try {
      setPreview(await run(text, true));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not read that file");
      setPreview(null);
    } finally {
      setBusy(false);
    }
  }

  async function confirm() {
    if (csv === null) return;
    setBusy(true);
    setError(null);
    try {
      setDone(await run(csv, false));
      setPreview(null);
      setCsv(null);
      onImported?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Import failed");
    } finally {
      setBusy(false);
    }
  }

  const result = done ?? preview;
  const changes = preview ? preview.created + preview.updated : 0;

  return (
    <div className="card">
      <h3>{title}</h3>
      <p className="muted">{help}</p>
      <div className="actions" style={{ marginTop: 12 }}>
        <label className="file-button">
          Choose CSV file
          <input type="file" accept=".csv,text/csv,text/plain" onChange={(e) => void handleFile(e)} hidden />
        </label>
        <button type="button" className="secondary" onClick={() => downloadSample(sampleFilename, sampleCsv)}>
          Download example
        </button>
        {filename && csv !== null && <span className="muted">{filename}</span>}
      </div>

      {busy && <p className="muted">Working...</p>}
      {error && <p className="error-text">{error}</p>}

      {result && (
        <div style={{ marginTop: 16 }}>
          <p>
            <strong>{done ? "Imported" : "Preview (nothing saved yet)"}:</strong> {result.created} new, {result.updated}{" "}
            updated, {result.skipped} already there, {result.errors.length} with problems.
          </p>
          {result.notes.map((note) => (
            <p key={note} className="muted">
              {note}
            </p>
          ))}
          {result.errors.length > 0 && (
            <table>
              <thead>
                <tr>
                  <th>Row</th>
                  <th>Problem</th>
                </tr>
              </thead>
              <tbody>
                {result.errors.slice(0, 50).map((e) => (
                  <tr key={`${e.row}-${e.message}`}>
                    <td>{e.row}</td>
                    <td>{e.message}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {result.errors.length > 50 && <p className="muted">...and {result.errors.length - 50} more.</p>}
        </div>
      )}

      {preview && (
        <div className="actions" style={{ marginTop: 12 }}>
          <button type="button" disabled={busy || changes === 0} onClick={() => void confirm()}>
            Import {changes} row{changes === 1 ? "" : "s"}
          </button>
          {preview.errors.length > 0 && <span className="muted">Rows with problems are skipped.</span>}
        </div>
      )}
    </div>
  );
}
