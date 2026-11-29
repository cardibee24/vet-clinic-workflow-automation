import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useToken } from "../auth/AuthContext";
import { listOwners, type Owner, type Pet } from "../api/owners";
import { getPet } from "../api/records";
import { ClinicHeader } from "../components/ClinicHeader";

const DEFAULT_TEXT =
  "I confirm that I am the owner of, or authorised to act for the owner of, the animal named above. I have discussed the " +
  "procedure, its purpose, the possible risks (including those of anaesthesia where relevant) and the alternatives with " +
  "the veterinarian, and I have had the chance to ask questions. I consent to the procedure and to any additional " +
  "treatment the veterinarian considers urgently necessary to protect the animal's welfare. I understand the estimated " +
  "costs and agree to pay for the treatment provided.";

/** A printable consent form to sign at the desk. Scan or photograph the signed copy and upload it under "Files". */
export function ConsentPrintPage() {
  const token = useToken();
  const { petId } = useParams<{ petId: string }>();
  const [pet, setPet] = useState<Pet | null>(null);
  const [owner, setOwner] = useState<Owner | null>(null);
  const [procedure, setProcedure] = useState("");
  const [text, setText] = useState(DEFAULT_TEXT);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!petId) return;
    Promise.all([getPet(token, petId), listOwners(token)])
      .then(([loaded, owners]) => {
        setPet(loaded);
        setOwner(owners.find((o) => o.id === loaded.owner_id) ?? null);
      })
      .catch((err: unknown) => setError(err instanceof Error ? err.message : "Failed to load"));
  }, [token, petId]);

  if (error) return <p className="error-text" style={{ padding: 24 }}>{error}</p>;
  if (!pet) return <p style={{ padding: 24 }}>Loading...</p>;

  return (
    <div className="print-page">
      <div className="no-print" style={{ padding: 24, paddingBottom: 0 }}>
        <div className="actions">
          <Link to={`/pets/${pet.id}`} className="back-link" style={{ marginBottom: 0 }}>
            &larr; Back to {pet.name}
          </Link>
          <button type="button" onClick={() => window.print()}>
            Print
          </button>
        </div>
        <div className="field" style={{ marginTop: 16 }}>
          <label htmlFor="procedure">Procedure</label>
          <input id="procedure" value={procedure} onChange={(e) => setProcedure(e.target.value)} placeholder="e.g. Dental scale and polish under general anaesthetic" />
        </div>
        <div className="field" style={{ marginTop: 12 }}>
          <label htmlFor="consent-text">Wording (edit for this form only)</label>
          <textarea id="consent-text" rows={5} value={text} onChange={(e) => setText(e.target.value)} />
        </div>
      </div>

      <div className="print-sheet">
        <ClinicHeader>
          <div>
            <strong>Consent form</strong>
          </div>
          <div className="muted">{new Date().toLocaleDateString()}</div>
        </ClinicHeader>

        <div className="print-grid">
          <div>
            <div className="print-label">Patient</div>
            <div>
              {pet.name} <span className="muted">({pet.species}{pet.breed ? `, ${pet.breed}` : ""})</span>
            </div>
            {pet.allergies && <div className="muted">Allergies: {pet.allergies}</div>}
          </div>
          <div>
            <div className="print-label">Owner</div>
            <div>{owner ? `${owner.first_name} ${owner.last_name}` : "—"}</div>
            {owner?.phone && <div className="muted">{owner.phone}</div>}
          </div>
        </div>

        <div style={{ marginTop: 24 }}>
          <div className="print-label">Procedure</div>
          <div>{procedure || "________________________________________________"}</div>
        </div>
        <p style={{ marginTop: 24, whiteSpace: "pre-line" }}>{text}</p>

        <div className="signature-block">
          <div className="signature-line" />
          <div className="muted">Owner signature &middot; date</div>
        </div>
        <div className="signature-block">
          <div className="signature-line" />
          <div className="muted">Veterinarian &middot; date</div>
        </div>
      </div>
    </div>
  );
}
