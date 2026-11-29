import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { Outlet } from "react-router-dom";
import { useToken } from "../auth/AuthContext";
import { fetchLogo, getClinicSettings, type ClinicSettings } from "../api/clinic";
import { setDefaultCurrency } from "../lib/format";

interface ClinicContextValue {
  settings: ClinicSettings | null;
  /** Object URL of the uploaded logo (null if none), ready for <img src>. */
  logoUrl: string | null;
  refresh: () => Promise<void>;
}

const ClinicContext = createContext<ClinicContextValue>({ settings: null, logoUrl: null, refresh: async () => {} });

/** Loads the clinic's settings once per session and shares them (name, currency, logo...). */
export function ClinicProvider() {
  const token = useToken();
  const [settings, setSettings] = useState<ClinicSettings | null>(null);
  const [logoUrl, setLogoUrl] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const loaded = await getClinicSettings(token);
      setSettings(loaded);
      setDefaultCurrency(loaded.currency);
      if (loaded.has_logo) {
        const blob = await fetchLogo(token);
        setLogoUrl((previous) => {
          if (previous) URL.revokeObjectURL(previous);
          return URL.createObjectURL(blob);
        });
      } else {
        setLogoUrl((previous) => {
          if (previous) URL.revokeObjectURL(previous);
          return null;
        });
      }
    } catch {
      // Settings are a nicety for display; pages still work with defaults if this fails.
    }
  }, [token]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  return (
    <ClinicContext.Provider value={{ settings, logoUrl, refresh }}>
      <Outlet />
    </ClinicContext.Provider>
  );
}

export function useClinic(): ClinicContextValue {
  return useContext(ClinicContext);
}
