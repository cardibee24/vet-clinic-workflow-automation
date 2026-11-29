import { apiBlob, apiFetch, apiUpload } from "./client";

export interface Holiday {
  date: string;
  label: string;
}

export interface ClinicSettings {
  name: string;
  address: string | null;
  phone: string | null;
  email: string | null;
  tax_id: string | null;
  has_logo: boolean;
  currency: string;
  tax_label: string;
  default_tax_rate_bps: number;
  invoice_footer: string | null;
  timezone: string;
  open_time: string;
  close_time: string;
  slot_minutes: number;
  open_weekdays: number[];
  holidays: Holiday[];
  reminders_enabled: boolean;
  default_reminder_channel: "sms" | "whatsapp" | "email";
  appointment_reminder_hours: number;
  vaccination_reminder_days: number;
}

export type ClinicSettingsUpdate = Partial<Omit<ClinicSettings, "has_logo">>;

export interface Slot {
  start: string;
  taken: boolean;
}

export interface Availability {
  day: string;
  closed_reason: string | null;
  slot_minutes: number;
  slots: Slot[];
}

export function getClinicSettings(token: string): Promise<ClinicSettings> {
  return apiFetch("/api/settings", { token });
}

export function updateClinicSettings(token: string, body: ClinicSettingsUpdate): Promise<ClinicSettings> {
  return apiFetch("/api/settings", { method: "PATCH", token, body });
}

export function uploadLogo(token: string, file: File): Promise<void> {
  return apiUpload("/api/settings/logo", token, file, "PUT");
}

export function deleteLogo(token: string): Promise<void> {
  return apiFetch("/api/settings/logo", { method: "DELETE", token });
}

export function fetchLogo(token: string): Promise<Blob> {
  return apiBlob("/api/settings/logo", token);
}

export function getAvailability(token: string, day: string): Promise<Availability> {
  return apiFetch(`/api/settings/availability?day=${encodeURIComponent(day)}`, { token });
}

export const WEEKDAY_LABELS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
