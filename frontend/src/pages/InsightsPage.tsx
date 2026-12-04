import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useToken } from "../auth/AuthContext";
import { getInsights, type DurationSummary, type Insights } from "../api/insights";
import { formatMoney } from "../lib/format";

function dateString(date: Date): string {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
}

function daysAgo(n: number): string {
  const d = new Date();
  d.setDate(d.getDate() - n);
  return dateString(d);
}

const BAR = "var(--accent, #3b6fd4)";

/** Horizontal bars for a single measure; the value is printed on every row so nothing depends on colour or hover. */
function BarList({ rows, format }: { rows: { label: string; value: number; note?: string }[]; format: (n: number) => string }) {
  const max = Math.max(...rows.map((r) => r.value), 1);
  if (rows.length === 0) return <p className="muted">Nothing in this range.</p>;
  return (
    <div>
      {rows.map((row) => (
        <div key={row.label} style={{ display: "grid", gridTemplateColumns: "minmax(90px, 30%) 1fr auto", gap: 8, alignItems: "center", margin: "4px 0" }}>
          <span title={row.label} style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
            {row.label}
          </span>
          <div style={{ background: "var(--surface-2, #eef0f3)", borderRadius: 4, height: 14 }}>
            <div style={{ width: `${(row.value / max) * 100}%`, background: BAR, height: 14, borderRadius: "0 4px 4px 0" }} />
          </div>
          <span>
            {format(row.value)}
            {row.note ? <span className="muted"> {row.note}</span> : null}
          </span>
        </div>
      ))}
    </div>
  );
}

function DailyColumns({ days, currency }: { days: { day: string; cents: number }[]; currency: string }) {
  const max = Math.max(...days.map((d) => d.cents), 1);
  return (
    <div role="img" aria-label="Revenue by day" style={{ display: "flex", alignItems: "flex-end", gap: 2, height: 140 }}>
      {days.map((d) => (
        <div
          key={d.day}
          title={`${d.day}: ${formatMoney(d.cents, currency)}`}
          style={{
            flex: 1,
            minWidth: 2,
            height: `${Math.max((d.cents / max) * 100, d.cents > 0 ? 2 : 0)}%`,
            background: BAR,
            borderRadius: "3px 3px 0 0",
          }}
        />
      ))}
    </div>
  );
}

function minutes(value: number | null): string {
  return value === null ? "—" : `${value} min`;
}

function Timing({ title, summary }: { title: string; summary: DurationSummary }) {
  return (
    <div className="card" style={{ flex: 1, minWidth: 220 }}>
      <h4 style={{ margin: 0 }}>{title}</h4>
      {summary.samples === 0 ? (
        <p className="muted">No visits with start and finish times in this range yet.</p>
      ) : (
        <>
          <p style={{ fontSize: 28, margin: "8px 0" }}>{minutes(summary.average)}</p>
          <p className="muted" style={{ margin: 0 }}>
            average - median {minutes(summary.median)}, slowest 1 in 10: {minutes(summary.p90)} ({summary.samples} visits)
          </p>
        </>
      )}
    </div>
  );
}

export function InsightsPage() {
  const token = useToken();
  const [start, setStart] = useState(daysAgo(29));
  const [end, setEnd] = useState(dateString(new Date()));
  const [data, setData] = useState<Insights | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!start || !end || end < start) return;
    let cancelled = false;
    getInsights(token, start, end)
      .then((result) => {
        if (!cancelled) {
          setData(result);
          setError(null);
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(err instanceof Error ? err.message : "Failed to load insights");
      });
    return () => {
      cancelled = true;
    };
  }, [token, start, end]);

  function preset(days: number) {
    setStart(daysAgo(days - 1));
    setEnd(dateString(new Date()));
  }

  const money = (cents: number) => formatMoney(cents, data?.currency);

  return (
    <section>
      <h2>Insights</h2>
      <div className="actions" style={{ marginBottom: 16 }}>
        <button type="button" className="secondary" onClick={() => preset(7)}>
          7 days
        </button>
        <button type="button" className="secondary" onClick={() => preset(30)}>
          30 days
        </button>
        <button type="button" className="secondary" onClick={() => preset(90)}>
          90 days
        </button>
        <input type="date" aria-label="From" value={start} max={end} onChange={(e) => setStart(e.target.value)} style={{ maxWidth: 170 }} />
        <span className="muted">to</span>
        <input type="date" aria-label="To" value={end} min={start} onChange={(e) => setEnd(e.target.value)} style={{ maxWidth: 170 }} />
      </div>
      {error && <p className="error-text">{error}</p>}
      {!data && !error && <p>Loading...</p>}

      {data && (
        <>
          <div style={{ display: "flex", gap: 16, flexWrap: "wrap" }}>
            <div className="card" style={{ flex: 1, minWidth: 220 }}>
              <h4 style={{ margin: 0 }}>Collected revenue</h4>
              <p style={{ fontSize: 28, margin: "8px 0" }}>{money(data.revenue.total_cents)}</p>
              <p className="muted" style={{ margin: 0 }}>
                {data.revenue.invoice_count} paid invoices, by the day they were paid
              </p>
            </div>
            <div className="card" style={{ flex: 1, minWidth: 220 }}>
              <h4 style={{ margin: 0 }}>No-show rate</h4>
              <p style={{ fontSize: 28, margin: "8px 0" }}>
                {data.appointments.no_show_rate === null ? "—" : `${(data.appointments.no_show_rate * 100).toFixed(1)}%`}
              </p>
              <p className="muted" style={{ margin: 0 }}>
                {data.appointments.no_show} no-shows, {data.appointments.completed} completed
                {data.appointments.unresolved > 0 ? `, ${data.appointments.unresolved} still unresolved (not counted)` : ""}. Walk-ins and
                cancellations are left out.
              </p>
            </div>
            <div className="card" style={{ flex: 1, minWidth: 220 }}>
              <h4 style={{ margin: 0 }}>Unpaid invoices</h4>
              <p style={{ fontSize: 28, margin: "8px 0" }}>{money(data.unpaid.total_cents)}</p>
              <p className="muted" style={{ margin: 0 }}>
                {data.unpaid.count} issued, as of today
              </p>
            </div>
          </div>

          <div className="card" style={{ marginTop: 16 }}>
            <h3>Revenue by day</h3>
            <DailyColumns days={data.revenue.by_day} currency={data.currency} />
            <div className="muted" style={{ display: "flex", justifyContent: "space-between" }}>
              <span>{data.revenue.by_day[0]?.day}</span>
              <span>{data.revenue.by_day[data.revenue.by_day.length - 1]?.day}</span>
            </div>
          </div>

          <div style={{ display: "flex", gap: 16, flexWrap: "wrap", marginTop: 16 }}>
            <div className="card" style={{ flex: 1, minWidth: 300 }}>
              <h3>By vet</h3>
              <BarList
                rows={data.revenue.by_vet.map((v) => ({ label: v.name, value: v.cents, note: `(${v.invoices})` }))}
                format={money}
              />
              <p className="muted">Follows the vet on the invoice's appointment; the rest is "Unassigned".</p>
            </div>
            <div className="card" style={{ flex: 1, minWidth: 300 }}>
              <h3>By service</h3>
              <BarList
                rows={data.revenue.by_service.map((s) => ({ label: s.name, value: s.cents, note: `x${s.quantity}` }))}
                format={money}
              />
              <p className="muted">Line amounts before discount and tax, so these won't add up to the total.</p>
            </div>
          </div>

          <h3 style={{ marginTop: 24 }}>Wait and consult times</h3>
          <div style={{ display: "flex", gap: 16, flexWrap: "wrap" }}>
            <Timing title="Wait (check-in to start)" summary={data.timings.wait_minutes} />
            <Timing title="Consult (start to finish)" summary={data.timings.consult_minutes} />
          </div>
          <p className="muted">Only visits where "Start visit" and "Completed" were pressed are counted.</p>

          <div className="card" style={{ marginTop: 16 }}>
            <h3>Unpaid invoice aging</h3>
            <BarList
              rows={data.unpaid.buckets.map((b) => ({ label: b.label, value: b.cents, note: `(${b.count})` }))}
              format={money}
            />
            {data.unpaid.oldest.length > 0 && (
              <table style={{ marginTop: 12 }}>
                <thead>
                  <tr>
                    <th>Owner</th>
                    <th>Amount</th>
                    <th>Due</th>
                    <th>Days overdue</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {data.unpaid.oldest.map((row) => (
                    <tr key={row.invoice_id}>
                      <td>{row.owner_name}</td>
                      <td>{money(row.cents)}</td>
                      <td>{row.due_date}</td>
                      <td>{row.days_overdue > 0 ? row.days_overdue : "not yet due"}</td>
                      <td>
                        <Link to={`/invoices/${row.invoice_id}`}>Open</Link>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </>
      )}
    </section>
  );
}
