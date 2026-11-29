import { apiBlob, apiFetch, apiUpload } from "./client";
import type { Pet } from "./owners";

export type DueStatus = "overdue" | "due_soon" | "ok" | "none";
export type AttachmentKind = "xray" | "lab" | "consent" | "other";

export const ATTACHMENT_KIND_LABELS: Record<AttachmentKind, string> = {
  xray: "X-ray",
  lab: "Lab result",
  consent: "Consent form",
  other: "Other",
};

export interface Vaccination {
  id: string;
  pet_id: string;
  appointment_id: string | null;
  vaccine: string;
  administered_on: string;
  next_due_on: string | null;
  batch_number: string | null;
  notes: string | null;
  due_status: DueStatus;
}

export interface DueVaccination extends Vaccination {
  pet_name: string;
  owner_id: string;
  owner_name: string;
}

export interface VaccinationInput {
  vaccine: string;
  administered_on: string;
  next_due_on?: string | null;
  batch_number?: string;
  notes?: string;
}

export interface WeightRecord {
  id: string;
  pet_id: string;
  appointment_id: string | null;
  weight_kg: number;
  recorded_at: string;
}

export interface Attachment {
  id: string;
  pet_id: string;
  appointment_id: string | null;
  kind: AttachmentKind;
  filename: string;
  content_type: string;
  size_bytes: number;
  notes: string | null;
  uploaded_by: string | null;
  created_at: string;
}

export interface TimelineEvent {
  type: "visit" | "vaccination" | "weight" | "attachment";
  at: string;
  title: string;
  detail: string | null;
  ref_id: string;
  appointment_id: string | null;
}

export function getPet(token: string, petId: string): Promise<Pet> {
  return apiFetch(`/api/pets/${petId}`, { token });
}

export function updateMedicalSummary(
  token: string,
  petId: string,
  body: { allergies?: string | null; medical_alerts?: string | null },
): Promise<Pet> {
  return apiFetch(`/api/pets/${petId}/medical-summary`, { method: "PATCH", token, body });
}

export function getTimeline(token: string, petId: string): Promise<TimelineEvent[]> {
  return apiFetch(`/api/pets/${petId}/timeline`, { token });
}

export function listVaccinations(token: string, petId: string): Promise<Vaccination[]> {
  return apiFetch(`/api/pets/${petId}/vaccinations`, { token });
}

export function addVaccination(token: string, petId: string, body: VaccinationInput): Promise<Vaccination> {
  return apiFetch(`/api/pets/${petId}/vaccinations`, { method: "POST", token, body });
}

export function deleteVaccination(token: string, petId: string, id: string): Promise<void> {
  return apiFetch(`/api/pets/${petId}/vaccinations/${id}`, { method: "DELETE", token });
}

export function listDueVaccinations(token: string, withinDays: number): Promise<DueVaccination[]> {
  return apiFetch(`/api/pets/vaccinations/due?within_days=${withinDays}`, { token });
}

export function listWeights(token: string, petId: string): Promise<WeightRecord[]> {
  return apiFetch(`/api/pets/${petId}/weights`, { token });
}

export function addWeight(token: string, petId: string, weightKg: number): Promise<WeightRecord> {
  return apiFetch(`/api/pets/${petId}/weights`, { method: "POST", token, body: { weight_kg: weightKg } });
}

export function deleteWeight(token: string, petId: string, id: string): Promise<void> {
  return apiFetch(`/api/pets/${petId}/weights/${id}`, { method: "DELETE", token });
}

export function listAttachments(token: string, petId: string): Promise<Attachment[]> {
  return apiFetch(`/api/pets/${petId}/attachments`, { token });
}

export function uploadAttachment(
  token: string,
  petId: string,
  file: File,
  kind: AttachmentKind,
  notes: string,
): Promise<Attachment> {
  const params = new URLSearchParams({ filename: file.name, kind });
  if (notes.trim()) params.set("notes", notes.trim());
  return apiUpload(`/api/pets/${petId}/attachments?${params}`, token, file);
}

export function deleteAttachment(token: string, petId: string, id: string): Promise<void> {
  return apiFetch(`/api/pets/${petId}/attachments/${id}`, { method: "DELETE", token });
}

/** Opens an attachment in a new tab (authenticated, so it goes through a blob URL). */
export async function openAttachment(token: string, petId: string, id: string): Promise<void> {
  const blob = await apiBlob(`/api/pets/${petId}/attachments/${id}/file`, token);
  const url = URL.createObjectURL(blob);
  window.open(url, "_blank", "noopener");
  window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
}
