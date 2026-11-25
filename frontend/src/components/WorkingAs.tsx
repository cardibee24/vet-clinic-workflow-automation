import { useEffect, useState } from "react";
import { listStaff, type StaffMember } from "../api/admin";
import { useAuth } from "../auth/AuthContext";

/** One-tap "who is working on this device" picker. No PIN: it only decides which
 * name the audit log records. Pick once per shift, not per patient. */
export function WorkingAs() {
  const { state, workingAs, pickWorker, clearWorker } = useAuth();
  const [staff, setStaff] = useState<StaffMember[]>([]);
  const [error, setError] = useState<string | null>(null);
  const deviceToken = state.status === "signed-in" ? state.token : "";

  useEffect(() => {
    if (!deviceToken) return;
    listStaff(deviceToken)
      .then((rows) => setStaff(rows.filter((s) => s.is_active)))
      .catch(() => setStaff([]));
  }, [deviceToken]);

  if (staff.length === 0) return null;

  return (
    <label className="muted" style={{ display: "flex", alignItems: "center", gap: 6 }}>
      Working as
      <select
        value={workingAs?.staffId ?? ""}
        onChange={(e) => {
          setError(null);
          if (!e.target.value) {
            clearWorker();
            return;
          }
          pickWorker(e.target.value).catch((err) =>
            setError(err instanceof Error ? err.message : "Could not switch"),
          );
        }}
      >
        <option value="">(nobody picked)</option>
        {staff.map((s) => (
          <option key={s.id} value={s.id}>
            {s.name}
          </option>
        ))}
      </select>
      {error && <span className="error-text">{error}</span>}
    </label>
  );
}
