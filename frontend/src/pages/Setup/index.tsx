import { useState } from "react";
import { motion } from "motion/react";
import { initSession, jiraProjects, ghRepos, slackChannels } from "../../api/endpoints";
import { Card } from "../../components/ui/Card";
import { Skeleton } from "../../components/ui/Skeleton";
import { staggerList } from "../../animations";

type Provider = "jira" | "github" | "slack" | "clickup" | "llm";

export default function SetupPage() {
  const [creds, setCreds] = useState({
    jiraEmail: "", jiraToken: "", jiraDomain: "",
    ghToken: "", ghUser: "",
    slackToken: "",
    clickupToken: "",
    llmApiKey: "",
  });
  const [verified, setVerified] = useState<Record<Provider, "idle" | "loading" | "ok" | "err">>({
    jira: "idle", github: "idle", slack: "idle", clickup: "idle", llm: "idle",
  });
  const [options, setOptions] = useState<{ jira: string[]; github: string[]; slack: { id: string; name: string }[] }>({
    jira: [], github: [], slack: [],
  });
  const [err, setErr] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  const verifyJira = async () => {
    setVerified((v) => ({ ...v, jira: "loading" }));
    const r = await jiraProjects({ jiraEmail: creds.jiraEmail, jiraToken: creds.jiraToken, jiraDomain: creds.jiraDomain });
    if (!r.ok) { setVerified((v) => ({ ...v, jira: "err" })); setErr(r.error); return; }
    setOptions((o) => ({ ...o, jira: r.data.projects.map((p) => p.key) }));
    setVerified((v) => ({ ...v, jira: "ok" }));
  };

  const verifyGithub = async () => {
    setVerified((v) => ({ ...v, github: "loading" }));
    const r = await ghRepos(creds.ghToken, creds.ghUser || undefined);
    if (!r.ok) { setVerified((v) => ({ ...v, github: "err" })); setErr(r.error); return; }
    setOptions((o) => ({ ...o, github: r.data.repos }));
    setVerified((v) => ({ ...v, github: "ok" }));
  };

  const verifySlack = async () => {
    setVerified((v) => ({ ...v, slack: "loading" }));
    const r = await slackChannels(creds.slackToken);
    if (!r.ok) { setVerified((v) => ({ ...v, slack: "err" })); setErr(r.error); return; }
    setOptions((o) => ({ ...o, slack: r.data.channels }));
    setVerified((v) => ({ ...v, slack: "ok" }));
  };

  const establishSession = async () => {
    const payload: Record<string, string> = {};
    if (creds.jiraToken) payload.jiraToken = creds.jiraToken;
    if (creds.ghToken) payload.ghToken = creds.ghToken;
    if (creds.slackToken) payload.slackToken = creds.slackToken;
    if (creds.clickupToken) payload.clickupToken = creds.clickupToken;
    if (creds.llmApiKey) payload.llmApiKey = creds.llmApiKey;
    const r = await initSession(payload);
    if (!r.ok) { setErr(r.error); return; }
    setSaved(true);
  };

  return (
    <motion.section variants={staggerList} initial="initial" animate="animate">
      <header className="mb-6">
        <h2 className="text-2xl font-semibold tracking-tight">Workspace Connection</h2>
        <p className="mt-1 text-sm text-slate-400">
          Connect Jira, GitHub, Slack, ClickUp and your AI provider. Tokens never leave your backend.
        </p>
      </header>

      {err && (
        <div className="mb-4 rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-300">
          {err}
        </div>
      )}

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        <Card title="Jira">
          <div className="grid gap-3">
            <input className="input" placeholder="you@company.com"
              value={creds.jiraEmail} onChange={(e) => setCreds({ ...creds, jiraEmail: e.target.value })} />
            <input className="input" placeholder="Jira API token" type="password"
              value={creds.jiraToken} onChange={(e) => setCreds({ ...creds, jiraToken: e.target.value })} />
            <input className="input" placeholder="yourcompany.atlassian.net"
              value={creds.jiraDomain} onChange={(e) => setCreds({ ...creds, jiraDomain: e.target.value })} />
            <div className="flex items-center gap-3">
              <button onClick={verifyJira} className="btn-primary">Verify & List Projects</button>
              <Badge state={verified.jira} />
            </div>
            {verified.jira === "loading" && <Skeleton className="h-8" />}
            {options.jira.length > 0 && (
              <div className="text-xs text-slate-400">{options.jira.length} project(s) available</div>
            )}
          </div>
        </Card>

        <Card title="GitHub">
          <div className="grid gap-3">
            <input className="input" placeholder="ghp_…" type="password"
              value={creds.ghToken} onChange={(e) => setCreds({ ...creds, ghToken: e.target.value })} />
            <input className="input" placeholder="GitHub username (optional)"
              value={creds.ghUser} onChange={(e) => setCreds({ ...creds, ghUser: e.target.value })} />
            <div className="flex items-center gap-3">
              <button onClick={verifyGithub} className="btn-primary">Verify & List Repos</button>
              <Badge state={verified.github} />
            </div>
            {options.github.length > 0 && (
              <div className="text-xs text-slate-400">{options.github.length} repo(s) available</div>
            )}
          </div>
        </Card>

        <Card title="Slack">
          <div className="grid gap-3">
            <input className="input" placeholder="xoxb-…" type="password"
              value={creds.slackToken} onChange={(e) => setCreds({ ...creds, slackToken: e.target.value })} />
            <div className="flex items-center gap-3">
              <button onClick={verifySlack} className="btn-primary">Verify & List Channels</button>
              <Badge state={verified.slack} />
            </div>
            {options.slack.length > 0 && (
              <div className="text-xs text-slate-400">{options.slack.length} channel(s) available</div>
            )}
          </div>
        </Card>

        <Card title="ClickUp & AI">
          <div className="grid gap-3">
            <input className="input" placeholder="pk_…" type="password"
              value={creds.clickupToken} onChange={(e) => setCreds({ ...creds, clickupToken: e.target.value })} />
            <input className="input" placeholder="Gemini API key (LLM reports)" type="password"
              value={creds.llmApiKey} onChange={(e) => setCreds({ ...creds, llmApiKey: e.target.value })} />
          </div>
        </Card>
      </div>

      <div className="mt-6 flex items-center gap-3">
        <button onClick={establishSession} className="btn-primary">Establish Session</button>
        {saved && <span className="text-sm text-emerald-400">Session established — you can browse the app.</span>}
      </div>
    </motion.section>
  );
}

function Badge({ state }: { state: "idle" | "loading" | "ok" | "err" }) {
  const cls =
    state === "ok" ? "bg-emerald-500/15 text-emerald-300" :
    state === "err" ? "bg-red-500/15 text-red-300" :
    state === "loading" ? "bg-slate-500/15 text-slate-300" :
    "bg-slate-700/40 text-slate-400";
  const text = { idle: "Not verified", loading: "Checking…", ok: "Connected", err: "Failed" }[state];
  return <span className={`rounded-full px-2.5 py-1 text-[11px] ${cls}`}>{text}</span>;
}