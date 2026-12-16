import { Suspense, lazy } from "react";
import { Link, Navigate, Route, Routes, useLocation } from "react-router-dom";

import { useAuth } from "./auth/AuthContext";
import { AppLayout } from "./components/AppLayout";
import { AuthPage } from "./pages/AuthPage";
import { LandingPage } from "./pages/LandingPage";
import BrandMark from "./components/BrandMark";

const AccountPage = lazy(() =>
  import("./pages/AccountPage").then((module) => ({ default: module.AccountPage }))
);
const CompareScreenPage = lazy(() =>
  import("./pages/CompareScreenPage").then((module) => ({ default: module.CompareScreenPage }))
);
const ContractChatPage = lazy(() =>
  import("./pages/ContractChatPage").then((module) => ({ default: module.ContractChatPage }))
);
const ContractDetailPage = lazy(() =>
  import("./pages/ContractDetailPage").then((module) => ({ default: module.ContractDetailPage }))
);
const DocumentDetailPage = lazy(() =>
  import("./pages/DocumentDetailPage").then((module) => ({ default: module.DocumentDetailPage }))
);
const InvitationAcceptPage = lazy(() =>
  import("./pages/InvitationAcceptPage").then((module) => ({ default: module.InvitationAcceptPage }))
);
const ParserWorkspacePage = lazy(() =>
  import("./pages/ParserWorkspacePage").then((module) => ({ default: module.ParserWorkspacePage }))
);
const ProjectAnalyticsPage = lazy(() =>
  import("./pages/ProjectAnalyticsPage").then((module) => ({ default: module.ProjectAnalyticsPage }))
);
const ProjectDetailPage = lazy(() =>
  import("./pages/ProjectDetailPage").then((module) => ({ default: module.ProjectDetailPage }))
);
const ProjectListPage = lazy(() =>
  import("./pages/ProjectListPage").then((module) => ({ default: module.ProjectListPage }))
);
const ReviewPanelPage = lazy(() =>
  import("./pages/ReviewPanelPage").then((module) => ({ default: module.ReviewPanelPage }))
);
const SummaryExportPage = lazy(() =>
  import("./pages/SummaryExportPage").then((module) => ({ default: module.SummaryExportPage }))
);
const TraceabilityImpactPage = lazy(() =>
  import("./pages/TraceabilityImpactPage").then((module) => ({ default: module.TraceabilityImpactPage }))
);
const VerifyEmailPage = lazy(() =>
  import("./pages/VerifyEmailPage").then((module) => ({ default: module.VerifyEmailPage }))
);
const WorkspaceGatewayPage = lazy(() =>
  import("./pages/WorkspaceGatewayPage").then((module) => ({ default: module.WorkspaceGatewayPage }))
);

export function buildAuthReturnPath(location) {
  return `${location.pathname}${location.search}${location.hash}`;
}

function WorkspaceLoadingFallback({ message = "Securing your workspace...", fullScreen = true }) {
  return (
    <div
      role="status"
      aria-live="polite"
      className={`${fullScreen ? "min-h-screen" : "min-h-[60vh]"} flex items-center justify-center bg-white`}
    >
      <div className="flex flex-col items-center gap-3">
        <BrandMark size={48} className="animate-pulse" />
        <p className="text-[14px] text-[#848E9C] font-medium">{message}</p>
      </div>
    </div>
  );
}

function AuthLoadingFallback() {
  return <WorkspaceLoadingFallback message="Securing your workspace..." />;
}

function RouteLoadingFallback() {
  return <WorkspaceLoadingFallback fullScreen={false} message="Loading workspace..." />;
}

function NotFoundPage() {
  const { isAuthenticated } = useAuth();
  const targetPath = isAuthenticated ? "/dashboard" : "/";
  const targetLabel = isAuthenticated ? "Back to dashboard" : "Back to home";

  return (
    <main className="min-h-screen flex items-center justify-center bg-white px-6 py-12">
      <div className="max-w-md w-full rounded-lg border border-[#E6E8EA] bg-white p-8 text-center shadow-sm">
        <p className="text-[13px] font-semibold uppercase tracking-wider text-[#848E9C] mb-2">
          404
        </p>
        <h1 className="text-[24px] font-semibold text-[#1E2026] mb-2">
          Page not found
        </h1>
        <p className="text-[14px] text-[#848E9C] mb-6 leading-relaxed">
          The page you requested does not exist or may have been moved.
        </p>
        <Link
          to={targetPath}
          className="inline-flex items-center justify-center rounded-md bg-[#F0B90B] hover:bg-[#FFD000] text-[#1E2026] font-medium text-[14px] px-5 py-2.5 transition-colors"
        >
          {targetLabel}
        </Link>
      </div>
    </main>
  );
}

function RequireAuth({ children }) {
  const { isAuthenticated, isAuthReady } = useAuth();
  const location = useLocation();

  if (!isAuthReady) {
    return <AuthLoadingFallback />;
  }

  if (!isAuthenticated) {
    return <Navigate replace state={{ from: buildAuthReturnPath(location) }} to="/login" />;
  }

  return children;
}

function LandingOrDashboard() {
  const { isAuthenticated, isAuthReady } = useAuth();

  if (!isAuthReady) {
    return <AuthLoadingFallback />;
  }

  if (isAuthenticated) {
    return <Navigate replace to="/dashboard" />;
  }

  return <LandingPage />;
}

export function AppRoutes() {
  return (
    <Suspense fallback={<WorkspaceLoadingFallback message="Loading workspace..." />}>
      <Routes>
        {/* Public routes — no navbar */}
        <Route path="/login" element={<AuthPage />} />
        <Route path="/" element={<LandingOrDashboard />} />

        {/* Authenticated routes — shared AppLayout with navbar */}
        <Route
          element={
            <RequireAuth>
              <AppLayout suspenseFallback={<RouteLoadingFallback />} />
            </RequireAuth>
          }
        >
          <Route path="/dashboard" element={<ProjectListPage />} />
          <Route path="/account" element={<AccountPage />} />
          <Route path="/verify-email" element={<VerifyEmailPage />} />
          <Route path="/invitations/:invitationId" element={<InvitationAcceptPage />} />
          <Route path="/contracts" element={<WorkspaceGatewayPage section="contracts" />} />
          <Route path="/projects/:projectId" element={<ProjectDetailPage />} />
          <Route path="/projects/:projectId/analytics" element={<ProjectAnalyticsPage />} />
          <Route path="/contracts/:contractId" element={<ContractDetailPage />} />
          <Route path="/contracts/:contractId/parser" element={<ParserWorkspacePage />} />
          <Route path="/contracts/:contractId/chat" element={<ContractChatPage />} />
          <Route path="/documents/:documentId/parser" element={<ParserWorkspacePage />} />
          <Route path="/documents/:documentId" element={<DocumentDetailPage />} />
          <Route path="/parser" element={<WorkspaceGatewayPage section="parser" />} />
          <Route path="/compare" element={<WorkspaceGatewayPage section="compare" />} />
          <Route path="/review" element={<WorkspaceGatewayPage section="review" />} />
          <Route path="/contract-q-a" element={<WorkspaceGatewayPage section="qa" />} />
          <Route path="/analytics" element={<WorkspaceGatewayPage section="analytics" />} />
          <Route path="/compare-runs/:compareRunId" element={<CompareScreenPage />} />
          <Route path="/compare-runs/:compareRunId/review" element={<ReviewPanelPage />} />
          <Route path="/compare-runs/:compareRunId/impact" element={<TraceabilityImpactPage />} />
          <Route path="/compare-runs/:compareRunId/summary" element={<SummaryExportPage />} />
        </Route>

        <Route path="*" element={<NotFoundPage />} />
      </Routes>
    </Suspense>
  );
}

export default function App() {
  return <AppRoutes />;
}
