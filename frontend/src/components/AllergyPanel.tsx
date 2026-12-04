import { useCallback, useEffect, useState, type FormEvent } from "react";
import { addAllergy, deleteAllergy, listAllergies, type Allergy } from "../api/catalog";

interface Props {
  token: string;
  petId: string;
}

const KIND_LABELS: Record<Allergy["kind"], string> = {
  drug: "Drug",
  food: "Food",
  environmental: "Environmental",
  other: "Other",
};

const SEVERITY_LABELS: Record<Allergy["severity"], string> = {
  unknown: "Severity unknown",
  mild: "Mild",
  moderate: "Moderate",
  severe: "Severe",
};

/** Structured allergies: these - not the free-text note - drive the prescribing safety check. */
export function AllergyPanel({ token, petId }: Props) {
  const [allergies, setAllergies] = useState<Allergy[]>([]);
  const [allergen, setAllergen] = useState("");
  const [kind, setKind] = useState<Allergy["kind"]>("drug");
  const [severity, setSeverity] = useState<Allergy["severity"]>("unknown");
  const [reaction, setReaction] = useState("");
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(() => {
    listAllergies(token, petId)
      .then(setAllergies)
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load allergies"));
  }, [token, petId]);

  useEffect(refresh, [refresh]);

  async function handleAdd(event: FormEvent) {
    event.preventDefault();
    setError(null);
    try {
      await addAllergy(token, petId, { allergen, kind, severity, reaction: reaction || undefined });
      setAllergen("");
      setReaction("");
      refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to add allergy");
    }
  }

  async function handleRemove(allergy: Allergy) {
    if (!window.confirm(`Remove the ${allergy.allergen} allergy?`)) return;
    setError(null);
    try {
      await deleteAllergy(token, petId, allergy.id);
      refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to remove allergy");
    }
  }

  const severe = allergies.filter((a) => a.severity === "severe");

  return (
    <div className="card">
      <h3>Allergy list</h3>
      <p className="muted">
        Write the substance ("penicillin", "chicken"), not a sentence - prescribing checks match it against each drug's name,
        ingredient and class.
      </p>
      {severe.length > 0 && (
        <div className="alert-banner" role="alert">
          <strong>Severe:</strong> {severe.map((a) => a.allergen).join(", ")}
        </div>
      )}
      {allergies.length > 0 && (
        <table>
          <thead>
            <tr>
              <th>Allergen</th>
              <th>Type</th>
              <th>Severity</th>
              <th>Reaction</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {allergies.map((a) => (
              <tr key={a.id}>
                <td>{a.allergen}</td>
                <td>{KIND_LABELS[a.kind]}</td>
                <td>{SEVERITY_LABELS[a.severity]}</td>
                <td>{a.reaction ?? "—"}</td>
                <td>
                  <button type="button" className="secondary" onClick={() => void handleRemove(a)}>
                    Remove
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {allergies.length === 0 && <p className="muted">No allergies recorded.</p>}

      <form onSubmit={(e) => void handleAdd(e)} style={{ marginTop: 12 }}>
        <div className="form-grid">
          <div className="field">
            <label htmlFor="allergen">Allergen</label>
            <input id="allergen" value={allergen} onChange={(e) => setAllergen(e.target.value)} required />
          </div>
          <div className="field">
            <label htmlFor="allergy-kind">Type</label>
            <select id="allergy-kind" value={kind} onChange={(e) => setKind(e.target.value as Allergy["kind"])}>
              {Object.entries(KIND_LABELS).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="allergy-severity">Severity</label>
            <select id="allergy-severity" value={severity} onChange={(e) => setSeverity(e.target.value as Allergy["severity"])}>
              {Object.entries(SEVERITY_LABELS).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="allergy-reaction">Reaction</label>
            <input id="allergy-reaction" value={reaction} onChange={(e) => setReaction(e.target.value)} placeholder="hives, vomiting..." />
          </div>
          <button type="submit">Add allergy</button>
        </div>
      </form>
      {error && <p className="error-text">{error}</p>}
    </div>
  );
}
