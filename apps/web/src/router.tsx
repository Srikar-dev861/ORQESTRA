import { Navigate, createBrowserRouter } from "react-router";
import { Shell } from "./components/Shell";
import { useMe } from "./lib/hooks";
import { AuditPage } from "./pages/Audit";
import { BuilderPage } from "./pages/Builder";
import { WorkflowsPage } from "./pages/Workflows";
import { LoginPage } from "./pages/Login";
import { Placeholder } from "./pages/Placeholder";
import { PlatformTenantsPage } from "./pages/PlatformTenants";
import { SettingsPage } from "./pages/Settings";
import { UsersPage } from "./pages/Users";

function Home() {
  const me = useMe();
  if (!me.data) return null;
  return <Navigate to={me.data.user.role === "org_admin" ? "/workflows" : "/tasks"} replace />;
}

export const router = createBrowserRouter([
  { path: "/login", element: <LoginPage audience="tenant" /> },
  { path: "/platform/login", element: <LoginPage audience="platform" /> },
  {
    path: "/platform",
    element: <Shell audience="platform" />,
    children: [
      { index: true, element: <Navigate to="/platform/tenants" replace /> },
      { path: "tenants", element: <PlatformTenantsPage /> },
    ],
  },
  {
    path: "/",
    element: <Shell audience="tenant" />,
    children: [
      { index: true, element: <Home /> },
      { path: "workflows", element: <WorkflowsPage /> },
      { path: "workflows/:id", element: <BuilderPage /> },
      { path: "runs", element: <Placeholder title="Run history" /> },
      { path: "tasks", element: <Placeholder title="My tasks" /> },
      { path: "ai", element: <Placeholder title="AI assistant" /> },
      { path: "task-types", element: <Placeholder title="Task types" /> },
      { path: "users", element: <UsersPage /> },
      { path: "audit", element: <AuditPage /> },
      { path: "settings", element: <SettingsPage /> },
    ],
  },
]);
