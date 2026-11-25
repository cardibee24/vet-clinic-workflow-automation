import { useState, type FormEvent } from "react";
import { useAuth, useToken } from "../auth/AuthContext";
import { changeOwnPassword } from "../api/admin";

const MIN_PASSWORD_LENGTH = 10;

export function ChangePasswordPage() {
  const token = useToken();
  const { logout } = useAuth();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    if (next !== confirm) {
      setError("New passwords don't match");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await changeOwnPassword(token, current, next);
      // The server invalidates existing sessions on a password change.
      logout();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to change password");
      setSaving(false);
    }
  }

  return (
    <form className="card" onSubmit={handleSubmit} style={{ maxWidth: 420 }}>
      <h2>Change password</h2>
      <div className="field">
        <label htmlFor="pw-current">Current password</label>
        <input id="pw-current" type="password" value={current} onChange={(e) => setCurrent(e.target.value)} required />
      </div>
      <div className="field">
        <label htmlFor="pw-new">New password (min {MIN_PASSWORD_LENGTH} characters)</label>
        <input
          id="pw-new"
          type="password"
          minLength={MIN_PASSWORD_LENGTH}
          value={next}
          onChange={(e) => setNext(e.target.value)}
          required
        />
      </div>
      <div className="field">
        <label htmlFor="pw-confirm">Confirm new password</label>
        <input id="pw-confirm" type="password" value={confirm} onChange={(e) => setConfirm(e.target.value)} required />
      </div>
      <button type="submit" disabled={saving} style={{ marginTop: 12 }}>
        {saving ? "Saving..." : "Change password"}
      </button>
      {error && <p className="error-text">{error}</p>}
      <p className="muted">You will be signed out and asked to log in again.</p>
    </form>
  );
}
