import { NavLink, Outlet } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";
import { GlobalSearch } from "./GlobalSearch";
import { TriageAlertBanner } from "./TriageAlertBanner";
import { WorkingAs } from "./WorkingAs";

export function Layout() {
  const { state, logout } = useAuth();
  const user = state.status === "signed-in" ? state.user : null;

  return (
    <>
      <TriageAlertBanner />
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
        <NavLink to="/calendar" className={({ isActive }) => (isActive ? "active" : undefined)}>
          Calendar
        </NavLink>
        <NavLink to="/invoices" className={({ isActive }) => (isActive ? "active" : undefined)}>
          Invoices
        </NavLink>
        <NavLink to="/queue" className={({ isActive }) => (isActive ? "active" : undefined)}>
          Queue
        </NavLink>
        <NavLink to="/insights" className={({ isActive }) => (isActive ? "active" : undefined)}>
          Insights
        </NavLink>
        <NavLink to="/assistant" className={({ isActive }) => (isActive ? "active" : undefined)}>
          Assistant
        </NavLink>
        <NavLink to="/reminders" className={({ isActive }) => (isActive ? "active" : undefined)}>
          Reminders
        </NavLink>
        <details className="nav-menu">
          <summary>Setup</summary>
          <div className="nav-menu-items">
            <NavLink to="/medications">Medications</NavLink>
            <NavLink to="/services">Price list</NavLink>
            <NavLink to="/knowledge">Knowledge base</NavLink>
            <NavLink to="/import">Import data</NavLink>
            <NavLink to="/settings">Clinic settings</NavLink>
            <NavLink to="/staff">Staff</NavLink>
            <NavLink to="/audit">Audit</NavLink>
          </div>
        </details>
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
