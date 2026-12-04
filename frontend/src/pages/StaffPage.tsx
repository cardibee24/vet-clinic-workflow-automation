import { useEffect, useState, type FormEvent } from "react";
import { useToken } from "../auth/AuthContext";
import { createStaff, listStaff, updateStaff, type StaffMember } from "../api/admin";

function errorMessage(err: unknown, fallback: string): string {
  return err instanceof Error ? err.message : fallback;
}

export function StaffPage() {
  const token = useToken();
  const [staff, setStaff] = useState<StaffMember[]>([]);
  const [name, setName] = useState("");
  const [bookable, setBookable] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function refresh() {
    listStaff(token)
      .then(setStaff)
      .catch((err) => setError(errorMessage(err, "Failed to load staff")));
  }

  useEffect(refresh, [token]);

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
    await run(() => createStaff(token, name, bookable), "Failed to add");
    setName("");
    setBookable(false);
  }

  return (
    <>
      <h2>Staff</h2>
      <p className="muted">
        Everyone here has full access. Names only decide what the audit log shows: on each device, pick who is working
        from <strong>Working as</strong> at the top (once per shift, no PIN).
      </p>

      <form className="card" onSubmit={handleAdd}>
        <h3>Add a name</h3>
        <div className="field">
          <label htmlFor="staff-name">Name (a first name or nickname is fine)</label>
          <input id="staff-name" value={name} onChange={(e) => setName(e.target.value)} required />
        </div>
        <label className="inline-check" style={{ marginTop: 8 }}>
          <input type="checkbox" checked={bookable} onChange={(e) => setBookable(e.target.checked)} /> Takes appointments (gets a calendar
          column - tick for the vet, not for reception)
        </label>
        <button type="submit" style={{ marginTop: 12 }}>
          Add
        </button>
      </form>

      {error && <p className="error-text">{error}</p>}
      <div className="card">
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>Status</th>
              <th>Takes appointments</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {staff.map((member) => (
              <tr key={member.id}>
                <td>{member.name}</td>
                <td>{member.is_active ? "Active" : "Hidden from picker"}</td>
                <td>
                  <label className="inline-check">
                    <input
                      type="checkbox"
                      checked={member.bookable}
                      onChange={(e) => void run(() => updateStaff(token, member.id, { bookable: e.target.checked }), "Failed to update")}
                    />{" "}
                    {member.bookable ? "Yes" : "No"}
                  </label>
                </td>
                <td className="actions">
                  <button
                    type="button"
                    className="secondary"
                    onClick={() =>
                      void run(() => updateStaff(token, member.id, { is_active: !member.is_active }), "Failed to update")
                    }
                  >
                    {member.is_active ? "Remove from picker" : "Restore"}
                  </button>
                </td>
              </tr>
            ))}
            {staff.length === 0 && (
              <tr>
                <td colSpan={4} className="muted">
                  No names yet.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </>
  );
}
