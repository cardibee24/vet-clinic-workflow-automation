import { useEffect, useState, type FormEvent } from "react";
import { lookupOwnersByPhone, type PublicOwnerLookupResult } from "../api/owners";
import { APPOINTMENT_REASON_LABELS, type AppointmentReason } from "../api/appointments";
import {
  bookOnline,
  getBookingConfig,
  getBookingDay,
  type BookingConfig,
  type BookingConfirmation,
  type BookingDay,
} from "../api/booking";

function dateString(date: Date): string {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
}

/** Public booking page: find your pet (phone + last name), pick a visit type, a day and a free time. */
export function BookPage() {
  const [config, setConfig] = useState<BookingConfig | null>(null);
  const [configError, setConfigError] = useState<string | null>(null);

  const [phone, setPhone] = useState("");
  const [lastName, setLastName] = useState("");
  const [matches, setMatches] = useState<PublicOwnerLookupResult[] | null>(null);
  const [petId, setPetId] = useState("");

  const [reason, setReason] = useState<AppointmentReason | "">("");
  const [vetId, setVetId] = useState("");
  const [day, setDay] = useState("");
  const [slots, setSlots] = useState<BookingDay | null>(null);
  const [time, setTime] = useState("");

  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<BookingConfirmation | null>(null);

  useEffect(() => {
    getBookingConfig()
      .then(setConfig)
      .catch((err: unknown) => setConfigError(err instanceof Error ? err.message : "Could not load the booking page"));
  }, []);

  useEffect(() => {
    if (!day || !reason) return;
    let cancelled = false;
    getBookingDay(day, reason, vetId || undefined)
      .then((result) => {
        if (!cancelled) {
          setSlots(result);
          setTime("");
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setSlots(null);
          setError(err instanceof Error ? err.message : "Could not load times");
        }
      });
    return () => {
      cancelled = true;
    };
  }, [day, reason, vetId]);

  async function handleFind(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const results = await lookupOwnersByPhone(phone, lastName);
      setMatches(results);
      const pets = results.flatMap((o) => o.pets);
      setPetId(pets.length === 1 ? pets[0].id : "");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong, please try again");
    } finally {
      setBusy(false);
    }
  }

  async function handleBook(event: FormEvent) {
    event.preventDefault();
    if (!reason || !time) return;
    setBusy(true);
    setError(null);
    try {
      setDone(
        await bookOnline({
          pet_id: petId,
          last_name: lastName,
          reason,
          scheduled_at: `${day}T${time}`,
          staff_id: vetId || undefined,
        }),
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not book that time");
      // The time may have just been taken: refresh the list.
      if (day && reason) getBookingDay(day, reason, vetId || undefined).then(setSlots).catch(() => undefined);
    } finally {
      setBusy(false);
    }
  }

  const header = (
    <>
      <div className="brand" style={{ justifyContent: "center", marginBottom: 8 }}>
        {config?.clinic_name ?? "VetFlow"}
      </div>
      <h2 style={{ textAlign: "center" }}>Book a visit</h2>
    </>
  );

  if (configError) {
    return (
      <main className="page" style={{ maxWidth: 480, margin: "0 auto" }}>
        {header}
        <p className="error-text">{configError}</p>
      </main>
    );
  }
  if (!config) {
    return (
      <main className="page" style={{ maxWidth: 480, margin: "0 auto" }}>
        {header}
        <p>Loading...</p>
      </main>
    );
  }
  if (!config.enabled) {
    return (
      <main className="page" style={{ maxWidth: 480, margin: "0 auto" }}>
        {header}
        <div className="card">
          <p>Online booking isn't available right now.</p>
          {config.clinic_phone && <p>Please call us on {config.clinic_phone}.</p>}
        </div>
      </main>
    );
  }
  if (done) {
    return (
      <main className="page" style={{ maxWidth: 480, margin: "0 auto" }}>
        {header}
        <div className="card">
          <h3>You're booked</h3>
          <p>
            <strong>{done.pet_name}</strong> - {APPOINTMENT_REASON_LABELS[done.reason]}
          </p>
          <p>
            {new Date(done.scheduled_at).toLocaleString([], { weekday: "long", day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" })}{" "}
            ({done.duration_minutes} min){done.vet_name ? ` with ${done.vet_name}` : ""}
          </p>
          <p className="muted">
            Need to change or cancel? Please contact {done.clinic_name}
            {done.clinic_phone ? ` on ${done.clinic_phone}` : ""}.
          </p>
        </div>
      </main>
    );
  }

  const pets = (matches ?? []).flatMap((o) => o.pets.map((p) => ({ ...p, owner: `${o.first_name} ${o.last_name}` })));
  const today = new Date();
  const lastDay = new Date(today.getTime() + config.horizon_days * 86400000);

  return (
    <main className="page" style={{ maxWidth: 480, margin: "0 auto" }}>
      {header}

      {matches === null && (
        <form onSubmit={(e) => void handleFind(e)}>
          <div className="field">
            <label htmlFor="phone">Phone number on file</label>
            <input id="phone" value={phone} onChange={(e) => setPhone(e.target.value)} required />
          </div>
          <div className="field">
            <label htmlFor="last-name">Last name on file</label>
            <input id="last-name" value={lastName} onChange={(e) => setLastName(e.target.value)} required />
          </div>
          <button type="submit" disabled={busy} style={{ marginTop: 12 }}>
            {busy ? "Looking..." : "Find my pet"}
          </button>
        </form>
      )}

      {matches !== null && pets.length === 0 && (
        <div className="card">
          <p>We couldn't find you with that phone number and last name.</p>
          {config.clinic_phone && <p className="muted">Please call us on {config.clinic_phone} to book.</p>}
          <button type="button" className="secondary" onClick={() => setMatches(null)}>
            Try again
          </button>
        </div>
      )}

      {matches !== null && pets.length > 0 && (
        <form onSubmit={(e) => void handleBook(e)}>
          <div className="field">
            <label htmlFor="pet">Which pet?</label>
            <select id="pet" value={petId} onChange={(e) => setPetId(e.target.value)} required>
              <option value="">Choose...</option>
              {pets.map((pet) => (
                <option key={pet.id} value={pet.id}>
                  {pet.name} ({pet.species})
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="reason">What is the visit for?</label>
            <select id="reason" value={reason} onChange={(e) => setReason(e.target.value as AppointmentReason)} required>
              <option value="">Choose...</option>
              {config.reasons.map((r) => (
                <option key={r.reason} value={r.reason}>
                  {APPOINTMENT_REASON_LABELS[r.reason]} ({r.minutes} min)
                </option>
              ))}
            </select>
            <span className="muted">Is it an emergency? Please call us or come straight in - don't book online.</span>
          </div>
          {config.vets.length > 1 && (
            <div className="field">
              <label htmlFor="vet">Vet</label>
              <select id="vet" value={vetId} onChange={(e) => setVetId(e.target.value)}>
                <option value="">Any vet</option>
                {config.vets.map((v) => (
                  <option key={v.id} value={v.id}>
                    {v.name}
                  </option>
                ))}
              </select>
            </div>
          )}
          <div className="field">
            <label htmlFor="day">Day</label>
            <input id="day" type="date" min={dateString(today)} max={dateString(lastDay)} value={day} onChange={(e) => setDay(e.target.value)} required />
          </div>

          {slots && reason && day && (
            slots.closed_reason ? (
              <p className="warning-text">{slots.closed_reason}.</p>
            ) : slots.times.length === 0 ? (
              <p className="warning-text">No free times that day - please try another day.</p>
            ) : (
              <div className="slot-grid" aria-label="Free times">
                {slots.times.map((t) => (
                  <button key={t} type="button" className={t === time ? "chip slot-selected" : "chip"} onClick={() => setTime(t)}>
                    {t}
                  </button>
                ))}
              </div>
            )
          )}

          <button type="submit" disabled={busy || !petId || !time} style={{ marginTop: 16 }}>
            {busy ? "Booking..." : time ? `Book ${time}` : "Pick a time"}
          </button>
          {error && <p className="error-text">{error}</p>}
        </form>
      )}
      {matches === null && error && <p className="error-text">{error}</p>}
    </main>
  );
}
