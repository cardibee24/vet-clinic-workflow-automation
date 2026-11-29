import { useState } from "react";
import { updateOwner, type Owner } from "../api/owners";

interface Props {
  token: string;
  owner: Owner;
  onSaved: () => void;
}

/** Per-owner reminder settings: preferred channel (or the clinic default) and opt-out. */
export function ReminderPreferences({ token, owner, onSaved }: Props) {
  const [channel, setChannel] = useState<string>(owner.preferred_channel ?? "");
  const [optOut, setOptOut] = useState(Boolean(owner.reminders_opt_out));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  async function save() {
    setSaving(true);
    setError(null);
    try {
      await updateOwner(token, owner.id, {
        preferred_channel: (channel || null) as Owner["preferred_channel"],
        reminders_opt_out: optOut,
      });
      setSaved(true);
      onSaved();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="card">
      <h3>Reminders</h3>
      <div className="actions">
        <select
          aria-label="Reminder channel"
          value={channel}
          onChange={(e) => {
            setChannel(e.target.value);
            setSaved(false);
          }}
          style={{ maxWidth: 220 }}
          disabled={optOut}
        >
          <option value="">Clinic default channel</option>
          <option value="sms">SMS</option>
          <option value="whatsapp">WhatsApp</option>
          <option value="email">Email</option>
        </select>
        <label className="inline-check">
          <input
            type="checkbox"
            checked={optOut}
            onChange={(e) => {
              setOptOut(e.target.checked);
              setSaved(false);
            }}
          />{" "}
          Do not send reminders to this owner
        </label>
        <button type="button" disabled={saving} onClick={() => void save()}>
          {saving ? "Saving..." : "Save"}
        </button>
        {saved && <span className="muted">Saved.</span>}
      </div>
      {error && <p className="error-text">{error}</p>}
    </div>
  );
}
