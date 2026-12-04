import { apiFetch } from "./client";

export interface AssistantResult {
  intent: string;
  reply: string;
  booking: {
    appointment_id: string;
    pet_name: string;
    owner_name: string;
    scheduled_at: string;
    duration_minutes: number;
    reason: string;
    vet_name: string | null;
    room_name: string | null;
  } | null;
}

export function askAssistant(token: string, message: string): Promise<AssistantResult> {
  return apiFetch("/api/assistant", { method: "POST", token, body: { message } });
}
