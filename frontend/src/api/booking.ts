import { apiFetch } from "./client";
import type { AppointmentReason } from "./appointments";

export interface BookingConfig {
  enabled: boolean;
  clinic_name: string;
  clinic_phone: string | null;
  reasons: { reason: AppointmentReason; minutes: number }[];
  vets: { id: string; name: string }[];
  min_notice_hours: number;
  horizon_days: number;
  open_weekdays: number[];
}

export interface BookingDay {
  day: string;
  closed_reason: string | null;
  duration_minutes: number;
  times: string[];
}

export interface BookingConfirmation {
  appointment_id: string;
  scheduled_at: string;
  duration_minutes: number;
  reason: AppointmentReason;
  pet_name: string;
  vet_name: string | null;
  clinic_name: string;
  clinic_phone: string | null;
}

/** Public: no login. */
export function getBookingConfig(): Promise<BookingConfig> {
  return apiFetch("/api/booking/config");
}

export function getBookingDay(day: string, reason: AppointmentReason, staffId?: string): Promise<BookingDay> {
  const params = new URLSearchParams({ day, reason });
  if (staffId) params.set("staff_id", staffId);
  return apiFetch(`/api/booking/availability?${params}`);
}

export function bookOnline(body: {
  pet_id: string;
  last_name: string;
  reason: AppointmentReason;
  scheduled_at: string;
  staff_id?: string;
}): Promise<BookingConfirmation> {
  return apiFetch("/api/booking", { method: "POST", body });
}
