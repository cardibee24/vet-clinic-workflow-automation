import { useToken } from "../auth/AuthContext";
import { importClientsPets, importHistory } from "../api/catalog";
import { CsvImport } from "../components/CsvImport";

const CLIENTS_SAMPLE =
  "owner_first_name,owner_last_name,email,phone,pet_name,species,breed,date_of_birth,allergies\n" +
  "Ann,Lee,ann@example.com,012-111 2222,Milo,cat,Siamese,2019-05-01,Fish\n" +
  "Ann,Lee,ann@example.com,012-111 2222,Bella,dog,Poodle,2018-04-03,\n";

const HISTORY_SAMPLE =
  "pet_name,owner_email,date,record_type,reason,notes,weight_kg,vaccine,next_due_date,batch_number\n" +
  "Milo,ann@example.com,2024-01-10,visit,checkup,Healthy,4.2,,,\n" +
  "Milo,ann@example.com,2024-02-01,vaccination,,,,Rabies,2025-02-01,B12\n" +
  "Milo,ann@example.com,2024-02-02,weight,,,4.4,,,\n";

export function ImportPage() {
  const token = useToken();
  return (
    <>
      <h2>Import from your old system</h2>
      <p className="muted">
        Export clients, pets and history from your previous software as CSV (Excel can save as CSV), then import them here
        in two steps. Every file is checked first and nothing is saved until you confirm. It is safe to re-run: records
        that already exist are skipped, not duplicated.
      </p>

      <h3>Step 1 &middot; Clients and pets</h3>
      <CsvImport
        title="Clients and pets"
        help={
          "One row per pet (an owner with several pets repeats on each row). Required: owner_first_name, owner_last_name. " +
          "Optional: email, phone, pet_name, species (required when a pet is given), breed, date_of_birth, allergies. " +
          "Owners are matched by email, then phone number, then name, so repeated rows merge into one owner. " +
          "Common header spellings such as First Name / Surname / Mobile / Patient are recognised."
        }
        sampleFilename="clients-and-pets-example.csv"
        sampleCsv={CLIENTS_SAMPLE}
        run={(csv, dryRun) => importClientsPets(token, csv, dryRun)}
      />

      <h3>Step 2 &middot; Medical history</h3>
      <CsvImport
        title="Visits, vaccinations and weights"
        help={
          "Import step 1 first. Required: pet_name, date. record_type is visit (default), vaccination or weight. " +
          "Visits take reason (checkup, vaccination, surgery, dental, follow_up, emergency, diagnostic), notes and weight_kg; " +
          "vaccinations take vaccine, next_due_date and batch_number; weights take weight_kg. " +
          "If two pets share a name, add owner_email or owner_phone. Dates: 2024-01-31 or day/month/year."
        }
        sampleFilename="history-example.csv"
        sampleCsv={HISTORY_SAMPLE}
        run={(csv, dryRun) => importHistory(token, csv, dryRun)}
      />
    </>
  );
}
