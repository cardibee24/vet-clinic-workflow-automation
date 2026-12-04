import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { AuthProvider } from "./auth/AuthContext";
import { Layout } from "./components/Layout";
import { ProtectedRoute } from "./components/ProtectedRoute";
import { LoginPage } from "./pages/LoginPage";
import { DashboardPage } from "./pages/DashboardPage";
import { OwnersPage } from "./pages/OwnersPage";
import { OwnerDetailPage } from "./pages/OwnerDetailPage";
import { PetDetailPage } from "./pages/PetDetailPage";
import { AppointmentsPage } from "./pages/AppointmentsPage";
import { AppointmentDetailPage } from "./pages/AppointmentDetailPage";
import { InvoicesPage } from "./pages/InvoicesPage";
import { InvoiceDetailPage } from "./pages/InvoiceDetailPage";
import { InvoicePrintPage } from "./pages/InvoicePrintPage";
import { QueuePage } from "./pages/QueuePage";
import { AssistantPage } from "./pages/AssistantPage";
import { CheckQueuePage } from "./pages/CheckQueuePage";
import { SelfCheckInPage } from "./pages/SelfCheckInPage";
import { StaffPage } from "./pages/StaffPage";
import { AuditLogPage } from "./pages/AuditLogPage";
import { ChangePasswordPage } from "./pages/ChangePasswordPage";
import { ClinicProvider } from "./clinic/ClinicContext";
import { MedicationsPage } from "./pages/MedicationsPage";
import { ServicesPage } from "./pages/ServicesPage";
import { SettingsPage } from "./pages/SettingsPage";
import { RemindersPage } from "./pages/RemindersPage";
import { KnowledgePage } from "./pages/KnowledgePage";
import { ImportPage } from "./pages/ImportPage";
import { PrescriptionPrintPage } from "./pages/PrescriptionPrintPage";
import { ConsentPrintPage } from "./pages/ConsentPrintPage";
import { CalendarPage } from "./pages/CalendarPage";
import { InsightsPage } from "./pages/InsightsPage";
import { BookPage } from "./pages/BookPage";

function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/check-queue" element={<CheckQueuePage />} />
          <Route path="/check-queue/:appointmentId" element={<CheckQueuePage />} />
          <Route path="/self-check-in" element={<SelfCheckInPage />} />
          <Route path="/book" element={<BookPage />} />
          <Route element={<ProtectedRoute />}>
            <Route element={<ClinicProvider />}>
            <Route path="invoices/:invoiceId/print" element={<InvoicePrintPage />} />
            <Route path="appointments/:appointmentId/prescription/print" element={<PrescriptionPrintPage />} />
            <Route path="pets/:petId/consent/print" element={<ConsentPrintPage />} />
            <Route element={<Layout />}>
              <Route index element={<Navigate to="/dashboard" replace />} />
              <Route path="dashboard" element={<DashboardPage />} />
              <Route path="owners" element={<OwnersPage />} />
              <Route path="owners/:ownerId" element={<OwnerDetailPage />} />
              <Route path="pets/:petId" element={<PetDetailPage />} />
              <Route path="appointments" element={<AppointmentsPage />} />
              <Route path="appointments/:appointmentId" element={<AppointmentDetailPage />} />
              <Route path="invoices" element={<InvoicesPage />} />
              <Route path="invoices/:invoiceId" element={<InvoiceDetailPage />} />
              <Route path="queue" element={<QueuePage />} />
              <Route path="calendar" element={<CalendarPage />} />
              <Route path="insights" element={<InsightsPage />} />
              <Route path="assistant" element={<AssistantPage />} />
              <Route path="account/password" element={<ChangePasswordPage />} />
              <Route path="staff" element={<StaffPage />} />
              <Route path="audit" element={<AuditLogPage />} />
              <Route path="medications" element={<MedicationsPage />} />
              <Route path="services" element={<ServicesPage />} />
              <Route path="reminders" element={<RemindersPage />} />
              <Route path="knowledge" element={<KnowledgePage />} />
              <Route path="import" element={<ImportPage />} />
              <Route path="settings" element={<SettingsPage />} />
            </Route>
            </Route>
          </Route>
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </BrowserRouter>
    </AuthProvider>
  );
}

export default App;
