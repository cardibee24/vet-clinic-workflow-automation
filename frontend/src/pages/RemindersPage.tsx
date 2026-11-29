import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useToken } from "../auth/AuthContext";
import {
  cancelReminder,
  listReminders,
  reminderStats,
  retryReminder,
  runReminderQueue,
  type Reminder,
  type ReminderStatus,
} from "../api/reminders";
import { listDueVaccinations, type DueVaccination } from "../api/records";
import { useClinic } from "../clinic/ClinicContext";
import { formatDate, formatDateTime, statusPillClass } from "../lib/format";

const STATUSES: ReminderStatus[] = ["pending", "sent", "delivered", "failed", "cancelled"];

const PILL: Record<ReminderStatus, string> = {
  pending: "status-warning",
  sent: "status-info",
  delivered: "status-success",
  failed: "status-danger",
  cancelled: "",
};

const CHANNEL_LABELS = { sms: "SMS", whatsapp: "WhatsApp", email: "Email" } as const;

function errorMessage(err: unknown, fallback: string): string {
  return err instanceof Error ? err.message : fallback;
}

export function RemindersPage() {
  const token = useToken();
  const { settings } = useClinic();
  const [filter, setFilter] = useState<ReminderStatus | "">("");
  const [reminders, setReminders] = useState<Reminder[]>([]);
  const [stats, setStats] = useState<Record<ReminderStatus, number> | null>(null);
  const [due, setDue] = useState<DueVaccination[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const [running, setRunning] = useState(false);

  const refresh = useCallback(() => {
    listReminders(token, filter || undefined)
      .then(setReminders)
      .catch((err) => setError(errorMessage(err, "Failed to load reminders")));
    reminderStats(token).then(setStats).catch(() => setStats(null));
    listDueVaccinations(token, 30).then(setDue).catch(() => setDue([]));
  }, [token, filter]);

  useEffect(refresh, [refresh]);

  async function act(action: () => Promise<unknown>, fallback: string) {
    setError(null);
    try {
      await action();
      refresh();
    } catch (err) {
      setError(errorMessage(err, fallback));
    }
  }

  async function handleRun() {
    setRunning(true);
    setError(null);
    setInfo(null);
    try {
      const result = await runReminderQueue(token);
      setInfo(
        `Queued ${result.queued} new, sent ${result.sent}, failed ${result.failed}, retrying ${result.retry}.` +
          (result.provider === "log" ? " Test mode: messages were only written to the server log, nothing was sent." : ""),
      );
      refresh();
    } catch (err) {
      setError(errorMessage(err, "Failed to run the queue"));
    } finally {
      setRunning(false);
    }
  }

  return (
    <>
      <h2>Reminders</h2>
      {settings && !settings.reminders_enabled && (
        <p className="warning-text">
          Reminders are switched off, so nothing new is being queued. Turn them on in <Link to="/settings">Settings</Link>.
        </p>
      )}
      <p className="muted">
        Appointment and vaccination reminders are queued automatically and sent by a background worker every 30 seconds.
        Delivery is tracked per message.
      </p>

      {stats && (
        <div className="actions" style={{ margin: "12px 0" }}>
          {STATUSES.map((status) => (
            <span key={status} className={`status-pill ${PILL[status]}`}>
              {status}: {stats[status] ?? 0}
            </span>
          ))}
        </div>
      )}

      <div className="actions" style={{ marginBottom: 12 }}>
        <select aria-label="Filter by status" value={filter} onChange={(e) => setFilter(e.target.value as ReminderStatus | "")} style={{ maxWidth: 200 }}>
          <option value="">All statuses</option>
          {STATUSES.map((status) => (
            <option key={status} value={status}>
              {status}
            </option>
          ))}
        </select>
        <button type="button" disabled={running} onClick={() => void handleRun()}>
          {running ? "Running..." : "Send due reminders now"}
        </button>
      </div>
      {info && <p className="muted">{info}</p>}
      {error && <p className="error-text">{error}</p>}

      <div className="card">
        <table>
          <thead>
            <tr>
              <th>For</th>
              <th>Message</th>
              <th>Via</th>
              <th>Send at</th>
              <th>Status</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {reminders.map((reminder) => (
              <tr key={reminder.id}>
                <td>
                  <Link to={`/owners/${reminder.owner_id}`}>{reminder.owner_name}</Link>
                  <div className="muted">{reminder.recipient}</div>
                </td>
                <td style={{ maxWidth: 360 }}>
                  {reminder.body}
                  {reminder.last_error && <div className="error-text">{reminder.last_error}</div>}
                </td>
                <td>{CHANNEL_LABELS[reminder.channel]}</td>
                <td>
                  {formatDateTime(reminder.send_at)}
                  {reminder.delivered_at && <div className="muted">delivered {formatDateTime(reminder.delivered_at)}</div>}
                  {!reminder.delivered_at && reminder.sent_at && <div className="muted">sent {formatDateTime(reminder.sent_at)}</div>}
                </td>
                <td>
                  <span className={`status-pill ${PILL[reminder.status]}`}>{reminder.status}</span>
                  {reminder.attempts > 0 && <div className="muted">{reminder.attempts} attempt(s)</div>}
                </td>
                <td className="actions">
                  {reminder.status === "pending" && (
                    <button type="button" className="secondary" onClick={() => void act(() => cancelReminder(token, reminder.id), "Failed to cancel")}>
                      Cancel
                    </button>
                  )}
                  {(reminder.status === "failed" || reminder.status === "cancelled") && (
                    <button type="button" className="secondary" onClick={() => void act(() => retryReminder(token, reminder.id), "Failed to retry")}>
                      Retry
                    </button>
                  )}
                </td>
              </tr>
            ))}
            {reminders.length === 0 && (
              <tr>
                <td colSpan={6} className="muted">
                  No reminders yet.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      <h3>Vaccinations due or overdue (next 30 days)</h3>
      <p className="muted">The recall list: call or message these owners to book a booster.</p>
      <div className="card">
        <table>
          <thead>
            <tr>
              <th>Pet</th>
              <th>Owner</th>
              <th>Vaccine</th>
              <th>Due</th>
            </tr>
          </thead>
          <tbody>
            {due.map((vaccination) => (
              <tr key={vaccination.id}>
                <td>
                  <Link to={`/pets/${vaccination.pet_id}`}>{vaccination.pet_name}</Link>
                </td>
                <td>
                  <Link to={`/owners/${vaccination.owner_id}`}>{vaccination.owner_name}</Link>
                </td>
                <td>{vaccination.vaccine}</td>
                <td>
                  <span className={`status-pill ${statusPillClass(vaccination.due_status === "overdue" ? "cancelled" : "in_progress")}`}>
                    {vaccination.due_status === "overdue" ? "Overdue" : "Due soon"}
                  </span>{" "}
                  {vaccination.next_due_on && formatDate(vaccination.next_due_on)}
                </td>
              </tr>
            ))}
            {due.length === 0 && (
              <tr>
                <td colSpan={4} className="muted">
                  Nothing due in the next 30 days.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </>
  );
}
