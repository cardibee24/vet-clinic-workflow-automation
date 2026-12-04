import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useToken } from "../auth/AuthContext";
import { acknowledgeTriageAlert, formatTicketNumber, listTriageAlerts, type TriageAlert } from "../api/appointments";

const POLL_MS = 5000;

/** Short repeating beep while an alert is open (Web Audio; silently skipped if the browser blocks it). */
function useAlarm(active: boolean) {
  const ctxRef = useRef<AudioContext | null>(null);
  useEffect(() => {
    if (!active) return;
    const beep = () => {
      try {
        ctxRef.current ??= new AudioContext();
        const ctx = ctxRef.current;
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.frequency.value = 880;
        gain.gain.value = 0.15;
        osc.connect(gain).connect(ctx.destination);
        osc.start();
        osc.stop(ctx.currentTime + 0.25);
      } catch {
        // autoplay blocked or no audio device: the visual alert still shows
      }
    };
    beep();
    const timer = window.setInterval(beep, 4000);
    return () => window.clearInterval(timer);
  }, [active]);
}

/** Sticky banner on every staff screen: a kiosk check-in triaged as Tier 1 stays here until someone acknowledges it. */
export function TriageAlertBanner() {
  const token = useToken();
  const [alerts, setAlerts] = useState<TriageAlert[]>([]);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const poll = useCallback(() => {
    listTriageAlerts(token)
      .then((data) => {
        setAlerts(data);
        setError(null);
      })
      .catch(() => setError("Can't reach the server - Tier 1 alerts may be missed."));
  }, [token]);

  useEffect(() => {
    poll();
    const timer = window.setInterval(poll, POLL_MS);
    return () => window.clearInterval(timer);
  }, [poll]);

  useAlarm(alerts.length > 0);

  async function acknowledge(alert: TriageAlert, tier?: number) {
    setBusyId(alert.appointment_id);
    try {
      await acknowledgeTriageAlert(token, alert.appointment_id, tier);
      poll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to acknowledge");
    } finally {
      setBusyId(null);
    }
  }

  if (alerts.length === 0 && !error) return null;

  return (
    <div role="alert" aria-live="assertive" style={{ background: "#b3261e", color: "#fff", padding: "10px 16px" }}>
      {alerts.map((alert) => (
        <div key={alert.appointment_id} style={{ display: "flex", flexWrap: "wrap", gap: 12, alignItems: "center", padding: "4px 0" }}>
          <strong>TIER 1</strong>
          <span>
            {alert.pet_name} ({alert.species}) - {alert.owner_name}
            {alert.owner_phone ? ` ${alert.owner_phone}` : ""}
            {alert.ticket_number !== null ? ` - ${formatTicketNumber(alert.ticket_number)}` : ""}
          </span>
          <span>
            {alert.red_flags.length > 0 ? alert.red_flags.join(", ") : alert.reasoning}
            {alert.symptoms ? ` - "${alert.symptoms}"` : ""}
          </span>
          <span style={{ marginLeft: "auto", display: "flex", gap: 8 }}>
            <Link to={`/appointments/${alert.appointment_id}`} style={{ color: "#fff" }}>
              Open
            </Link>
            <button type="button" disabled={busyId === alert.appointment_id} onClick={() => void acknowledge(alert)}>
              Seen - on it
            </button>
            <button type="button" className="secondary" disabled={busyId === alert.appointment_id} onClick={() => void acknowledge(alert, 2)}>
              Not urgent (Tier 2)
            </button>
          </span>
        </div>
      ))}
      {error && <div>{error}</div>}
    </div>
  );
}
