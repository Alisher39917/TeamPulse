import { useEffect, useState } from "react";
import { Routes, Route, Navigate, useLocation } from "react-router-dom";
import { AnimatePresence } from "motion/react";
import Shell from "./layout/Shell";
import LoginPage from "./pages/Login";
import OverviewPage from "./pages/Overview";
import JiraPage from "./pages/Jira";
import GitHubPage from "./pages/GitHub";
import SlackPage from "./pages/Slack";
import ClickUpPage from "./pages/ClickUp";
import ComparePage from "./pages/Compare";
import AIPage from "./pages/AI";
import SettingsPage from "./pages/Settings";
import ConnectPage from "./pages/Connect";
import UnifiedPage from "./pages/Unified";
import { authCheck } from "./api/endpoints";

function RequireAuth({ children }: { children: JSX.Element }) {
  const location = useLocation();
  const [state, setState] = useState<"loading" | "yes" | "no">("loading");

  useEffect(() => {
    let alive = true;
    authCheck().then((ok) => alive && setState(ok ? "yes" : "no"));
    return () => { alive = false; };
  }, [location.pathname]);

  if (state === "loading") return null;
  if (state === "no") return <Navigate to="/login" replace />;
  return children;
}

export default function App() {
  const loc = useLocation();

  if (loc.pathname === "/login") {
    return <LoginPage />;
  }

  return (
    <RequireAuth>
      <Shell>
        <AnimatePresence mode="wait" initial={false}>
          <Routes location={loc} key={loc.pathname}>
            <Route path="/" element={<Navigate to="/overview" replace />} />
            <Route path="/overview" element={<OverviewPage />} />
            <Route path="/unified" element={<UnifiedPage />} />
            <Route path="/connect" element={<ConnectPage />} />
            <Route path="/jira" element={<JiraPage />} />
            <Route path="/github" element={<GitHubPage />} />
            <Route path="/slack" element={<SlackPage />} />
            <Route path="/clickup" element={<ClickUpPage />} />
            <Route path="/compare" element={<ComparePage />} />
            <Route path="/ai" element={<AIPage />} />
            <Route path="/settings" element={<SettingsPage />} />
            <Route path="*" element={<Navigate to="/overview" replace />} />
          </Routes>
        </AnimatePresence>
      </Shell>
    </RequireAuth>
  );
}