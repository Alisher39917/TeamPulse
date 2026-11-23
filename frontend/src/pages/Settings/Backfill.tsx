import { useState } from "react";
import { overviewBackfill } from "../../api/endpoints";
import { Card } from "../../components/ui/Card";

/**
 * Calls /api/overview/backfill — the one-shot N-day replay of `api_team_pulse_merged`.
 * The request body is derived from `api_overview_backfill` in app.py; the response is
 * { days, rows_written }. There is NO assumption about api_team_pulse_merged's internals:
 * if that endpoint errors on the server, `errors[]` will surface it.
 */
export default function BackfillTab() {
  const [days, setDays] = useState(14);
  const [projectName, setProjectName] = useState("");
  const [mapping, setMapping] = useState({ jiraKey: "", githubRepo: "", slackChannel: "", clickupSpace: "" });
  const [tokens, setTokens] = useState({ jiraEmail: "", jiraToken: "", jiraDomain: "", ghToken: "", slackToken: "" });
  const [busy, setBusy] = useState(false);
  const [out, setOut] = useState<{ days: number; rows_written: number } | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const run = async () => {
    setBusy(true); setErr(null); setOut(null);
    const r = await overviewBackfill({
      days: Math.min(Math.max(days, 1), 60),
      project: { name: projectName, ...mapping },
      ...tokens,
    });
    setBusy(false);
    if (!r.ok) setErr(r.error); else setOut(r.data);
  };

  return (
    <div className="grid gap-5">
      <Card title="Backfill">
        <p className="mb-3 text-xs text-slate-500">
          Runs the merged endpoint once per day for the last N days (max 60) and writes one
          snapshot per day. Each iteration makes 1 API call per platform. Slow — use sparingly.
        </p>
        {err && <div className="mb-3 rounded-lg bg-red-500/10 p-3 text-sm text-red-300">{err}</div>}
        {out && (
          <div className="mb-3 rounded-lg bg-emerald-500/10 p-3 text-sm text-emerald-300">
            Backfill finished: {out.days} days · {out.rows_written} rows written.
          </div>
        )}
        <div className="grid gap-3 md:grid-cols-3">
          <input className="input" type="number" min={1} max={60} value={days}
            onChange={(e) => setDays(Number(e.target.value))} placeholder="Days (1–60)" />
          <input className="input md:col-span-2" placeholder="Project name (must match a saved mapping)" value={projectName}
            onChange={(e) => setProjectName(e.target.value)} />
          <input className="input" placeholder="Jira key" value={mapping.jiraKey} onChange={(e) => setMapping({ ...mapping, jiraKey: e.target.value })} />
          <input className="input" placeholder="GitHub repo (owner/name)" value={mapping.githubRepo} onChange={(e) => setMapping({ ...mapping, githubRepo: e.target.value })} />
          <input className="input" placeholder="Slack channel ID" value={mapping.slackChannel} onChange={(e) => setMapping({ ...mapping, slackChannel: e.target.value })} />
          <input className="input" placeholder="ClickUp space" value={mapping.clickupSpace} onChange={(e) => setMapping({ ...mapping, clickupSpace: e.target.value })} />
          <input className="input" placeholder="Jira email" value={tokens.jiraEmail} onChange={(e) => setTokens({ ...tokens, jiraEmail: e.target.value })} />
          <input className="input" placeholder="Jira token" type="password" value={tokens.jiraToken} onChange={(e) => setTokens({ ...tokens, jiraToken: e.target.value })} />
          <input className="input" placeholder="Jira domain" value={tokens.jiraDomain} onChange={(e) => setTokens({ ...tokens, jiraDomain: e.target.value })} />
          <input className="input" placeholder="GitHub token" type="password" value={tokens.ghToken} onChange={(e) => setTokens({ ...tokens, ghToken: e.target.value })} />
          <input className="input" placeholder="Slack token" type="password" value={tokens.slackToken} onChange={(e) => setTokens({ ...tokens, slackToken: e.target.value })} />
        </div>
        <button onClick={run} disabled={busy || !projectName} className="btn-primary mt-4">
          {busy ? "Backfilling… this can take minutes" : "Run backfill"}
        </button>
      </Card>
    </div>
  );
}