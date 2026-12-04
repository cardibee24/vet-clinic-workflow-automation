import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useToken } from "../auth/AuthContext";
import { APPOINTMENT_REASON_LABELS, type AppointmentReason } from "../api/appointments";
import { getCalendar, type CalendarData, type CalendarEntry } from "../api/clinic";

const PX_PER_MINUTE = 1.3;

function dateString(date: Date): string {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
}

function shift(day: string, delta: number): string {
  const date = new Date(`${day}T12:00:00`);
  date.setDate(date.getDate() + delta);
  return dateString(date);
}

function minutesOf(time: string): number {
  return Number(time.slice(0, 2)) * 60 + Number(time.slice(3, 5));
}

const STATUS_COLOURS: Record<string, string> = {
  scheduled: "#d6e4ff",
  checked_in: "#fff0c2",
  in_progress: "#ffd9b3",
  completed: "#d4edda",
};

type Grouping = "vet" | "room";

export function CalendarPage() {
  const token = useToken();
  const [day, setDay] = useState(dateString(new Date()));
  const [grouping, setGrouping] = useState<Grouping>("vet");
  const [data, setData] = useState<CalendarData | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    getCalendar(token, day, 1)
      .then((result) => {
        if (!cancelled) {
          setData(result);
          setError(null);
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(err instanceof Error ? err.message : "Failed to load the calendar");
      });
    return () => {
      cancelled = true;
    };
  }, [token, day]);

  const columns = useMemo(() => {
    if (!data) return [];
    const base = (grouping === "vet" ? data.vets : data.rooms).map((c) => ({ id: c.id as string | null, name: c.name }));
    const key = (e: CalendarEntry) => (grouping === "vet" ? e.staff_id : e.room_id);
    // Visits with no vet / room (walk-ins, older bookings) still need somewhere to show.
    if (data.entries.some((e) => key(e) === null) || base.length === 0) {
      base.push({ id: null, name: grouping === "vet" ? "No vet assigned" : "No room" });
    }
    return base;
  }, [data, grouping]);

  if (error) return <p className="error-text">{error}</p>;
  if (!data) return <p>Loading calendar...</p>;

  const openMin = minutesOf(data.open_time);
  const closeMin = minutesOf(data.close_time);
  const height = (closeMin - openMin) * PX_PER_MINUTE;
  const hours: number[] = [];
  for (let m = Math.ceil(openMin / 60) * 60; m < closeMin; m += 60) hours.push(m);
  const closed = data.days[0]?.closed_reason;
  const entryKey = (e: CalendarEntry) => (grouping === "vet" ? e.staff_id : e.room_id);

  return (
    <section>
      <h2>Calendar</h2>
      <div className="actions" style={{ marginBottom: 12 }}>
        <button type="button" className="secondary" onClick={() => setDay(shift(day, -1))}>
          &larr; Previous
        </button>
        <input type="date" aria-label="Day" value={day} onChange={(e) => e.target.value && setDay(e.target.value)} style={{ maxWidth: 180 }} />
        <button type="button" className="secondary" onClick={() => setDay(shift(day, 1))}>
          Next &rarr;
        </button>
        <button type="button" className="secondary" onClick={() => setDay(dateString(new Date()))}>
          Today
        </button>
        <select aria-label="Group by" value={grouping} onChange={(e) => setGrouping(e.target.value as Grouping)} style={{ maxWidth: 160 }}>
          <option value="vet">Columns: vets</option>
          <option value="room">Columns: rooms</option>
        </select>
        <Link to="/appointments" className="secondary">
          New appointment
        </Link>
      </div>
      {closed && <p className="warning-text">{closed}.</p>}
      {data.vets.length === 0 && (
        <p className="muted">
          No vets take appointments yet. Turn on "Takes appointments" for the vet on the Staff page to give them a column.
        </p>
      )}

      <div className="card" style={{ overflowX: "auto" }}>
        <div style={{ display: "flex", minWidth: 120 + columns.length * 170 }}>
          <div style={{ width: 52, position: "relative", marginTop: 28, height, flex: "none" }}>
            {hours.map((m) => (
              <div key={m} className="muted" style={{ position: "absolute", top: (m - openMin) * PX_PER_MINUTE - 8, fontSize: 12 }}>
                {String(m / 60).padStart(2, "0")}:00
              </div>
            ))}
          </div>
          {columns.map((column) => (
            <div key={column.id ?? "none"} style={{ flex: 1, minWidth: 160, borderLeft: "1px solid var(--border, #ddd)" }}>
              <div style={{ height: 28, fontWeight: 600, textAlign: "center" }}>{column.name}</div>
              <div style={{ position: "relative", height }}>
                {hours.map((m) => (
                  <div
                    key={m}
                    style={{ position: "absolute", left: 0, right: 0, top: (m - openMin) * PX_PER_MINUTE, borderTop: "1px solid var(--border, #eee)" }}
                  />
                ))}
                {data.entries
                  .filter((e) => entryKey(e) === column.id)
                  .map((e) => {
                    const start = minutesOf(e.start.slice(11, 16));
                    const minutes = (new Date(e.end).getTime() - new Date(e.start).getTime()) / 60000;
                    return (
                      <Link
                        key={e.id}
                        to={`/appointments/${e.id}`}
                        title={`${e.pet_name} (${e.owner_name}) ${e.start.slice(11, 16)}-${e.end.slice(11, 16)}`}
                        style={{
                          position: "absolute",
                          left: 4,
                          right: 4,
                          top: Math.max(0, (start - openMin) * PX_PER_MINUTE),
                          height: Math.max(minutes * PX_PER_MINUTE - 2, 18),
                          overflow: "hidden",
                          background: STATUS_COLOURS[e.status] ?? "#eee",
                          borderLeft: e.triage_tier === 1 ? "4px solid #b3261e" : "4px solid #5b7bd5",
                          borderRadius: 4,
                          padding: "2px 6px",
                          fontSize: 12,
                          color: "#222",
                          textDecoration: "none",
                        }}
                      >
                        <strong>{e.start.slice(11, 16)}</strong> {e.pet_name}
                        <div>
                          {e.reason ? APPOINTMENT_REASON_LABELS[e.reason as AppointmentReason] : "Visit"}
                          {e.source === "online" ? " - online" : ""}
                        </div>
                      </Link>
                    );
                  })}
              </div>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
