import { apiFetch } from "./client";

export interface DurationSummary {
  samples: number;
  average: number | null;
  median: number | null;
  p90: number | null;
}

export interface Insights {
  start: string;
  end: string;
  currency: string;
  revenue: {
    total_cents: number;
    invoice_count: number;
    by_day: { day: string; cents: number }[];
    by_vet: { staff_id: string | null; name: string; cents: number; invoices: number }[];
    by_service: { name: string; cents: number; quantity: number }[];
  };
  appointments: {
    booked_total: number;
    completed: number;
    no_show: number;
    cancelled: number;
    unresolved: number;
    no_show_rate: number | null;
  };
  timings: {
    wait_minutes: DurationSummary;
    consult_minutes: DurationSummary;
  };
  unpaid: {
    total_cents: number;
    count: number;
    buckets: { label: string; count: number; cents: number }[];
    oldest: { invoice_id: string; owner_name: string; cents: number; days_overdue: number; due_date: string }[];
  };
}

export function getInsights(token: string, start: string, end: string): Promise<Insights> {
  return apiFetch(`/api/insights?start=${start}&end=${end}`, { token });
}
