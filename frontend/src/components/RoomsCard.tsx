import { useCallback, useEffect, useState } from "react";
import { createRoom, listRooms, updateRoom, type Room } from "../api/clinic";

/** Manage exam/surgery rooms. Not a <form>: it sits inside the settings form. */
export function RoomsCard({ token }: { token: string }) {
  const [rooms, setRooms] = useState<Room[]>([]);
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(() => {
    listRooms(token)
      .then(setRooms)
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load rooms"));
  }, [token]);

  useEffect(refresh, [refresh]);

  async function run(action: () => Promise<unknown>) {
    setError(null);
    try {
      await action();
      refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed");
    }
  }

  return (
    <div>
      <h4>Rooms</h4>
      <p className="muted">Each room gets its own calendar column, and a visit can't be double-booked into the same room.</p>
      <ul>
        {rooms.map((room) => (
          <li key={room.id} style={room.active ? undefined : { opacity: 0.55 }}>
            {room.name}{" "}
            <button type="button" className="secondary" onClick={() => void run(() => updateRoom(token, room.id, { active: !room.active }))}>
              {room.active ? "Retire" : "Restore"}
            </button>
          </li>
        ))}
        {rooms.length === 0 && <li className="muted">No rooms yet - bookings then have no room constraint.</li>}
      </ul>
      <div className="actions">
        <input aria-label="New room name" value={name} onChange={(e) => setName(e.target.value)} placeholder="Exam room 1" style={{ maxWidth: 220 }} />
        <button
          type="button"
          disabled={!name.trim()}
          onClick={() => {
            void run(() => createRoom(token, name.trim()));
            setName("");
          }}
        >
          Add room
        </button>
      </div>
      {error && <p className="error-text">{error}</p>}
    </div>
  );
}
