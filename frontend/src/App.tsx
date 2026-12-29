import type { ReactNode } from "react";
import { BrowserRouter, Navigate, Route, Routes, useParams } from "react-router-dom";

import { AuthProvider, useAuth, useUser } from "./auth/AuthContext";
import { can, homePath } from "./auth/permissions";
import type { Permission } from "./auth/permissions";
import { Layout } from "./components/Layout";
import { Empty, ErrorNotice, Loading } from "./components/ui";
import { FailureMapPage } from "./pages/FailureMapPage";
import { IncidentPage } from "./pages/IncidentPage";
import { IncidentsPage } from "./pages/IncidentsPage";
import { LoginPage } from "./pages/LoginPage";
import { OverviewPage } from "./pages/OverviewPage";
import { RegressionPage } from "./pages/RegressionPage";
import { RegressionRunPage } from "./pages/RegressionRunPage";
import { ReportPage } from "./pages/ReportPage";
import { TripPage } from "./pages/TripPage";
import { TripsPage } from "./pages/TripsPage";

export default function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <Gate />
      </BrowserRouter>
    </AuthProvider>
  );
}

/** Nothing but the login page exists until the user is known. The address stays as it was,
 * so logging in continues to the page that was asked for. */
function Gate() {
  const { status, retry } = useAuth();
  if (status.kind === "starting") return <Loading what="Starting" />;
  if (status.kind === "unreachable") {
    return (
      <main className="mx-auto max-w-lg p-8">
        <ErrorNotice error={status.error} onRetry={retry} />
      </main>
    );
  }
  if (status.kind === "signed_out") return <LoginPage notice={status.notice} />;
  return <Pages home={homePath(status.user.role)} />;
}

function Pages({ home }: { home: string }) {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Navigate to={home} replace />} />
        <Route path="overview" element={<Only needs="view_fleet"><OverviewPage /></Only>} />
        <Route path="incidents" element={<IncidentsPage />} />
        <Route path="incidents/:id" element={<ById page={(id) => <IncidentPage key={id} id={id} />} />} />
        <Route path="map" element={<Only needs="view_fleet"><FailureMapPage /></Only>} />
        <Route path="trips" element={<TripsPage />} />
        <Route path="trips/:id" element={<ById page={(id) => <TripPage key={id} id={id} />} />} />
        <Route path="regression" element={<Only needs="view_fleet"><RegressionPage /></Only>} />
        <Route path="regression/runs/:id" element={<Only needs="view_fleet"><ById page={(id) => <RegressionRunPage key={id} id={id} />} /></Only>} />
        <Route path="report" element={<Only needs="report_incidents"><ReportPage /></Only>} />
        <Route path="*" element={<Empty title="Page not found">Pick a page from the menu.</Empty>} />
      </Route>
    </Routes>
  );
}

function ById({ page }: { page: (id: string) => ReactNode }) {
  const { id = "" } = useParams();
  return page(encodeURIComponent(id));
}

function Only({ needs, children }: { needs: Permission; children: ReactNode }) {
  const user = useUser();
  if (can(user.role, needs)) return children;
  return <Empty title="This page isn't available for your role">Log in with another account to see it.</Empty>;
}
