import { useEffect, useState, type FormEvent } from "react";
import {
  adjustStock,
  listStockMovements,
  updateMedication,
  type Medication,
  type StockMovement,
} from "../api/catalog";
import { formatDateTime } from "../lib/format";

interface Props {
  token: string;
  med: Medication;
  onChanged: () => void;
}

function errorMessage(err: unknown, fallback: string): string {
  return err instanceof Error ? err.message : fallback;
}

/** Stock levels and the safety data (class, unsafe species) behind allergy / species warnings. */
export function MedicationStockSafety({ token, med, onChanged }: Props) {
  const [error, setError] = useState<string | null>(null);
  const [moves, setMoves] = useState<StockMovement[]>([]);
  const [delta, setDelta] = useState("");
  const [reason, setReason] = useState("restock");
  const [startQty, setStartQty] = useState("");
  const [reorder, setReorder] = useState(med.reorder_level === null ? "" : String(med.reorder_level));

  const [ingredient, setIngredient] = useState(med.ingredient ?? "");
  const [drugClass, setDrugClass] = useState(med.drug_class ?? "");
  const [unsafe, setUnsafe] = useState(med.unsafe_species.join(", "));
  const [note, setNote] = useState(med.safety_note ?? "");
  const [verified, setVerified] = useState(med.safety_verified);

  const tracked = med.stock_quantity !== null;

  useEffect(() => {
    if (!tracked) return;
    listStockMovements(token, med.id).then(setMoves).catch(() => setMoves([]));
  }, [token, med.id, med.stock_quantity, tracked]);

  async function run(action: () => Promise<unknown>, fallback: string) {
    setError(null);
    try {
      await action();
      onChanged();
    } catch (err) {
      setError(errorMessage(err, fallback));
    }
  }

  function handleAdjust(event: FormEvent) {
    event.preventDefault();
    const amount = Number.parseInt(delta, 10);
    if (!Number.isInteger(amount) || amount === 0) {
      setError("Enter a whole number, e.g. 20 to add or -3 to remove");
      return;
    }
    void run(() => adjustStock(token, med.id, { delta: reason === "restock" ? Math.abs(amount) : -Math.abs(amount), reason }), "Failed to adjust stock").then(() =>
      setDelta(""),
    );
  }

  function handleStart(event: FormEvent) {
    event.preventDefault();
    const quantity = Number.parseInt(startQty, 10);
    if (!Number.isInteger(quantity) || quantity < 0) {
      setError("Enter the quantity on the shelf");
      return;
    }
    void run(() => adjustStock(token, med.id, { set_to: quantity }), "Failed to start tracking");
  }

  function handleSaveSafety(event: FormEvent) {
    event.preventDefault();
    const level = reorder.trim() === "" ? undefined : Number.parseInt(reorder, 10);
    void run(
      () =>
        updateMedication(token, med.id, {
          ingredient: ingredient.trim() || null,
          drug_class: drugClass.trim() || null,
          unsafe_species: unsafe.split(",").map((s) => s.trim()).filter(Boolean),
          safety_note: note.trim() || null,
          safety_verified: verified,
          ...(level !== undefined && Number.isInteger(level) ? { reorder_level: level } : {}),
        }),
      "Failed to save",
    );
  }

  return (
    <div className="card" style={{ margin: "8px 0" }}>
      <h4 style={{ margin: "0 0 8px" }}>Stock</h4>
      {tracked ? (
        <>
          <p>
            On hand: <strong>{med.stock_quantity}</strong>
            {med.low_stock && <span className="status-pill status-danger" style={{ marginLeft: 8 }}>Low stock</span>}
          </p>
          <form className="actions" onSubmit={handleAdjust}>
            <select aria-label="Reason" value={reason} onChange={(e) => setReason(e.target.value)}>
              <option value="restock">Restock (+)</option>
              <option value="waste">Waste / expired (-)</option>
              <option value="adjustment">Correction (-)</option>
            </select>
            <input aria-label="Amount" value={delta} onChange={(e) => setDelta(e.target.value)} placeholder="amount" style={{ maxWidth: 100 }} />
            <button type="submit">Apply</button>
          </form>
          {moves.length > 0 && (
            <table style={{ marginTop: 8 }}>
              <thead>
                <tr>
                  <th>When</th>
                  <th>Change</th>
                  <th>Left</th>
                  <th>Why</th>
                  <th>By</th>
                </tr>
              </thead>
              <tbody>
                {moves.slice(0, 8).map((m) => (
                  <tr key={m.id}>
                    <td>{formatDateTime(m.created_at)}</td>
                    <td>{m.delta > 0 ? `+${m.delta}` : m.delta}</td>
                    <td>{m.quantity_after}</td>
                    <td>{m.reason}{m.note ? ` - ${m.note}` : ""}</td>
                    <td>{m.actor_name ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </>
      ) : (
        <form className="actions" onSubmit={handleStart}>
          <span className="muted">Not tracked. Count what is on the shelf to start:</span>
          <input aria-label="Quantity on hand" value={startQty} onChange={(e) => setStartQty(e.target.value)} placeholder="quantity" style={{ maxWidth: 110 }} />
          <button type="submit">Start tracking</button>
        </form>
      )}

      <h4 style={{ margin: "16px 0 8px" }}>Safety data</h4>
      <p className="muted">
        Allergy and species warnings can only use what is filled in here. A drug with no safety data is not "safe" - the
        check simply cannot run for it.
      </p>
      <form onSubmit={handleSaveSafety}>
        <div className="form-grid">
          <div className="field">
            <label>Active ingredient</label>
            <input value={ingredient} onChange={(e) => setIngredient(e.target.value)} />
          </div>
          <div className="field">
            <label>Drug class</label>
            <input value={drugClass} onChange={(e) => setDrugClass(e.target.value)} placeholder="penicillin, nsaid..." />
          </div>
          <div className="field">
            <label>Unsafe for species</label>
            <input value={unsafe} onChange={(e) => setUnsafe(e.target.value)} placeholder="cat, dog" />
          </div>
          <div className="field">
            <label>Reorder when stock is at or below</label>
            <input type="number" min={0} value={reorder} onChange={(e) => setReorder(e.target.value)} />
          </div>
          <div className="field">
            <label>Safety note</label>
            <input value={note} onChange={(e) => setNote(e.target.value)} />
          </div>
        </div>
        <label className="inline-check" style={{ marginTop: 8 }}>
          <input type="checkbox" checked={verified} onChange={(e) => setVerified(e.target.checked)} /> A vet at this clinic has
          reviewed this safety data
        </label>
        <div className="actions" style={{ marginTop: 8 }}>
          <button type="submit">Save</button>
        </div>
      </form>
      {error && <p className="error-text">{error}</p>}
    </div>
  );
}
