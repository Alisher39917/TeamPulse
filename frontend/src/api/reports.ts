// Place at: src/api/reports.ts  (next to endpoints.ts and client.ts)
import { call } from "./client";

export type SavedReportRow = {
  id: number; title: string; source: string; subtitle: string; badge: string; created_at: string | null;
};
export type SavedReportFull = SavedReportRow & { md: string; checks: any[] };

export const generateReport = (b: { llmApiKey?: string; llmProvider?: string; page: string; days?: number; context?: unknown }) =>
  call<{ report: string; title: string; subtitle: string; prediction?: Prediction }>("/reports/generate", b as any);

export const saveReport = (b: {
  source: string; title: string; subtitle?: string; badge?: string; md: string; checks?: any[];
}) => call<SavedReportRow>("/reports", b as any);

export const listReports = () => call<{ reports: SavedReportRow[] }>("/reports", undefined, "GET");
export const getReport = (id: number) => call<{ report: SavedReportFull }>("/reports/get", { id });
export const deleteReport = (id: number) => call<{ deleted: number }>("/reports/delete", { id });

const LABELS: Record<string, string> = {
  overview: "Overview", unified: "Unified View", jira: "Jira", github: "GitHub", slack: "Slack",
  clickup: "ClickUp", compare: "Compare", "ai-review": "Employee Review", "ai-team": "Team Insights",
};
export const sourceLabel = (s: string) => LABELS[s] || s || "General";
export type PredictionRule = { rule: string; op: string; threshold: number; current: number | null; projected: number; pass: boolean };
export type Prediction = {
  enabled: boolean; note?: string; horizon_days: number; platforms: string[];
  summary: { "High Performer": number; "On Track": number; "At Risk": number; total: number };
  people: { key: string; name: string; predicted_risk: number; predicted_label: string;
            platforms: { platform: string; predicted_risk: number; confidence: string; will_fail: string[]; rules: PredictionRule[] }[] }[];
};

