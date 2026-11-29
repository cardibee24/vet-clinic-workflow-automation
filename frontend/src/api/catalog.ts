import { apiFetch } from "./client";

export interface Service {
  id: string;
  name: string;
  category: string | null;
  price_cents: number;
  active: boolean;
}

export interface Medication {
  id: string;
  name: string;
  generic_name: string | null;
  form: string | null;
  strength: string | null;
  price_cents: number | null;
  active: boolean;
}

export interface PrescriptionItem {
  id: string;
  appointment_id: string;
  medication_id: string | null;
  name: string;
  dose: string | null;
  frequency: string | null;
  duration: string | null;
  quantity: number;
  unit_price_cents: number | null;
  instructions: string | null;
}

export interface PrescriptionItemInput {
  medication_id?: string;
  name?: string;
  unit_price_cents?: number;
  dose?: string;
  frequency?: string;
  duration?: string;
  quantity?: number;
  instructions?: string;
}

export interface ImportResult {
  dry_run: boolean;
  created: number;
  updated: number;
  skipped: number;
  errors: { row: number; message: string }[];
  notes: string[];
}

/** "Amoxicillin 250 mg tablet" style label for a formulary entry. */
export function medicationLabel(med: Medication): string {
  return [med.name, med.strength, med.form].filter(Boolean).join(" ");
}

// ---- price list
export function listServices(token: string, includeInactive = false): Promise<Service[]> {
  return apiFetch(`/api/services?include_inactive=${includeInactive}`, { token });
}

export function createService(
  token: string,
  body: { name: string; category?: string; price_cents: number },
): Promise<Service> {
  return apiFetch("/api/services", { method: "POST", token, body });
}

export function updateService(
  token: string,
  id: string,
  body: Partial<Pick<Service, "name" | "category" | "price_cents" | "active">>,
): Promise<Service> {
  return apiFetch(`/api/services/${id}`, { method: "PATCH", token, body });
}

export function deleteService(token: string, id: string): Promise<void> {
  return apiFetch(`/api/services/${id}`, { method: "DELETE", token });
}

export function importServices(token: string, csv: string, dryRun: boolean): Promise<ImportResult> {
  return apiFetch("/api/services/import", { method: "POST", token, body: { csv, dry_run: dryRun } });
}

// ---- formulary
export function searchMedications(token: string, q: string, includeInactive = false): Promise<Medication[]> {
  const params = new URLSearchParams({ include_inactive: String(includeInactive) });
  if (q.trim()) params.set("q", q.trim());
  return apiFetch(`/api/medications?${params}`, { token });
}

export function createMedication(
  token: string,
  body: Partial<Omit<Medication, "id" | "active">> & { name: string },
): Promise<Medication> {
  return apiFetch("/api/medications", { method: "POST", token, body });
}

export function updateMedication(
  token: string,
  id: string,
  body: Partial<Omit<Medication, "id">>,
): Promise<Medication> {
  return apiFetch(`/api/medications/${id}`, { method: "PATCH", token, body });
}

export function deleteMedication(token: string, id: string): Promise<void> {
  return apiFetch(`/api/medications/${id}`, { method: "DELETE", token });
}

export function importMedications(token: string, csv: string, dryRun: boolean): Promise<ImportResult> {
  return apiFetch("/api/medications/import", { method: "POST", token, body: { csv, dry_run: dryRun } });
}

export function seedCommonDrugNames(token: string): Promise<{ added: number }> {
  return apiFetch("/api/medications/seed-common-names", { method: "POST", token });
}

// ---- prescriptions
export function listPrescriptionItems(token: string, appointmentId: string): Promise<PrescriptionItem[]> {
  return apiFetch(`/api/appointments/${appointmentId}/prescription-items`, { token });
}

export function addPrescriptionItem(
  token: string,
  appointmentId: string,
  body: PrescriptionItemInput,
): Promise<PrescriptionItem> {
  return apiFetch(`/api/appointments/${appointmentId}/prescription-items`, { method: "POST", token, body });
}

export function updatePrescriptionItem(
  token: string,
  appointmentId: string,
  itemId: string,
  body: PrescriptionItemInput,
): Promise<PrescriptionItem> {
  return apiFetch(`/api/appointments/${appointmentId}/prescription-items/${itemId}`, { method: "PATCH", token, body });
}

export function deletePrescriptionItem(token: string, appointmentId: string, itemId: string): Promise<void> {
  return apiFetch(`/api/appointments/${appointmentId}/prescription-items/${itemId}`, { method: "DELETE", token });
}

// ---- data import
export function importClientsPets(token: string, csv: string, dryRun: boolean): Promise<ImportResult> {
  return apiFetch("/api/import/clients-pets", { method: "POST", token, body: { csv, dry_run: dryRun } });
}

export function importHistory(token: string, csv: string, dryRun: boolean): Promise<ImportResult> {
  return apiFetch("/api/import/history", { method: "POST", token, body: { csv, dry_run: dryRun } });
}
