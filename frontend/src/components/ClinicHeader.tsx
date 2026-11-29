import type { ReactNode } from "react";
import { useClinic } from "../clinic/ClinicContext";

/** Letterhead for printouts: logo, clinic name, address/contact, tax ID. */
export function ClinicHeader({ children }: { children?: ReactNode }) {
  const { settings, logoUrl } = useClinic();
  return (
    <div className="print-header">
      <div className="print-brand">
        {logoUrl && <img src={logoUrl} alt="" className="print-logo" />}
        <div>
          <div className="brand">{settings?.name ?? "Clinic"}</div>
          {settings?.address && <div className="muted" style={{ whiteSpace: "pre-line" }}>{settings.address}</div>}
          {(settings?.phone || settings?.email) && (
            <div className="muted">{[settings?.phone, settings?.email].filter(Boolean).join(" · ")}</div>
          )}
          {settings?.tax_id && <div className="muted">Tax ID: {settings.tax_id}</div>}
        </div>
      </div>
      {children && <div className="print-invoice-meta">{children}</div>}
    </div>
  );
}
