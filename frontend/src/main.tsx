import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import "./styles.css";
import { AuthProvider, useAuth } from "./auth";
import { I18nProvider, useI18n } from "./i18n";
import { Shell } from "./Shell";
import Admin from "./pages/Admin";
import Advisor from "./pages/Advisor";
import CommandCenter from "./pages/CommandCenter";
import Login from "./pages/Login";
import Memory from "./pages/Memory";
import OpsCenter from "./pages/OpsCenter";
import Org from "./pages/Org";
import { Finance, ProjectDetail, Projects } from "./pages/ProjectsFinance";
import { PlanEditor, PlanList } from "./pages/Restructuring";
import Simulator from "./pages/Simulator";
import { CaseDetail, Cases, WorkflowEditor, Workflows } from "./pages/Cases";
import { Companies, Judiciary, Legislation, Oversight, Safety } from "./pages/Governance";
import HR from "./pages/HR";
import Portal from "./pages/Portal";
import Procurement from "./pages/Procurement";
import Reports from "./pages/Reports";

function App() {
  const { me, loading, has } = useAuth();
  const { t } = useI18n();
  if (window.location.pathname.startsWith("/portal")) return <Routes><Route path="/portal/*" element={<Portal />} /></Routes>;
  if (loading) return <div className="empty">{t("loading")}</div>;
  if (!me) return <Login />;
  return (
    <Shell>
      <Routes>
        <Route path="/" element={has("dashboard") ? <CommandCenter /> : <Navigate to="/org" />} />
        <Route path="/ops" element={<OpsCenter />} />
        <Route path="/org" element={<Org />} />
        <Route path="/org/:id" element={<Org />} />
        <Route path="/restructuring" element={<PlanList />} />
        <Route path="/restructuring/:id" element={<PlanEditor />} />
        <Route path="/simulator" element={<Simulator />} />
        <Route path="/memory" element={<Memory />} />
        <Route path="/memory/decisions/:id" element={<DecisionRedirect />} />
        <Route path="/memory/directives" element={<Navigate to="/memory?tab=directives" />} />
        <Route path="/advisor" element={<Advisor />} />
        <Route path="/projects" element={<Projects />} />
        <Route path="/projects/:id" element={<ProjectDetail />} />
        <Route path="/finance" element={<Finance />} />
        <Route path="/admin" element={<Admin />} />
        <Route path="/cases" element={<Cases />} />
        <Route path="/cases/:id" element={<CaseDetail />} />
        <Route path="/workflows" element={<Workflows />} />
        <Route path="/workflows/:id" element={<WorkflowEditor />} />
        <Route path="/hr" element={<HR />} />
        <Route path="/procurement" element={<Procurement />} />
        <Route path="/companies" element={<Companies />} />
        <Route path="/oversight" element={<Oversight />} />
        <Route path="/judiciary" element={<Judiciary />} />
        <Route path="/legislation" element={<Legislation />} />
        <Route path="/safety" element={<Safety />} />
        <Route path="/reports" element={<Reports />} />
        <Route path="/admin/access" element={<Navigate to="/admin?tab=delegation" />} />
        <Route path="*" element={<Navigate to="/" />} />
      </Routes>
    </Shell>
  );
}

function DecisionRedirect() {
  const id = location.pathname.split("/").pop();
  return <Navigate to={`/memory?decision=${id}`} replace />;
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <I18nProvider>
      <AuthProvider>
        <BrowserRouter>
          <App />
        </BrowserRouter>
      </AuthProvider>
    </I18nProvider>
  </StrictMode>,
);
