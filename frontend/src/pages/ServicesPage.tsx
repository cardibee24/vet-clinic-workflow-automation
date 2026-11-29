import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useToken } from "../auth/AuthContext";
import {
  createService,
  deleteService,
  importServices,
  listServices,
  updateService,
  type Service,
} from "../api/catalog";
import { CsvImport } from "../components/CsvImport";
import { formatMoney, parseMoneyToCents } from "../lib/format";

const SAMPLE_CSV = "name,price,category,active\nGeneral exam,45.00,Consultation,yes\nRabies vaccination,30.00,Vaccination,yes\n";

function errorMessage(err: unknown, fallback: string): string {
  return err instanceof Error ? err.message : fallback;
}

export function ServicesPage() {
  const token = useToken();
  const [services, setServices] = useState<Service[]>([]);
  const [showInactive, setShowInactive] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [name, setName] = useState("");
  const [category, setCategory] = useState("");
  const [price, setPrice] = useState("");

  const [editingId, setEditingId] = useState<string | null>(null);
  const [editPrice, setEditPrice] = useState("");

  const refresh = useCallback(() => {
    listServices(token, showInactive)
      .then(setServices)
      .catch((err) => setError(errorMessage(err, "Failed to load the price list")));
  }, [token, showInactive]);

  useEffect(refresh, [refresh]);

  async function run(action: () => Promise<unknown>, fallback: string) {
    setError(null);
    try {
      await action();
      refresh();
    } catch (err) {
      setError(errorMessage(err, fallback));
    }
  }

  async function handleAdd(event: FormEvent) {
    event.preventDefault();
    const cents = parseMoneyToCents(price);
    if (cents === null) {
      setError("Price must be a number");
      return;
    }
    await run(() => createService(token, { name, category: category || undefined, price_cents: cents }), "Failed to add service");
    setName("");
    setCategory("");
    setPrice("");
  }

  async function savePrice(service: Service) {
    const cents = parseMoneyToCents(editPrice);
    if (cents === null) {
      setError("Price must be a number");
      return;
    }
    await run(() => updateService(token, service.id, { price_cents: cents }), "Failed to save price");
    setEditingId(null);
  }

  return (
    <>
      <h2>Price list</h2>
      <p className="muted">
        The services you charge for. Invoices use these prices - the AI only picks which services were performed, it never
        sets a price. A new clinic should start here: with an empty list, drafted charges come out unpriced.
      </p>

      <form className="card" onSubmit={handleAdd}>
        <h3>Add a service</h3>
        <div className="form-grid">
          <div className="field">
            <label htmlFor="svc-name">Name</label>
            <input id="svc-name" value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. General exam" required />
          </div>
          <div className="field">
            <label htmlFor="svc-category">Category</label>
            <input id="svc-category" value={category} onChange={(e) => setCategory(e.target.value)} placeholder="Vaccination, Dental..." />
          </div>
          <div className="field">
            <label htmlFor="svc-price">Price</label>
            <input id="svc-price" type="number" min={0} step="0.01" value={price} onChange={(e) => setPrice(e.target.value)} required />
          </div>
          <button type="submit">Add</button>
        </div>
      </form>

      <CsvImport
        title="Import your price list (CSV)"
        help="Columns: name and price (required), category, active. A name that already exists has its price updated."
        sampleFilename="price-list-example.csv"
        sampleCsv={SAMPLE_CSV}
        run={(csv, dryRun) => importServices(token, csv, dryRun)}
        onImported={refresh}
      />

      <div className="actions" style={{ margin: "16px 0" }}>
        <label className="inline-check">
          <input type="checkbox" checked={showInactive} onChange={(e) => setShowInactive(e.target.checked)} /> Show inactive
        </label>
      </div>
      {error && <p className="error-text">{error}</p>}

      <div className="card">
        <table>
          <thead>
            <tr>
              <th>Service</th>
              <th>Category</th>
              <th>Price</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {services.map((service) => (
              <tr key={service.id} style={service.active ? undefined : { opacity: 0.55 }}>
                <td>{service.name}</td>
                <td>{service.category ?? "—"}</td>
                <td>
                  {editingId === service.id ? (
                    <input
                      aria-label="Price"
                      type="number"
                      min={0}
                      step="0.01"
                      value={editPrice}
                      onChange={(e) => setEditPrice(e.target.value)}
                      style={{ maxWidth: 110 }}
                    />
                  ) : (
                    formatMoney(service.price_cents)
                  )}
                </td>
                <td className="actions">
                  {editingId === service.id ? (
                    <>
                      <button type="button" onClick={() => void savePrice(service)}>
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
                          setEditingId(service.id);
                          setEditPrice((service.price_cents / 100).toFixed(2));
                        }}
                      >
                        Edit price
                      </button>
                      <button
                        type="button"
                        className="secondary"
                        onClick={() => void run(() => updateService(token, service.id, { active: !service.active }), "Failed to update")}
                      >
                        {service.active ? "Deactivate" : "Activate"}
                      </button>
                      <button
                        type="button"
                        className="secondary"
                        onClick={() => {
                          if (window.confirm(`Delete ${service.name}?`)) {
                            void run(() => deleteService(token, service.id), "Failed to delete");
                          }
                        }}
                      >
                        Delete
                      </button>
                    </>
                  )}
                </td>
              </tr>
            ))}
            {services.length === 0 && (
              <tr>
                <td colSpan={4} className="muted">
                  No services yet. Add the things you bill for most (exam, vaccination, dental...) or import a CSV.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </>
  );
}
