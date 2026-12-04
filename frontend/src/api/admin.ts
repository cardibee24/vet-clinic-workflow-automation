import { apiFetch } from "./client";

export interface StaffMember {
  id: string;
  name: string;
  is_active: boolean;
  bookable: boolean;
}

export interface WorkingAsResult {
  access_token: string;
  staff_id: string;
  name: string;
}

export interface AuditLogEntry {
  id: string;
  at: string;
  user_email: string | null;
  actor_name: string | null;
  action: string;
  entity_type: string;
  entity_id: string | null;
  changes: Record<string, unknown> | null;
}

export function listStaff(token: string): Promise<StaffMember[]> {
  return apiFetch("/api/staff", { token });
}

export function createStaff(token: string, name: string, bookable = false): Promise<StaffMember> {
  return apiFetch("/api/staff", { method: "POST", token, body: { name, bookable } });
}

export function updateStaff(
  token: string,
  staffId: string,
  body: { name?: string; is_active?: boolean; bookable?: boolean },
): Promise<StaffMember> {
  return apiFetch(`/api/staff/${staffId}`, { method: "PATCH", token, body });
}

/** Say who is working on this device (no PIN). The returned token is used like the device's own. */
export function workingAs(token: string, staffId: string): Promise<WorkingAsResult> {
  return apiFetch("/api/auth/working-as", { method: "POST", token, body: { staff_id: staffId } });
}

export function changeOwnPassword(token: string, currentPassword: string, newPassword: string): Promise<void> {
  return apiFetch("/api/auth/change-password", {
    method: "POST",
    token,
    body: { current_password: currentPassword, new_password: newPassword },
  });
}

export function listAuditLogs(
  token: string,
  filters: { entity_type?: string; actor_name?: string } = {},
): Promise<AuditLogEntry[]> {
  const params = new URLSearchParams({ limit: "200" });
  if (filters.entity_type) params.set("entity_type", filters.entity_type);
  if (filters.actor_name) params.set("actor_name", filters.actor_name);
  return apiFetch(`/api/audit-logs?${params.toString()}`, { token });
}
