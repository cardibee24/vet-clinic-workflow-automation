import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useAuth, useToken } from "../auth/AuthContext";
import { listPrescriptionItems, type PrescriptionItem } from "../api/catalog";
import { getPet } from "../api/records";
import type { Pet } from "../api/owners";
import { ClinicHeader } from "../components/ClinicHeader";
import { useAppointmentDirectory } from "../hooks/useAppointmentDirectory";
import { formatDateTime } from "../lib/format";

export function PrescriptionPrintPage() {
  const token = useToken();
  const { workingAs } = useAuth();
  const { appointmentId } = useParams<{ appointmentId: string }>();
  const { appointments, loading, error } = useAppointmentDirectory(token);
  const appointment = appointments.find((a) => a.id === appointmentId) ?? null;

  const [items, setItems] = useState<PrescriptionItem[]>([]);
  const [pet, setPet] = useState<Pet | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);

  const petId = appointment?.pet_id;
  useEffect(() => {
    if (!appointmentId || !petId) return;
    Promise.all([listPrescriptionItems(token, appointmentId), getPet(token, petId)])
      .then(([rx, loadedPet]) => {
        setItems(rx);
        setPet(loadedPet);
      })
      .catch((err: unknown) => setLoadError(err instanceof Error ? err.message : "Failed to load the prescription"));
  }, [token, appointmentId, petId]);

  if (loading) return <p style={{ padding: 24 }}>Loading...</p>;
  if (error || loadError) return <p className="error-text" style={{ padding: 24 }}>{error ?? loadError}</p>;
  if (!appointment) return <p className="error-text" style={{ padding: 24 }}>Appointment not found.</p>;

  return (
    <div className="print-page">
      <div className="actions no-print" style={{ padding: 24, paddingBottom: 0 }}>
        <Link to={`/appointments/${appointment.id}`} className="back-link" style={{ marginBottom: 0 }}>
          &larr; Back to appointment
        </Link>
        <button type="button" onClick={() => window.print()}>
          Print / Save as PDF
        </button>
      </div>

      <div className="print-sheet">
        <ClinicHeader>
          <div>
            <strong>Prescription</strong>
          </div>
          <div className="muted">{formatDateTime(appointment.scheduled_at)}</div>
        </ClinicHeader>

        <div className="print-grid">
          <div>
            <div className="print-label">Patient</div>
            <div>
              {appointment.petName} <span className="muted">({pet?.species ?? ""})</span>
            </div>
            {pet?.breed && <div className="muted">{pet.breed}</div>}
            {appointment.weight_kg !== null && <div className="muted">Weight {appointment.weight_kg} kg</div>}
          </div>
          <div>
            <div className="print-label">Owner</div>
            <div>{appointment.ownerName}</div>
          </div>
        </div>
        {pet?.allergies && (
          <p style={{ marginTop: 12 }}>
            <strong>Known allergies:</strong> {pet.allergies}
          </p>
        )}

        <table style={{ marginTop: 24 }}>
          <thead>
            <tr>
              <th>Medication</th>
              <th>Dose</th>
              <th>How often</th>
              <th>For</th>
              <th>Qty</th>
            </tr>
          </thead>
          <tbody>
            {items.map((item) => (
              <tr key={item.id}>
                <td>{item.name}</td>
                <td>{item.dose ?? ""}</td>
                <td>{item.frequency ?? ""}</td>
                <td>{item.duration ?? ""}</td>
                <td>{item.quantity}</td>
              </tr>
            ))}
            {items.length === 0 && (
              <tr>
                <td colSpan={5} className="muted">
                  Nothing prescribed.
                </td>
              </tr>
            )}
          </tbody>
        </table>

        {items.some((item) => item.instructions) && (
          <ul style={{ marginTop: 16 }}>
            {items
              .filter((item) => item.instructions)
              .map((item) => (
                <li key={item.id}>
                  <strong>{item.name}:</strong> {item.instructions}
                </li>
              ))}
          </ul>
        )}

        <div className="signature-block">
          <div className="signature-line" />
          <div className="muted">Veterinarian{workingAs ? ` · ${workingAs.name}` : ""}</div>
        </div>
      </div>
    </div>
  );
}
