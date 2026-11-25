import { NavLink, Outlet } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";
import { GlobalSearch } from "./GlobalSearch";
import { WorkingAs } from "./WorkingAs";

export function Layout() {
  const { state, logout } = useAuth();
  const user = state.status === "signed-in" ? state.user : null;

  return (
    <>
      <nav className="app-nav">
        <NavLink to="/dashboard" className="brand">
          VetFlow
        </NavLink>
        <NavLink to="/dashboard" className={({ isActive }) => (isActive ? "active" : undefined)}>
          Dashboard
        </NavLink>
        <NavLink to="/owners" className={({ isActive }) => (isActive ? "active" : undefined)}>
          Owners
        </NavLink>
        <NavLink to="/appointments" className={({ isActive }) => (isActive ? "active" : undefined)}>
          Appointments
        </NavLink>
        <NavLink to="/invoices" className={({ isActive }) => (isActive ? "active" : undefined)}>
          Invoices
        </NavLink>
        <NavLink to="/queue" className={({ isActive }) => (isActive ? "active" : undefined)}>
          Queue
        </NavLink>
        <NavLink to="/assistant" className={({ isActive }) => (isActive ? "active" : undefined)}>
          Assistant
        </NavLink>
        <NavLink to="/staff" className={({ isActive }) => (isActive ? "active" : undefined)}>
          Staff
        </NavLink>
        <NavLink to="/audit" className={({ isActive }) => (isActive ? "active" : undefined)}>
          Audit
        </NavLink>
        <span className="spacer" />
        <GlobalSearch />
        <WorkingAs />
        {user && (
          <NavLink to="/account/password" className="muted" title="Change password">
            {user.full_name}
          </NavLink>
        )}
        <button type="button" className="secondary" onClick={logout}>
          Log out
        </button>
      </nav>
      <main className="page">
        <Outlet />
      </main>
    </>
  );
}
