import { useEffect, useState } from "react";
import { getAvailability, type Availability } from "../api/clinic";

interface Props {
  token: string;
  /** Current value of the datetime-local input ("YYYY-MM-DDTHH:mm"), if any. */
  value: string;
  onPick: (datetimeLocal: string) => void;
  /** Narrow the check to this visit type's length, vet and room. */
  reason?: string;
  staffId?: string;
  roomId?: string;
}

/**
 * Open slots for the chosen day, from the clinic's saved hours, slot length and holidays.
 * Advisory only: the date-time input stays editable, so walk-ins and emergencies outside
 * the usual hours can still be booked by typing a time.
 */
export function SlotPicker({ token, value, onPick, reason, staffId, roomId }: Props) {
  const day = value.slice(0, 10);
  const [loaded, setLoaded] = useState<{ day: string; availability: Availability } | null>(null);

  useEffect(() => {
    if (day.length !== 10) return;
    let cancelled = false;
    getAvailability(token, day, { reason, staffId, roomId })
      .then((availability) => {
        if (!cancelled) setLoaded({ day, availability });
      })
      .catch(() => {
        if (!cancelled) setLoaded(null);
      });
    return () => {
      cancelled = true;
    };
  }, [token, day, reason, staffId, roomId]);

  if (day.length !== 10 || loaded?.day !== day) return null;
  const { availability } = loaded;

  if (availability.closed_reason) {
    return <p className="warning-text">{availability.closed_reason}. You can still book a time above if needed.</p>;
  }
  return (
    <>
    <p className="muted">Showing times that fit a {availability.duration_minutes}-minute visit.</p>
    <div className="slot-grid" aria-label="Open time slots">
      {availability.slots.map((slot) => {
        const time = slot.start.slice(11, 16);
        const selected = value.slice(11, 16) === time;
        return (
          <button
            key={slot.start}
            type="button"
            className={selected ? "chip slot-selected" : "chip"}
            disabled={slot.taken && !selected}
            title={slot.taken ? "Already booked" : undefined}
            onClick={() => onPick(`${day}T${time}`)}
          >
            {time}
          </button>
        );
      })}
    </div>
    </>
  );
}
