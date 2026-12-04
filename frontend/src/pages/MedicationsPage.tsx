import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useToken } from "../auth/AuthContext";
import {
  createMedication,
  deleteMedication,
  importMedications,
  applyStarterSafetyData,
  searchMedications,
  seedCommonDrugNames,
  updateMedication,
  type Medication,
} from "../api/catalog";
import { CsvImport } from "../components/CsvImport";
import { MedicationStockSafety } from "../components/MedicationStockSafety";
import { formatMoney, parseMoneyToCents } from "../lib/format";

const SAMPLE_CSV = "name,generic_name,form,strength,price,active\nAmoxicillin,Amoxicillin,tablet,250 mg,1.50,yes\n";

function errorMessage(err: unknown, fallback: string): string {
  return err instanceof Error ? err.message : fallback;
}

export function MedicationsPage() {
  const token = useToken();
  const [meds, setMeds] = useState<Medication[]>([]);
  const [query, setQuery] = useState("");
  const [showInactive, setShowInactive] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  const [name, setName] = useState("");
  const [generic, setGeneric] = useState("");
  const [form, setForm] = useState("");
  const [strength, setStrength] = useState("");
  const [price, setPrice] = useState("");

  const [editingId, setEditingId] = useState<string | null>(null);
  const [editPrice, setEditPrice] = useState("");
  const [detailId, setDetailId] = useState<string | null>(null);

  const refresh = useCallback(() => {
    searchMedications(token, query, showInactive)
      .then(setMeds)
      .catch((err) => setError(errorMessage(err, "Failed to load medications")));
  }, [token, query, showInactive]);

  useEffect(() => {
    const timer = window.setTimeout(refresh, 150);
    return () => window.clearTimeout(timer);
  }, [refresh]);

  async function run(action: () => Promise<unknown>, fallback: string) {
    setError(null);
    setMessage(null);
    try {
      await action();
      refresh();
    } catch (err) {
      setError(errorMessage(err, fallback));
    }
  }

  async function handleAdd(event: FormEvent) {
    event.preventDefault();
    const cents = price.trim() === "" ? undefined : (parseMoneyToCents(price) ?? NaN);
    if (cents !== undefined && Number.isNaN(cents)) {
      setError("Price must be a number");
      return;
    }
    await run(
      () =>
        createMedication(token, {
          name,
          generic_name: generic || undefined,
          form: form || undefined,
          strength: strength || undefined,
          price_cents: cents,
        }),
      "Failed to add medication",
    );
    setName("");
    setGeneric("");
    setForm("");
    setStrength("");
    setPrice("");
  }

  async function savePrice(med: Medication) {
    const cents = editPrice.trim() === "" ? null : parseMoneyToCents(editPrice);
    if (editPrice.trim() !== "" && cents === null) {
      setError("Price must be a number");
      return;
    }
    await run(() => updateMedication(token, med.id, { price_cents: cents }), "Failed to save price");
    setEditingId(null);
  }

  async function handleSeed() {
    setError(null);
    try {
      const { added } = await seedCommonDrugNames(token);
      setMessage(
        added > 0
          ? `Added ${added} common drug names with no doses or prices. Set the prices you charge below.`
          : "All common drug names are already in your formulary.",
      );
      refresh();
    } catch (err) {
      setError(errorMessage(err, "Failed to add drug names"));
    }
  }

  async function handleStarterSafety() {
    setError(null);
    try {
      const { changed } = await applyStarterSafetyData(token);
      setMessage(
        changed > 0
          ? `Filled starter safety data on ${changed} drug(s). It is NOT marked reviewed - check each one under "Stock & safety".`
          : "No formulary drugs matched the starter list (or they already have safety data).",
      );
      refresh();
    } catch (err) {
      setError(errorMessage(err, "Failed to apply starter safety data"));
    }
  }

  const lowStock = meds.filter((m) => m.active && m.low_stock);
  const unpriced = meds.filter((m) => m.active && m.price_cents === null).length;

  return (
    <>
      <h2>Medications</h2>
      <p className="muted">
        Your formulary. Vets search this when prescribing, and each prescribed item is billed at the price set here.
        Drugs without a price can still be prescribed, but the invoice can't be issued until a price is entered.
      </p>

      <form className="card" onSubmit={handleAdd}>
        <h3>Add a medication</h3>
        <div className="form-grid">
          <div className="field">
            <label htmlFor="med-name">Name</label>
            <input id="med-name" value={name} onChange={(e) => setName(e.target.value)} required />
          </div>
          <div className="field">
            <label htmlFor="med-generic">Generic name</label>
            <input id="med-generic" value={generic} onChange={(e) => setGeneric(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="med-form">Form</label>
            <input id="med-form" value={form} onChange={(e) => setForm(e.target.value)} placeholder="tablet, injection..." />
          </div>
          <div className="field">
            <label htmlFor="med-strength">Strength</label>
            <input id="med-strength" value={strength} onChange={(e) => setStrength(e.target.value)} placeholder="250 mg" />
          </div>
          <div className="field">
            <label htmlFor="med-price">Price per unit</label>
            <input id="med-price" type="number" min={0} step="0.01" value={price} onChange={(e) => setPrice(e.target.value)} />
          </div>
          <button type="submit">Add</button>
        </div>
      </form>

      <CsvImport
        title="Import your formulary (CSV)"
        help="Columns: name (required), generic_name, form, strength, price, active; optional stock, reorder_level, ingredient, drug_class, unsafe_species (e.g. cat;dog). Rows matching an existing name + strength + form update its price instead of duplicating it."
        sampleFilename="formulary-example.csv"
        sampleCsv={SAMPLE_CSV}
        run={(csv, dryRun) => importMedications(token, csv, dryRun)}
        onImported={refresh}
      />

      <div className="actions" style={{ margin: "16px 0" }}>
        <input
          aria-label="Filter medications"
          placeholder="Filter by name..."
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          style={{ maxWidth: 280 }}
        />
        <label className="inline-check">
          <input type="checkbox" checked={showInactive} onChange={(e) => setShowInactive(e.target.checked)} /> Show inactive
        </label>
        <button type="button" className="secondary" onClick={() => void handleSeed()}>
          Add common drug names
        </button>
        <button type="button" className="secondary" onClick={() => void handleStarterSafety()}>
          Fill starter safety data
        </button>
      </div>
      {message && <p className="muted">{message}</p>}
      {error && <p className="error-text">{error}</p>}
      {lowStock.length > 0 && (
        <p className="warning-text">
          Low stock: {lowStock.map((m) => `${m.name} (${m.stock_quantity})`).join(", ")}
        </p>
      )}
      {unpriced > 0 && <p className="warning-text">{unpriced} medication(s) have no price yet.</p>}

      <div className="card">
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>Generic</th>
              <th>Form</th>
              <th>Strength</th>
              <th>Price / unit</th>
              <th>Stock</th>
              <th>Safety data</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {meds.flatMap((med) => [
              <tr key={med.id} style={med.active ? undefined : { opacity: 0.55 }}>
                <td>{med.name}</td>
                <td>{med.generic_name ?? "—"}</td>
                <td>{med.form ?? "—"}</td>
                <td>{med.strength ?? "—"}</td>
                <td>
                  {editingId === med.id ? (
                    <input
                      aria-label="Price"
                      type="number"
                      min={0}
                      step="0.01"
                      value={editPrice}
                      onChange={(e) => setEditPrice(e.target.value)}
                      style={{ maxWidth: 110 }}
                    />
                  ) : med.price_cents === null ? (
                    <span className="price-missing">not set</span>
                  ) : (
                    formatMoney(med.price_cents)
                  )}
                </td>
                <td>
                  {med.stock_quantity === null ? (
                    <span className="muted">not tracked</span>
                  ) : (
                    <>
                      {med.stock_quantity}
                      {med.low_stock && <span className="status-pill status-danger" style={{ marginLeft: 6 }}>low</span>}
                    </>
                  )}
                </td>
                <td>
                  {med.drug_class || med.unsafe_species.length > 0 ? (
                    <>
                      {[med.drug_class, med.unsafe_species.length > 0 ? `unsafe: ${med.unsafe_species.join("/")}` : null]
                        .filter(Boolean)
                        .join("; ")}
                      {!med.safety_verified && <span className="muted"> (unreviewed)</span>}
                    </>
                  ) : (
                    <span className="muted">none</span>
                  )}
                </td>
                <td className="actions">
                  {editingId === med.id ? (
                    <>
                      <button type="button" onClick={() => void savePrice(med)}>
                        Save
                      </button>
                      <button type="button" className="secondary" onClick={() => setEditingId(null)}>
                        Cancel
                      </button>
                    </>
                  ) : (
                    <>
                      <button
                        type="button"
                        className="secondary"
                        onClick={() => {
                          setEditingId(med.id);
                          setEditPrice(med.price_cents === null ? "" : (med.price_cents / 100).toFixed(2));
                        }}
                      >
                        Set price
                      </button>
                      <button type="button" className="secondary" onClick={() => setDetailId(detailId === med.id ? null : med.id)}>
                        Stock &amp; safety
                      </button>
                      <button
                        type="button"
                        className="secondary"
                        onClick={() => void run(() => updateMedication(token, med.id, { active: !med.active }), "Failed to update")}
                      >
                        {med.active ? "Deactivate" : "Activate"}
                      </button>
                      <button
                        type="button"
                        className="secondary"
                        onClick={() => {
                          if (window.confirm(`Delete ${med.name}?`)) {
                            void run(() => deleteMedication(token, med.id), "Failed to delete");
                          }
                        }}
                      >
                        Delete
                      </button>
                    </>
                  )}
                </td>
              </tr>,
              ...(detailId === med.id
                ? [
                    <tr key={`${med.id}-detail`}>
                      <td colSpan={8}>
                        <MedicationStockSafety token={token} med={med} onChanged={refresh} />
                      </td>
                    </tr>,
                  ]
                : []),
            ])}
            {meds.length === 0 && (
              <tr>
                <td colSpan={8} className="muted">
                  No medications yet. Import your formulary above, or add the common drug names to start from.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </>
  );
}
