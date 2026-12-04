import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { ApiError } from "../api/client";
import {
  addPrescriptionItem,
  deletePrescriptionItem,
  listPrescriptionItems,
  medicationLabel,
  updatePrescriptionItem,
  type Medication,
  type PrescriptionItem,
  type SafetyWarning,
} from "../api/catalog";
import { formatMoney, parseMoneyToCents } from "../lib/format";
import { MedicationPicker } from "./MedicationPicker";

interface Staged {
  medication: Medication | null;
  name: string;
  price: string;
  dose: string;
  frequency: string;
  duration: string;
  quantity: string;
}

interface Props {
  token: string;
  appointmentId: string;
  onChanged?: () => void;
}

function errorMessage(err: unknown, fallback: string): string {
  return err instanceof Error ? err.message : fallback;
}

const EMPTY: Omit<Staged, "medication" | "name"> = { price: "", dose: "", frequency: "", duration: "", quantity: "1" };

/** Structured prescription: search the formulary (or add a custom item); each item is billed in code. */
export function PrescriptionPanel({ token, appointmentId, onChanged }: Props) {
  const [items, setItems] = useState<PrescriptionItem[]>([]);
  const [staged, setStaged] = useState<Staged | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // Danger warnings the prescriber must explicitly accept before the item is saved.
  const [blocked, setBlocked] = useState<{ warnings: SafetyWarning[]; staged: Staged } | null>(null);
  const [notices, setNotices] = useState<SafetyWarning[]>([]);

  const [editingId, setEditingId] = useState<string | null>(null);
  const [editQuantity, setEditQuantity] = useState("1");
  const [editDose, setEditDose] = useState("");
  const [editFrequency, setEditFrequency] = useState("");
  const [editDuration, setEditDuration] = useState("");

  const refresh = useCallback(() => {
    listPrescriptionItems(token, appointmentId)
      .then(setItems)
      .catch((err) => setError(errorMessage(err, "Failed to load the prescription")));
  }, [token, appointmentId]);

  useEffect(refresh, [refresh]);

  async function act(action: () => Promise<unknown>, fallback: string) {
    setBusy(true);
    setError(null);
    try {
      await action();
      refresh();
      onChanged?.();
    } catch (err) {
      setError(errorMessage(err, fallback));
    } finally {
      setBusy(false);
    }
  }

  async function handleAdd(event: FormEvent, acknowledge = false) {
    event.preventDefault();
    if (!staged) return;
    const quantity = Number.parseInt(staged.quantity, 10);
    if (!Number.isInteger(quantity) || quantity < 1) {
      setError("Quantity must be at least 1");
      return;
    }
    let priceCents: number | undefined;
    if (!staged.medication && staged.price.trim() !== "") {
      const parsed = parseMoneyToCents(staged.price);
      if (parsed === null) {
        setError("Price must be a number");
        return;
      }
      priceCents = parsed;
    }
    setBusy(true);
    setError(null);
    try {
      const created = await addPrescriptionItem(token, appointmentId, {
          ...(staged.medication ? { medication_id: staged.medication.id } : { name: staged.name, unit_price_cents: priceCents }),
          dose: staged.dose || undefined,
          frequency: staged.frequency || undefined,
          duration: staged.duration || undefined,
          quantity,
          acknowledge_warnings: acknowledge || undefined,
      });
      setNotices(created.warnings);
      setBlocked(null);
      setStaged(null);
      refresh();
      onChanged?.();
    } catch (err) {
      const detail = err instanceof ApiError && err.status === 409 ? (err.detail as { warnings?: SafetyWarning[] } | undefined) : undefined;
      if (detail?.warnings) {
        setBlocked({ warnings: detail.warnings, staged });
      } else {
        setError(errorMessage(err, "Failed to add to the prescription"));
      }
    } finally {
      setBusy(false);
    }
  }

  function startEdit(item: PrescriptionItem) {
    setEditingId(item.id);
    setEditQuantity(String(item.quantity));
    setEditDose(item.dose ?? "");
    setEditFrequency(item.frequency ?? "");
    setEditDuration(item.duration ?? "");
  }

  async function saveEdit(item: PrescriptionItem) {
    await act(
      () =>
        updatePrescriptionItem(token, appointmentId, item.id, {
          quantity: Number(editQuantity),
          dose: editDose,
          frequency: editFrequency,
          duration: editDuration,
        }),
      "Failed to update",
    );
    setEditingId(null);
  }

  return (
    <div className="card" style={{ marginTop: 24 }}>
      <h3>Prescription</h3>
      <p className="muted">
        Search the formulary and pick a drug; it is added to the invoice at the catalog price. Not in the catalog? Choose
        "custom item" and enter your own price.
      </p>

      {items.length > 0 && (
        <table>
          <thead>
            <tr>
              <th>Medication</th>
              <th>Dose</th>
              <th>How often</th>
              <th>For</th>
              <th>Qty</th>
              <th>Price</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {items.map((item) =>
              editingId === item.id ? (
                <tr key={item.id}>
                  <td>{item.name}</td>
                  <td>
                    <input aria-label="Dose" value={editDose} onChange={(e) => setEditDose(e.target.value)} />
                  </td>
                  <td>
                    <input aria-label="Frequency" value={editFrequency} onChange={(e) => setEditFrequency(e.target.value)} />
                  </td>
                  <td>
                    <input aria-label="Duration" value={editDuration} onChange={(e) => setEditDuration(e.target.value)} />
                  </td>
                  <td>
                    <input aria-label="Quantity" type="number" min={1} value={editQuantity} onChange={(e) => setEditQuantity(e.target.value)} style={{ maxWidth: 80 }} />
                  </td>
                  <td />
                  <td className="actions">
                    <button type="button" disabled={busy} onClick={() => void saveEdit(item)}>
                      Save
                    </button>
                    <button type="button" className="secondary" onClick={() => setEditingId(null)}>
                      Cancel
                    </button>
                  </td>
                </tr>
              ) : (
                <tr key={item.id}>
                  <td>
                    {item.name}
                    {!item.medication_id && <span className="muted"> (custom)</span>}
                  </td>
                  <td>{item.dose ?? "—"}</td>
                  <td>{item.frequency ?? "—"}</td>
                  <td>{item.duration ?? "—"}</td>
                  <td>{item.quantity}</td>
                  <td>
                    {item.unit_price_cents === null ? (
                      <span className="price-missing">price not set</span>
                    ) : (
                      formatMoney(item.unit_price_cents)
                    )}
                  </td>
                  <td className="actions">
                    <button type="button" className="secondary" onClick={() => startEdit(item)}>
                      Edit
                    </button>
                    <button
                      type="button"
                      className="secondary"
                      disabled={busy}
                      onClick={() => {
                        if (window.confirm(`Remove ${item.name} from the prescription?`)) {
                          void act(() => deletePrescriptionItem(token, appointmentId, item.id), "Failed to remove");
                        }
                      }}
                    >
                      Remove
                    </button>
                  </td>
                </tr>
              ),
            )}
          </tbody>
        </table>
      )}
      {items.some((item) => item.unit_price_cents === null) && (
        <p className="warning-text">
          Some items have no price. They appear on the invoice at 0 and the invoice can't be issued until you enter one.
        </p>
      )}

      {staged ? (
        <form onSubmit={(e) => void handleAdd(e)} style={{ marginTop: 16 }}>
          <h4 style={{ margin: "0 0 8px" }}>{staged.medication ? medicationLabel(staged.medication) : "Custom item"}</h4>
          <div className="form-grid">
            {!staged.medication && (
              <>
                <div className="field">
                  <label htmlFor="rx-name">Name</label>
                  <input id="rx-name" value={staged.name} onChange={(e) => setStaged({ ...staged, name: e.target.value })} required />
                </div>
                <div className="field">
                  <label htmlFor="rx-price">Price per unit</label>
                  <input id="rx-price" type="number" min={0} step="0.01" value={staged.price} onChange={(e) => setStaged({ ...staged, price: e.target.value })} />
                </div>
              </>
            )}
            <div className="field">
              <label htmlFor="rx-dose">Dose</label>
              <input id="rx-dose" value={staged.dose} onChange={(e) => setStaged({ ...staged, dose: e.target.value })} placeholder="1 tablet" />
            </div>
            <div className="field">
              <label htmlFor="rx-frequency">How often</label>
              <input id="rx-frequency" value={staged.frequency} onChange={(e) => setStaged({ ...staged, frequency: e.target.value })} placeholder="twice daily" />
            </div>
            <div className="field">
              <label htmlFor="rx-duration">For how long</label>
              <input id="rx-duration" value={staged.duration} onChange={(e) => setStaged({ ...staged, duration: e.target.value })} placeholder="7 days" />
            </div>
            <div className="field">
              <label htmlFor="rx-quantity">Quantity to dispense</label>
              <input id="rx-quantity" type="number" min={1} value={staged.quantity} onChange={(e) => setStaged({ ...staged, quantity: e.target.value })} required />
            </div>
          </div>
          {staged.medication && staged.medication.price_cents === null && (
            <p className="warning-text">This medication has no price in the formulary yet.</p>
          )}
          {blocked && (
            <div className="card" role="alert" style={{ borderColor: "var(--danger, #c0392b)", marginTop: 12 }}>
              <strong>Safety warning - review before prescribing</strong>
              <ul>
                {blocked.warnings.map((w) => (
                  <li key={w.message} className={w.level === "danger" ? "error-text" : "muted"}>
                    {w.message}
                  </li>
                ))}
              </ul>
              <button type="button" disabled={busy} onClick={(e) => void handleAdd(e as unknown as FormEvent, true)}>
                I have reviewed this - prescribe anyway
              </button>
            </div>
          )}
          <div className="actions" style={{ marginTop: 12 }}>
            <button type="submit" disabled={busy}>
              Add to prescription
            </button>
            <button type="button" className="secondary" onClick={() => setStaged(null)}>
              Cancel
            </button>
          </div>
        </form>
      ) : (
        <div style={{ marginTop: 16 }}>
          <MedicationPicker
            token={token}
            onPick={(medication) => setStaged({ medication, name: "", ...EMPTY })}
            onCustom={(name) => setStaged({ medication: null, name, ...EMPTY })}
          />
        </div>
      )}

      {notices.length > 0 && (
        <ul className="muted">
          {notices.map((w) => (
            <li key={w.message} className={w.level === "danger" ? "error-text" : w.level === "warning" ? "warning-text" : undefined}>
              {w.message}
            </li>
          ))}
        </ul>
      )}
      {error && <p className="error-text">{error}</p>}
      {items.length > 0 && (
        <div className="actions" style={{ marginTop: 12 }}>
          <Link to={`/appointments/${appointmentId}/prescription/print`} target="_blank" rel="noreferrer" className="secondary">
            Print prescription
          </Link>
        </div>
      )}
    </div>
  );
}
