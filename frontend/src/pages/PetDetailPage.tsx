import { useCallback, useEffect, useState, type ChangeEvent, type FormEvent } from "react";
import { Link, useParams } from "react-router-dom";
import { useToken } from "../auth/AuthContext";
import { APPOINTMENT_REASON_LABELS, listAppointments, type Appointment } from "../api/appointments";
import { listOwners, type Owner, type Pet } from "../api/owners";
import { AllergyPanel } from "../components/AllergyPanel";
import {
  addVaccination,
  addWeight,
  ATTACHMENT_KIND_LABELS,
  deleteAttachment,
  deleteVaccination,
  deleteWeight,
  getPet,
  getTimeline,
  listAttachments,
  listVaccinations,
  listWeights,
  openAttachment,
  updateMedicalSummary,
  uploadAttachment,
  type Attachment,
  type AttachmentKind,
  type DueStatus,
  type TimelineEvent,
  type Vaccination,
  type WeightRecord,
} from "../api/records";
import { formatDate, formatDateTime, statusPillClass } from "../lib/format";

const STATUS_LABELS: Record<string, string> = {
  scheduled: "Scheduled",
  checked_in: "Checked in",
  in_progress: "In progress",
  completed: "Completed",
  cancelled: "Cancelled",
  no_show: "No show",
};

const DUE_LABELS: Record<DueStatus, string> = { overdue: "Overdue", due_soon: "Due soon", ok: "Up to date", none: "" };
const DUE_PILL: Record<DueStatus, string> = { overdue: "status-danger", due_soon: "status-warning", ok: "status-success", none: "" };
const TIMELINE_ICON: Record<TimelineEvent["type"], string> = { visit: "Visit", vaccination: "Vaccine", weight: "Weight", attachment: "File" };

function errorMessage(err: unknown, fallback: string): string {
  return err instanceof Error ? err.message : fallback;
}

function formatSize(bytes: number): string {
  return bytes >= 1024 * 1024 ? `${(bytes / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

export function PetDetailPage() {
  const token = useToken();
  const { petId } = useParams<{ petId: string }>();

  const [pet, setPet] = useState<Pet | null>(null);
  const [owner, setOwner] = useState<Owner | null>(null);
  const [visits, setVisits] = useState<Appointment[]>([]);
  const [vaccinations, setVaccinations] = useState<Vaccination[]>([]);
  const [weights, setWeights] = useState<WeightRecord[]>([]);
  const [attachments, setAttachments] = useState<Attachment[]>([]);
  const [timeline, setTimeline] = useState<TimelineEvent[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const [allergies, setAllergies] = useState("");
  const [alerts, setAlerts] = useState("");
  const [summarySaved, setSummarySaved] = useState(false);

  const [vaccine, setVaccine] = useState("");
  const [givenOn, setGivenOn] = useState(() => new Date().toISOString().slice(0, 10));
  const [nextDue, setNextDue] = useState("");
  const [batch, setBatch] = useState("");

  const [weightInput, setWeightInput] = useState("");

  const [fileKind, setFileKind] = useState<AttachmentKind>("xray");
  const [fileNotes, setFileNotes] = useState("");
  const [uploading, setUploading] = useState(false);

  const loadRecords = useCallback(() => {
    if (!petId) return;
    Promise.all([
      listVaccinations(token, petId),
      listWeights(token, petId),
      listAttachments(token, petId),
      getTimeline(token, petId),
    ])
      .then(([vacs, wts, files, events]) => {
        setVaccinations(vacs);
        setWeights(wts);
        setAttachments(files);
        setTimeline(events);
      })
      .catch((err) => setActionError(errorMessage(err, "Failed to load records")));
  }, [token, petId]);

  useEffect(() => {
    if (!petId) return;
    setLoading(true);
    Promise.all([getPet(token, petId), listOwners(token), listAppointments(token)])
      .then(([foundPet, owners, appointments]) => {
        setPet(foundPet);
        setAllergies(foundPet.allergies ?? "");
        setAlerts(foundPet.medical_alerts ?? "");
        setOwner(owners.find((o) => o.id === foundPet.owner_id) ?? null);
        setVisits(
          appointments
            .filter((appointment) => appointment.pet_id === petId)
            .sort((a, b) => b.scheduled_at.localeCompare(a.scheduled_at)),
        );
        setLoadError(null);
      })
      .catch((err: unknown) => setLoadError(errorMessage(err, "Failed to load pet")))
      .finally(() => setLoading(false));
    loadRecords();
  }, [token, petId, loadRecords]);

  async function run(action: () => Promise<unknown>, fallback: string) {
    setActionError(null);
    try {
      await action();
      loadRecords();
    } catch (err) {
      setActionError(errorMessage(err, fallback));
    }
  }

  async function saveSummary() {
    if (!petId) return;
    setActionError(null);
    try {
      const updated = await updateMedicalSummary(token, petId, { allergies, medical_alerts: alerts });
      setPet(updated);
      setSummarySaved(true);
    } catch (err) {
      setActionError(errorMessage(err, "Failed to save"));
    }
  }

  async function handleAddVaccination(event: FormEvent) {
    event.preventDefault();
    if (!petId) return;
    await run(
      () =>
        addVaccination(token, petId, {
          vaccine,
          administered_on: givenOn,
          next_due_on: nextDue || null,
          batch_number: batch || undefined,
        }),
      "Failed to add vaccination",
    );
    setVaccine("");
    setNextDue("");
    setBatch("");
  }

  async function handleAddWeight(event: FormEvent) {
    event.preventDefault();
    if (!petId) return;
    const kg = Number.parseFloat(weightInput);
    if (!Number.isFinite(kg) || kg <= 0) {
      setActionError("Enter a weight in kg");
      return;
    }
    await run(() => addWeight(token, petId, kg), "Failed to add weight");
    setWeightInput("");
  }

  async function handleUpload(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file || !petId) return;
    setUploading(true);
    await run(() => uploadAttachment(token, petId, file, fileKind, fileNotes), "Failed to upload file");
    setFileNotes("");
    setUploading(false);
  }

  if (loading) return <p>Loading pet...</p>;
  if (loadError) return <p className="error-text">{loadError}</p>;
  if (!pet || !petId) return <p className="error-text">Pet not found.</p>;

  const hasAlert = Boolean(pet.allergies || pet.medical_alerts);

  return (
    <section>
      {owner && (
        <Link to={`/owners/${owner.id}`} className="back-link">
          &larr; Back to {owner.first_name} {owner.last_name}
        </Link>
      )}
      <h2>{pet.name}</h2>
      <p className="muted">
        {pet.species}
        {pet.breed && ` · ${pet.breed}`}
        {pet.date_of_birth && ` · born ${pet.date_of_birth}`}
        {weights[0] && ` · last weight ${weights[0].weight_kg} kg`}
      </p>
      {hasAlert && (
        <div className="alert-banner" role="alert">
          {pet.allergies && (
            <div>
              <strong>Allergies:</strong> {pet.allergies}
            </div>
          )}
          {pet.medical_alerts && (
            <div>
              <strong>Alert:</strong> {pet.medical_alerts}
            </div>
          )}
        </div>
      )}
      {actionError && <p className="error-text">{actionError}</p>}

      <div className="card">
        <h3>Allergies and alerts</h3>
        <div className="form-grid">
          <div className="field">
            <label htmlFor="allergies">Allergy note (free text, not checked)</label>
            <input id="allergies" value={allergies} onChange={(e) => { setAllergies(e.target.value); setSummarySaved(false); }} placeholder="e.g. Penicillin" />
          </div>
          <div className="field">
            <label htmlFor="alerts">Medical alerts</label>
            <input id="alerts" value={alerts} onChange={(e) => { setAlerts(e.target.value); setSummarySaved(false); }} placeholder="e.g. Heart murmur, bites when scared" />
          </div>
          <button type="button" onClick={() => void saveSummary()}>
            Save
          </button>
        </div>
        {summarySaved && <p className="muted">Saved.</p>}
      </div>

      <AllergyPanel token={token} petId={petId} />

      <h3>Vaccinations</h3>
      <div className="card">
        <table>
          <thead>
            <tr>
              <th>Vaccine</th>
              <th>Given</th>
              <th>Next due</th>
              <th>Batch</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {vaccinations.map((vac) => (
              <tr key={vac.id}>
                <td>{vac.vaccine}</td>
                <td>{formatDate(vac.administered_on)}</td>
                <td>
                  {vac.next_due_on ? formatDate(vac.next_due_on) : "—"}{" "}
                  {vac.due_status !== "none" && <span className={`status-pill ${DUE_PILL[vac.due_status]}`}>{DUE_LABELS[vac.due_status]}</span>}
                </td>
                <td>{vac.batch_number ?? "—"}</td>
                <td>
                  <button
                    type="button"
                    className="secondary"
                    onClick={() => {
                      if (window.confirm(`Delete the ${vac.vaccine} record?`)) void run(() => deleteVaccination(token, petId, vac.id), "Failed to delete");
                    }}
                  >
                    Delete
                  </button>
                </td>
              </tr>
            ))}
            {vaccinations.length === 0 && (
              <tr>
                <td colSpan={5} className="muted">
                  No vaccinations recorded.
                </td>
              </tr>
            )}
          </tbody>
        </table>
        <form onSubmit={(e) => void handleAddVaccination(e)} style={{ marginTop: 16 }}>
          <div className="form-grid">
            <div className="field">
              <label htmlFor="vaccine">Vaccine</label>
              <input id="vaccine" value={vaccine} onChange={(e) => setVaccine(e.target.value)} placeholder="Rabies" required />
            </div>
            <div className="field">
              <label htmlFor="given-on">Given on</label>
              <input id="given-on" type="date" value={givenOn} onChange={(e) => setGivenOn(e.target.value)} required />
            </div>
            <div className="field">
              <label htmlFor="next-due">Next due</label>
              <input id="next-due" type="date" value={nextDue} min={givenOn} onChange={(e) => setNextDue(e.target.value)} />
            </div>
            <div className="field">
              <label htmlFor="batch">Batch no.</label>
              <input id="batch" value={batch} onChange={(e) => setBatch(e.target.value)} />
            </div>
            <button type="submit">Add vaccination</button>
          </div>
        </form>
      </div>

      <h3>Weight</h3>
      <div className="card">
        <p className="muted">Weights taken at pre-check are added here automatically.</p>
        <table>
          <tbody>
            {weights.slice(0, 8).map((w) => (
              <tr key={w.id}>
                <td>{formatDate(w.recorded_at)}</td>
                <td>{w.weight_kg} kg</td>
                <td>
                  <button type="button" className="secondary" onClick={() => void run(() => deleteWeight(token, petId, w.id), "Failed to delete")}>
                    Delete
                  </button>
                </td>
              </tr>
            ))}
            {weights.length === 0 && (
              <tr>
                <td className="muted">No weights recorded.</td>
              </tr>
            )}
          </tbody>
        </table>
        <form className="actions" onSubmit={(e) => void handleAddWeight(e)} style={{ marginTop: 12 }}>
          <input aria-label="Weight in kg" type="number" min={0} step="0.1" value={weightInput} onChange={(e) => setWeightInput(e.target.value)} placeholder="kg" style={{ maxWidth: 120 }} />
          <button type="submit">Add weight</button>
        </form>
      </div>

      <h3>Files and consent forms</h3>
      <div className="card">
        <div className="actions" style={{ marginBottom: 12 }}>
          <select aria-label="File type" value={fileKind} onChange={(e) => setFileKind(e.target.value as AttachmentKind)} style={{ maxWidth: 170 }}>
            {Object.entries(ATTACHMENT_KIND_LABELS).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
          <input aria-label="Note about the file" value={fileNotes} onChange={(e) => setFileNotes(e.target.value)} placeholder="Note (optional)" style={{ maxWidth: 260 }} />
          <label className="file-button">
            {uploading ? "Uploading..." : "Upload file"}
            <input type="file" accept="image/*,application/pdf,.dcm,.txt,.csv,.doc,.docx" onChange={(e) => void handleUpload(e)} hidden disabled={uploading} />
          </label>
          <Link to={`/pets/${petId}/consent/print`} target="_blank" rel="noreferrer" className="secondary">
            Print a consent form
          </Link>
        </div>
        <p className="muted">Images, PDFs, DICOM, text or Word files up to 15 MB. Scan or photograph signed consent forms and upload them as "Consent form".</p>
        <table>
          <tbody>
            {attachments.map((file) => (
              <tr key={file.id}>
                <td>
                  <span className="status-pill">{ATTACHMENT_KIND_LABELS[file.kind]}</span>
                </td>
                <td>
                  <button type="button" className="link-button" onClick={() => void run(() => openAttachment(token, petId, file.id), "Failed to open file")}>
                    {file.filename}
                  </button>
                  {file.notes && <div className="muted">{file.notes}</div>}
                </td>
                <td className="muted">
                  {formatSize(file.size_bytes)} &middot; {formatDate(file.created_at)}
                  {file.uploaded_by && ` · ${file.uploaded_by}`}
                </td>
                <td>
                  <button
                    type="button"
                    className="secondary"
                    onClick={() => {
                      if (window.confirm(`Delete ${file.filename}?`)) void run(() => deleteAttachment(token, petId, file.id), "Failed to delete");
                    }}
                  >
                    Delete
                  </button>
                </td>
              </tr>
            ))}
            {attachments.length === 0 && (
              <tr>
                <td className="muted">No files yet.</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      <h3>Timeline</h3>
      <div className="card">
        <ul className="timeline">
          {timeline.map((event) => (
            <li key={`${event.type}-${event.ref_id}`}>
              <span className="timeline-date">{formatDate(event.at)}</span>
              <span className="status-pill">{TIMELINE_ICON[event.type]}</span>{" "}
              {event.appointment_id && event.type === "visit" ? <Link to={`/appointments/${event.appointment_id}`}>{event.title}</Link> : event.title}
              {event.detail && <div className="muted">{event.detail}</div>}
            </li>
          ))}
          {timeline.length === 0 && <li className="muted">Nothing recorded yet.</li>}
        </ul>
      </div>

      <h3>Visit history</h3>
      <table>
        <thead>
          <tr>
            <th>Date &amp; time</th>
            <th>Status</th>
            <th>Reason</th>
            <th>Description</th>
            <th>Prescription</th>
          </tr>
        </thead>
        <tbody>
          {visits.map((visit) => (
            <tr key={visit.id}>
              <td>
                <Link to={`/appointments/${visit.id}`}>{formatDateTime(visit.scheduled_at)}</Link>
              </td>
              <td>
                <span className={`status-pill ${statusPillClass(visit.status)}`}>{STATUS_LABELS[visit.status]}</span>
              </td>
              <td>{visit.reason ? APPOINTMENT_REASON_LABELS[visit.reason] : "—"}</td>
              <td>{visit.visit_notes ?? "—"}</td>
              <td>{visit.prescription ?? "—"}</td>
            </tr>
          ))}
          {visits.length === 0 && (
            <tr>
              <td colSpan={5} className="muted">
                No visits recorded yet.
              </td>
            </tr>
          )}
        </tbody>
      </table>
    </section>
  );
}
