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
  visit_durations: Record<string, number>;
  online_booking_enabled: boolean;
  booking_min_notice_hours: number;
  booking_horizon_days: number;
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
  duration_minutes: number;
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

export function getAvailability(
  token: string,
  day: string,
  opts: { reason?: string; staffId?: string; roomId?: string } = {},
): Promise<Availability> {
  const params = new URLSearchParams({ day });
  if (opts.reason) params.set("reason", opts.reason);
  if (opts.staffId) params.set("staff_id", opts.staffId);
  if (opts.roomId) params.set("room_id", opts.roomId);
  return apiFetch(`/api/settings/availability?${params}`, { token });
}

export interface Room {
  id: string;
  name: string;
  active: boolean;
}

export function listRooms(token: string): Promise<Room[]> {
  return apiFetch("/api/rooms", { token });
}

export function createRoom(token: string, name: string): Promise<Room> {
  return apiFetch("/api/rooms", { method: "POST", token, body: { name } });
}

export function updateRoom(token: string, id: string, body: { name?: string; active?: boolean }): Promise<Room> {
  return apiFetch(`/api/rooms/${id}`, { method: "PATCH", token, body });
}

export interface CalendarEntry {
  id: string;
  pet_id: string;
  pet_name: string;
  owner_name: string;
  start: string;
  end: string;
  status: string;
  reason: string | null;
  staff_id: string | null;
  room_id: string | null;
  source: string;
  triage_tier: number | null;
}

export interface CalendarData {
  start: string;
  days: { day: string; closed_reason: string | null }[];
  open_time: string;
  close_time: string;
  vets: { id: string; name: string }[];
  rooms: { id: string; name: string }[];
  entries: CalendarEntry[];
}

export function getCalendar(token: string, start: string, days: number): Promise<CalendarData> {
  return apiFetch(`/api/calendar?start=${start}&days=${days}`, { token });
}

export const WEEKDAY_LABELS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
