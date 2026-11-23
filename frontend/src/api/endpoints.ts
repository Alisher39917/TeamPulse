import { call, httpRoot } from "./client";

export const initSession = (creds: Record<string, string>) => call<{ success: true }>("/session/init", creds);

/* ---- github ---- */
export const ghRepos = (ghToken: string, ghUser?: string) => call<{ repos: string[] }>("/github/repos", { ghToken, ghUser });
export const ghData  = (body: Record<string, unknown>) => call<any>("/github/data", body);

/* ---- jira ---- */
export const jiraProjects     = (b: { jiraEmail: string; jiraToken: string; jiraDomain: string }) => call<{ projects: { key: string; name: string }[] }>("/jira/projects", b);
export const jiraData         = (b: Record<string, unknown>) => call<any>("/jira/data", b);
export const jiraCharts       = (b: Record<string, unknown>) => call<any>("/jira/charts", b);
export const jiraNotifications= (b: Record<string, unknown>) => call<any>("/jira/notifications", b);
export const jiraWeeklyReport = (b: Record<string, unknown>) => call<{ report: string }>("/jira/weekly-report", b);

/* ---- slack ---- */
export const slackChannels = (slackToken: string) => call<{ channels: { id: string; name: string; is_private: boolean }[]; total_active_channels: number }>("/slack/channels", { slackToken });
export const slackData     = (b: Record<string, unknown>) => call<any>("/slack/data", b);
export const slackLists    = (b: Record<string, unknown>) => call<any>("/slack/lists", b);
export const slackFeedback = (b: Record<string, unknown>) => call<any>("/slack/feedback-list", b);
export const slackBugs     = (b: Record<string, unknown>) => call<any>("/slack/bug-list", b);
export const slackSummary  = (b: Record<string, unknown>) => call<{ report: string }>("/slack/summary", b);

/* ---- clickup ---- */
export const clickupData = (b: Record<string, unknown>) => call<any>("/clickup/data", b);

/* ---- overview ---- */
export const overviewRefresh = (b: Record<string, unknown>) => call<any>("/overview/refresh", b);
export const overviewData    = (b: { days?: number }) => call<any>("/overview/data", b);
export const overviewCompare = (b: Record<string, unknown>) => call<any>("/overview/compare", b);
export const overviewCompareReport = (b: Record<string, unknown>) => call<{ report: string }>("/overview/compare-report", b);
export const overviewBackfill = (b: Record<string, unknown>) => call<any>("/overview/backfill", b);
export const overviewClickupSnapshot = (b: Record<string, unknown>) => call<any>("/overview/clickup-snapshot", b);

/* ---- settings ---- */
export const settingsHistory   = () => call<any>("/settings/history", undefined, "GET");
export const settingsPurge     = (b: { platform: string; before?: string }) => call<any>("/settings/history/purge", b);
export const settingsTables    = () => call<{ tables: { name: string; rows: number }[] }>("/settings/db/tables", undefined, "GET");
export const settingsRows      = (b: { table: string; limit?: number; offset?: number }) => call<any>("/settings/db/rows", b);
export const getCriteria       = () => call<any>("/settings/criteria", undefined, "GET");
export const saveCriteria      = (b: Record<string, unknown>) => call<any>("/settings/criteria", b);
export const resetCriteria     = () => call<any>("/settings/criteria/reset", {});
export const getTargets        = () => call<any>("/settings/targets", undefined, "GET");
export const saveTargets       = (b: Record<string, unknown>) => call<any>("/settings/targets", b);

/* ---- AI ---- */
export const employeeProgress = (b: Record<string, unknown>) => call<any>("/employee-progress", b);
export const teamInsights     = (b: Record<string, unknown>) => call<any>("/team-insights", b);

/* ---- OAuth ---- */
export const oauthStatus = async (): Promise<any> => {
  const res = await httpRoot.get("/oauth/status");
  return res.data;
};

export const oauthConnect = (provider: "jira" | "github" | "slack" | "clickup") => {
  window.location.href = `/oauth/${provider}/start`;
};

export const oauthDisconnect = async (provider: string): Promise<any> => {
  const res = await httpRoot.post(`/oauth/${provider}/disconnect`, {});
  return res.data;
};

export const oauthSaveClient = async (provider: string, client_id: string, client_secret: string): Promise<any> => {
  const res = await httpRoot.post(`/oauth/${provider}/config`, { client_id, client_secret });
  return res.data;
};
// Add this to the bottom of endpoints.ts
export const adminLogin = (adminId: string, password: string) =>
  call<{ success: true }>("/admin/login", { adminId, password });

  /* ---- clickup workspaces & spaces ---- */
export const getClickUpWorkspaces = (clickupToken: string) =>
  call<{ workspaces: { id: string; name: string }[] }>("/clickup/workspaces", { clickupToken });

export const getClickUpSpaces = (clickupToken: string, workspace: string) =>
  call<{ spaces: { id: string; name: string }[] }>("/clickup/spaces", { clickupToken, workspace });

export const getClickUpProjects = (clickupToken: string, space: string) =>
  call<{ projects: { id: string; name: string; folder: string }[] }>("/clickup/projects", { clickupToken, space });

export const logout = () => call<{ success: true }>("/logout", {});
export const authCheck = async (): Promise<boolean> => {
  try {
    const res = await httpRoot.get("/api/auth/check");
    return !!res.data?.authenticated;
  } catch {
    return false;
  }
};
