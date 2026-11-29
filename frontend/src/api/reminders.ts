import { apiFetch } from "./client";

export type ReminderStatus = "pending" | "sent" | "delivered" | "failed" | "cancelled";

export interface Reminder {
  id: string;
  kind: "appointment" | "vaccination";
  channel: "sms" | "whatsapp" | "email";
  status: ReminderStatus;
  owner_id: string;
  owner_name: string;
  appointment_id: string | null;
  vaccination_id: string | null;
  recipient: string;
  subject: string | null;
  body: string;
  send_at: string;
  attempts: number;
  last_error: string | null;
  sent_at: string | null;
  delivered_at: string | null;
}

export interface RunResult {
  queued: number;
  sent: number;
  failed: number;
  retry: number;
  cancelled: number;
  provider: string;
}

export function listReminders(token: string, status?: ReminderStatus): Promise<Reminder[]> {
  return apiFetch(`/api/reminders${status ? `?status=${status}` : ""}`, { token });
}

export function reminderStats(token: string): Promise<Record<ReminderStatus, number>> {
  return apiFetch("/api/reminders/stats", { token });
}

export function runReminderQueue(token: string): Promise<RunResult> {
  return apiFetch("/api/reminders/run", { method: "POST", token });
}

export function retryReminder(token: string, id: string): Promise<Reminder> {
  return apiFetch(`/api/reminders/${id}/retry`, { method: "POST", token });
}

export function cancelReminder(token: string, id: string): Promise<Reminder> {
  return apiFetch(`/api/reminders/${id}/cancel`, { method: "POST", token });
}
