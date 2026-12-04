import { useEffect, useState, type ChangeEvent, type FormEvent } from "react";
import { useToken } from "../auth/AuthContext";
import {
  deleteLogo,
  getClinicSettings,
  updateClinicSettings,
  uploadLogo,
  WEEKDAY_LABELS,
  type ClinicSettings,
  type Holiday,
} from "../api/clinic";
import { useClinic } from "../clinic/ClinicContext";
import { APPOINTMENT_REASON_LABELS } from "../api/appointments";
import { RoomsCard } from "../components/RoomsCard";

function errorMessage(err: unknown, fallback: string): string {
  return err instanceof Error ? err.message : fallback;
}

/** "09:00:00" -> "09:00" for <input type="time">. */
const hhmm = (value: string) => value.slice(0, 5);

export function SettingsPage() {
  const token = useToken();
  const { logoUrl, refresh: refreshClinic } = useClinic();
  const [form, setForm] = useState<ClinicSettings | null>(null);
  const [taxPercent, setTaxPercent] = useState("0");
  const [holidayDate, setHolidayDate] = useState("");
  const [holidayLabel, setHolidayLabel] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    getClinicSettings(token)
      .then((settings) => {
        setForm(settings);
        setTaxPercent((settings.default_tax_rate_bps / 100).toString());
      })
      .catch((err) => setError(errorMessage(err, "Failed to load settings")));
  }, [token]);

  if (!form) return error ? <p className="error-text">{error}</p> : <p>Loading settings...</p>;

  function set<K extends keyof ClinicSettings>(key: K, value: ClinicSettings[K]) {
    setForm((current) => (current ? { ...current, [key]: value } : current));
    setSaved(false);
  }

  function toggleWeekday(day: number) {
    if (!form) return;
    const days = form.open_weekdays.includes(day) ? form.open_weekdays.filter((d) => d !== day) : [...form.open_weekdays, day];
    set("open_weekdays", days.sort());
  }

  function addHoliday() {
    if (!form || !holidayDate) return;
    const next: Holiday[] = [...form.holidays.filter((h) => h.date !== holidayDate), { date: holidayDate, label: holidayLabel }];
    set("holidays", next.sort((a, b) => a.date.localeCompare(b.date)));
    setHolidayDate("");
    setHolidayLabel("");
  }

  async function handleSave(event: FormEvent) {
    event.preventDefault();
    if (!form) return;
    const percent = Number.parseFloat(taxPercent);
    if (!Number.isFinite(percent) || percent < 0 || percent > 100) {
      setError("Tax rate must be between 0 and 100%");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const { has_logo: _hasLogo, ...rest } = form;
      const updated = await updateClinicSettings(token, {
        ...rest,
        default_tax_rate_bps: Math.round(percent * 100),
        address: form.address || null,
        phone: form.phone || null,
        email: form.email || null,
        tax_id: form.tax_id || null,
        invoice_footer: form.invoice_footer || null,
      });
      setForm(updated);
      setSaved(true);
      await refreshClinic();
    } catch (err) {
      setError(errorMessage(err, "Failed to save settings"));
    } finally {
      setSaving(false);
    }
  }

  async function handleLogo(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    setError(null);
    try {
      await uploadLogo(token, file);
      setForm(await getClinicSettings(token));
      await refreshClinic();
    } catch (err) {
      setError(errorMessage(err, "Failed to upload logo"));
    }
  }

  async function handleRemoveLogo() {
    setError(null);
    try {
      await deleteLogo(token);
      setForm(await getClinicSettings(token));
      await refreshClinic();
    } catch (err) {
      setError(errorMessage(err, "Failed to remove logo"));
    }
  }

  return (
    <form onSubmit={handleSave}>
      <h2>Clinic settings</h2>

      <div className="card">
        <h3>Clinic details</h3>
        <p className="muted">Shown at the top of invoices, prescriptions and consent forms.</p>
        <div className="form-grid">
          <div className="field">
            <label htmlFor="clinic-name">Clinic name</label>
            <input id="clinic-name" value={form.name} onChange={(e) => set("name", e.target.value)} required />
          </div>
          <div className="field">
            <label htmlFor="clinic-phone">Phone</label>
            <input id="clinic-phone" value={form.phone ?? ""} onChange={(e) => set("phone", e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="clinic-email">Email</label>
            <input id="clinic-email" type="email" value={form.email ?? ""} onChange={(e) => set("email", e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="clinic-taxid">Tax / registration ID</label>
            <input id="clinic-taxid" value={form.tax_id ?? ""} onChange={(e) => set("tax_id", e.target.value)} />
          </div>
        </div>
        <div className="field" style={{ marginTop: 12 }}>
          <label htmlFor="clinic-address">Address</label>
          <textarea id="clinic-address" rows={2} value={form.address ?? ""} onChange={(e) => set("address", e.target.value)} />
        </div>
        <div className="field" style={{ marginTop: 12 }}>
          <label>Logo (PNG, JPEG or WebP, up to 512 KB)</label>
          <div className="actions">
            {logoUrl && form.has_logo && <img src={logoUrl} alt="Clinic logo" className="logo-preview" />}
            <label className="file-button">
              {form.has_logo ? "Replace logo" : "Upload logo"}
              <input type="file" accept="image/png,image/jpeg,image/webp" onChange={(e) => void handleLogo(e)} hidden />
            </label>
            {form.has_logo && (
              <button type="button" className="secondary" onClick={() => void handleRemoveLogo()}>
                Remove
              </button>
            )}
          </div>
        </div>
      </div>

      <div className="card">
        <h3>Billing</h3>
        <p className="muted">
          Currency and tax are copied onto each new invoice, so changing them never alters invoices already created. Check
          your local tax and e-invoicing rules: this prints a standard invoice and does not file anything with a tax
          authority.
        </p>
        <div className="form-grid">
          <div className="field">
            <label htmlFor="currency">Currency (ISO code)</label>
            <input
              id="currency"
              value={form.currency}
              maxLength={3}
              onChange={(e) => set("currency", e.target.value.toUpperCase())}
              placeholder="USD, MYR, EUR..."
              required
            />
          </div>
          <div className="field">
            <label htmlFor="tax-label">Tax name</label>
            <input id="tax-label" value={form.tax_label} onChange={(e) => set("tax_label", e.target.value)} placeholder="VAT, GST, SST..." required />
          </div>
          <div className="field">
            <label htmlFor="tax-rate">Default tax rate (%)</label>
            <input id="tax-rate" type="number" min={0} max={100} step="0.01" value={taxPercent} onChange={(e) => { setTaxPercent(e.target.value); setSaved(false); }} />
          </div>
        </div>
        <div className="field" style={{ marginTop: 12 }}>
          <label htmlFor="invoice-footer">Invoice footer</label>
          <textarea
            id="invoice-footer"
            rows={2}
            value={form.invoice_footer ?? ""}
            onChange={(e) => set("invoice_footer", e.target.value)}
            placeholder="Payment instructions, bank details, thank-you note..."
          />
        </div>
      </div>

      <div className="card">
        <h3>Opening hours</h3>
        <div className="form-grid">
          <div className="field">
            <label htmlFor="timezone">Timezone</label>
            <input id="timezone" value={form.timezone} onChange={(e) => set("timezone", e.target.value)} placeholder="Asia/Kuala_Lumpur" required />
          </div>
          <div className="field">
            <label htmlFor="open-time">Opens</label>
            <input id="open-time" type="time" value={hhmm(form.open_time)} onChange={(e) => set("open_time", e.target.value)} required />
          </div>
          <div className="field">
            <label htmlFor="close-time">Closes</label>
            <input id="close-time" type="time" value={hhmm(form.close_time)} onChange={(e) => set("close_time", e.target.value)} required />
          </div>
          <div className="field">
            <label htmlFor="slot-minutes">Appointment length (minutes)</label>
            <input id="slot-minutes" type="number" min={5} max={240} step={5} value={form.slot_minutes} onChange={(e) => set("slot_minutes", Number(e.target.value))} required />
          </div>
        </div>
        <div className="field" style={{ marginTop: 12 }}>
          <label>Open on</label>
          <div className="actions">
            {WEEKDAY_LABELS.map((label, day) => (
              <label key={label} className="inline-check">
                <input type="checkbox" checked={form.open_weekdays.includes(day)} onChange={() => toggleWeekday(day)} /> {label}
              </label>
            ))}
          </div>
        </div>
        <div className="field" style={{ marginTop: 12 }}>
          <label htmlFor="holiday-date">Holidays and closures</label>
          <div className="actions">
            <input id="holiday-date" type="date" value={holidayDate} onChange={(e) => setHolidayDate(e.target.value)} style={{ maxWidth: 170 }} />
            <input aria-label="Holiday name" value={holidayLabel} onChange={(e) => setHolidayLabel(e.target.value)} placeholder="Name (optional)" style={{ maxWidth: 220 }} />
            <button type="button" className="secondary" disabled={!holidayDate} onClick={addHoliday}>
              Add
            </button>
          </div>
          {form.holidays.length > 0 && (
            <ul className="plain-list">
              {form.holidays.map((holiday) => (
                <li key={holiday.date}>
                  {holiday.date} {holiday.label && <span className="muted">&middot; {holiday.label}</span>}{" "}
                  <button
                    type="button"
                    className="chip"
                    onClick={() => set("holidays", form.holidays.filter((h) => h.date !== holiday.date))}
                  >
                    Remove
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>

      <div className="card">
        <h3>Calendar and booking</h3>
        <p className="muted">How long each visit type takes. Calendars use these to block the right amount of time.</p>
        <div className="form-grid">
          {Object.entries(APPOINTMENT_REASON_LABELS).map(([reason, label]) => (
            <div className="field" key={reason}>
              <label htmlFor={`dur-${reason}`}>{label} (minutes)</label>
              <input
                id={`dur-${reason}`}
                type="number"
                min={5}
                max={480}
                step={5}
                value={form.visit_durations[reason] ?? 30}
                onChange={(e) => set("visit_durations", { ...form.visit_durations, [reason]: Number(e.target.value) })}
              />
            </div>
          ))}
        </div>
        <RoomsCard token={token} />
        <h4>Online booking page</h4>
        <label className="inline-check">
          <input type="checkbox" checked={form.online_booking_enabled} onChange={(e) => set("online_booking_enabled", e.target.checked)} /> Let
          clients book visits at <code>{window.location.origin}/book</code>
        </label>
        <p className="muted">
          Clients identify themselves with their phone number and last name, can only add a visit to a free time (never see or change
          anyone else's), and can't book emergencies.
        </p>
        <div className="form-grid">
          <div className="field">
            <label htmlFor="notice-hours">Minimum notice (hours)</label>
            <input id="notice-hours" type="number" min={0} max={336} value={form.booking_min_notice_hours} onChange={(e) => set("booking_min_notice_hours", Number(e.target.value))} />
          </div>
          <div className="field">
            <label htmlFor="horizon-days">Book up to this many days ahead</label>
            <input id="horizon-days" type="number" min={1} max={365} value={form.booking_horizon_days} onChange={(e) => set("booking_horizon_days", Number(e.target.value))} />
          </div>
        </div>
      </div>

      <div className="card">
        <h3>Reminders</h3>
        <p className="muted">
          Appointment and vaccination reminders go out automatically by the channel you choose. Owners can be opted out or
          given a different channel on their own page.
        </p>
        <label className="inline-check">
          <input type="checkbox" checked={form.reminders_enabled} onChange={(e) => set("reminders_enabled", e.target.checked)} /> Send
          reminders
        </label>
        <div className="form-grid" style={{ marginTop: 12 }}>
          <div className="field">
            <label htmlFor="reminder-channel">Default channel</label>
            <select id="reminder-channel" value={form.default_reminder_channel} onChange={(e) => set("default_reminder_channel", e.target.value as ClinicSettings["default_reminder_channel"])}>
              <option value="sms">SMS</option>
              <option value="whatsapp">WhatsApp</option>
              <option value="email">Email</option>
            </select>
          </div>
          <div className="field">
            <label htmlFor="appt-hours">Remind this many hours before a visit</label>
            <input id="appt-hours" type="number" min={1} max={336} value={form.appointment_reminder_hours} onChange={(e) => set("appointment_reminder_hours", Number(e.target.value))} />
          </div>
          <div className="field">
            <label htmlFor="vac-days">Remind this many days before a vaccine is due</label>
            <input id="vac-days" type="number" min={1} max={90} value={form.vaccination_reminder_days} onChange={(e) => set("vaccination_reminder_days", Number(e.target.value))} />
          </div>
        </div>
      </div>

      {error && <p className="error-text">{error}</p>}
      <div className="actions">
        <button type="submit" disabled={saving}>
          {saving ? "Saving..." : "Save settings"}
        </button>
        {saved && <span className="muted">Saved.</span>}
      </div>
    </form>
  );
}
