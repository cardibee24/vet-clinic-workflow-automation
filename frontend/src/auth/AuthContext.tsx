import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { fetchCurrentUser, login as loginRequest, type CurrentUser } from "../api/auth";
import { workingAs as workingAsRequest } from "../api/admin";

const TOKEN_STORAGE_KEY = "vetclinic.accessToken";
const WORKING_AS_STORAGE_KEY = "vetclinic.workingAs";

interface WorkingAs {
  staffId: string;
  name: string;
  token: string;
}

type AuthState =
  | { status: "loading" }
  | { status: "signed-out" }
  | { status: "signed-in"; token: string; user: CurrentUser };

interface AuthContextValue {
  state: AuthState;
  /** Who is working on this device, if someone picked their name (no PIN involved). */
  workingAs: WorkingAs | null;
  login: (email: string, password: string) => Promise<void>;
  logout: () => void;
  pickWorker: (staffId: string) => Promise<void>;
  clearWorker: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

function readStoredWorker(): WorkingAs | null {
  try {
    const raw = localStorage.getItem(WORKING_AS_STORAGE_KEY);
    return raw ? (JSON.parse(raw) as WorkingAs) : null;
  } catch {
    return null;
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<AuthState>({ status: "loading" });
  const [workingAs, setWorkingAs] = useState<WorkingAs | null>(null);

  useEffect(() => {
    const storedToken = localStorage.getItem(TOKEN_STORAGE_KEY);
    if (!storedToken) {
      setState({ status: "signed-out" });
      return;
    }
    fetchCurrentUser(storedToken)
      .then((user) => {
        setState({ status: "signed-in", token: storedToken, user });
        const worker = readStoredWorker();
        if (worker) {
          // Restore the shift's name; drop it if that staff member was since deactivated.
          fetchCurrentUser(worker.token)
            .then(() => setWorkingAs(worker))
            .catch(() => localStorage.removeItem(WORKING_AS_STORAGE_KEY));
        }
      })
      .catch(() => {
        localStorage.removeItem(TOKEN_STORAGE_KEY);
        setState({ status: "signed-out" });
      });
  }, []);

  async function login(email: string, password: string) {
    const token = await loginRequest(email, password);
    const user = await fetchCurrentUser(token.access_token);
    localStorage.setItem(TOKEN_STORAGE_KEY, token.access_token);
    localStorage.removeItem(WORKING_AS_STORAGE_KEY);
    setWorkingAs(null);
    setState({ status: "signed-in", token: token.access_token, user });
  }

  function logout() {
    localStorage.removeItem(TOKEN_STORAGE_KEY);
    localStorage.removeItem(WORKING_AS_STORAGE_KEY);
    setWorkingAs(null);
    setState({ status: "signed-out" });
  }

  async function pickWorker(staffId: string) {
    if (state.status !== "signed-in") return;
    const result = await workingAsRequest(state.token, staffId);
    const worker = { staffId: result.staff_id, name: result.name, token: result.access_token };
    localStorage.setItem(WORKING_AS_STORAGE_KEY, JSON.stringify(worker));
    setWorkingAs(worker);
  }

  function clearWorker() {
    localStorage.removeItem(WORKING_AS_STORAGE_KEY);
    setWorkingAs(null);
  }

  return (
    <AuthContext.Provider value={{ state, workingAs, login, logout, pickWorker, clearWorker }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error("useAuth must be used within an AuthProvider");
  }
  return context;
}

/**
 * Token for API calls. Pages rendered under ProtectedRoute are always signed in.
 * If someone picked their name under "Working as", their token is used so the
 * audit log names them; it grants exactly the same access as the device's own.
 */
export function useToken(): string {
  const { state, workingAs } = useAuth();
  if (state.status !== "signed-in") return "";
  return workingAs?.token ?? state.token;
}
