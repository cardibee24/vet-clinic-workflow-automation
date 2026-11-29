export function formatDateTime(iso: string): string {
  return new Date(iso).toLocaleString();
}

// The clinic's currency (Settings page). Pages that show an invoice pass that
// invoice's own currency instead, so old invoices never get relabelled.
let defaultCurrency = "USD";

export function setDefaultCurrency(currency: string): void {
  defaultCurrency = currency;
}

export function formatMoney(cents: number, currency: string = defaultCurrency): string {
  return (cents / 100).toLocaleString(undefined, { style: "currency", currency });
}

/** "12.50" -> 1250. NaN-safe: returns null when the text isn't a non-negative amount. */
export function parseMoneyToCents(text: string): number | null {
  const value = Number.parseFloat(text);
  return Number.isFinite(value) && value >= 0 ? Math.round(value * 100) : null;
}

export function formatDate(iso: string): string {
  return new Date(iso).toLocaleDateString();
}

/** Basis points as a percentage string: 825 -> "8.25". */
export function bpsToPercent(bps: number): string {
  return (bps / 100).toString();
}

const STATUS_PILL_CLASSES: Record<string, string> = {
  checked_in: "status-info",
  issued: "status-info",
  in_progress: "status-warning",
  completed: "status-success",
  paid: "status-success",
  cancelled: "status-danger",
  no_show: "status-danger",
  void: "status-danger",
};

export function statusPillClass(status: string): string {
  return STATUS_PILL_CLASSES[status] ?? "";
}

export function isToday(iso: string): boolean {
  const date = new Date(iso);
  const now = new Date();
  return (
    date.getFullYear() === now.getFullYear() &&
    date.getMonth() === now.getMonth() &&
    date.getDate() === now.getDate()
  );
}
