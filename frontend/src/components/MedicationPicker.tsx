import { useEffect, useRef, useState } from "react";
import { medicationLabel, searchMedications, type Medication } from "../api/catalog";
import { formatMoney } from "../lib/format";

interface Props {
  token: string;
  onPick: (medication: Medication) => void;
  /** Called with whatever was typed when the vet chooses "custom item". */
  onCustom: (name: string) => void;
}

/** Type-ahead over the formulary, with a "custom item" fallback for drugs not in the catalog. */
export function MedicationPicker({ token, onPick, onCustom }: Props) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<Medication[]>([]);
  const [open, setOpen] = useState(false);
  const [searching, setSearching] = useState(false);
  const requestId = useRef(0);

  useEffect(() => {
    if (!open) return;
    const id = ++requestId.current;
    setSearching(true);
    const timer = window.setTimeout(() => {
      searchMedications(token, query)
        .then((found) => {
          if (id === requestId.current) setResults(found.slice(0, 12));
        })
        .catch(() => {
          if (id === requestId.current) setResults([]);
        })
        .finally(() => {
          if (id === requestId.current) setSearching(false);
        });
    }, 180);
    return () => window.clearTimeout(timer);
  }, [token, query, open]);

  function pick(medication: Medication) {
    setQuery("");
    setOpen(false);
    onPick(medication);
  }

  function custom() {
    const name = query.trim();
    setQuery("");
    setOpen(false);
    onCustom(name);
  }

  return (
    <div className="picker">
      <input
        aria-label="Search medications"
        placeholder="Type a drug name (brand or generic)..."
        value={query}
        onChange={(e) => {
          setQuery(e.target.value);
          setOpen(true);
        }}
        onFocus={() => setOpen(true)}
        onBlur={() => window.setTimeout(() => setOpen(false), 150)}
        autoComplete="off"
      />
      {open && (
        <div className="picker-menu" role="listbox">
          {results.map((med) => (
            <button
              type="button"
              key={med.id}
              role="option"
              aria-selected={false}
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => pick(med)}
            >
              <span>
                <strong>{medicationLabel(med)}</strong>
                {med.generic_name && med.generic_name.toLowerCase() !== med.name.toLowerCase() && (
                  <span className="muted"> ({med.generic_name})</span>
                )}
              </span>
              <span className={med.price_cents === null ? "price-missing" : "muted"}>
                {med.price_cents === null ? "no price set" : formatMoney(med.price_cents)}
              </span>
            </button>
          ))}
          {!searching && results.length === 0 && <div className="muted picker-empty">No match in the formulary.</div>}
          <button type="button" className="picker-custom" onMouseDown={(e) => e.preventDefault()} onClick={custom}>
            + {query.trim() ? `Add "${query.trim()}" as a custom item` : "Add a custom item (not in the formulary)"}
          </button>
        </div>
      )}
    </div>
  );
}
