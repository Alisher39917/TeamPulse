import { useEffect, useState } from "react";
import { useLocation } from "react-router-dom";
import { motion } from "motion/react";
import { Github, GitBranch, MessageSquare, Layers, ShieldCheck, Key } from "lucide-react";
import { oauthStatus, oauthConnect, initSession, oauthSaveClient, oauthDisconnect } from "../../api/endpoints";
import { Card } from "../../components/ui/Card";
import { Modal } from "../../components/ui/Modal";
import { staggerList } from "../../animations";

const LOCAL_KEYS: Record<string, string> = {
  github: "tp_gh", jira: "tp_jira", slack: "tp_slack", clickup: "tp_cu",
};

const PROVIDERS = [
  { id: "github", name: "GitHub", icon: Github, color: "text-purple-400" },
  { id: "jira", name: "Jira", icon: GitBranch, color: "text-blue-400" },
  { id: "slack", name: "Slack", icon: MessageSquare, color: "text-cyan-400" },
  { id: "clickup", name: "ClickUp", icon: Layers, color: "text-amber-400" },
];

export default function ConnectPage() {
  const location = useLocation();
  const [status, setStatus] = useState<any>({ providers: {} });
  const [loading, setLoading] = useState(false);
  const [manualTokens, setManualTokens] = useState({
    jiraEmail: "", jiraToken: "", jiraDomain: "",
    ghToken: "", slackToken: "", clickupToken: ""
  });
  const [msg, setMsg] = useState<{ type: "error" | "success"; text: string } | null>(null);

  // Modal State for OAuth setup
  const [setupProvider, setSetupProvider] = useState<string | null>(null);
  const [cid, setCid] = useState("");
  const [csec, setCsec] = useState("");
  const [savingKeys, setSavingKeys] = useState(false);

  // Disconnect state
  const [disconnecting, setDisconnecting] = useState<string | null>(null);

  const loadStatus = async () => {
    try {
      const s = await oauthStatus();
      if (s && s.providers) setStatus(s);
    } catch (e) {
      console.error("Failed to load OAuth status", e);
    }
  };

  useEffect(() => {
    loadStatus();

    const params = new URLSearchParams(location.search);
    const errMsg = params.get("oauth_error");
    const storedErr = sessionStorage.getItem("tp_oauth_error");

    if (errMsg || storedErr) {
      setMsg({ type: "error", text: decodeURIComponent(errMsg || storedErr || "") });
      sessionStorage.removeItem("tp_oauth_error");
      window.history.replaceState({}, document.title, "/connect");
    } else if (params.get("oauth") === "connected") {
      setMsg({ type: "success", text: "Platform connected successfully!" });
      loadStatus();
      window.history.replaceState({}, document.title, "/connect");
    }
  }, [location]);

  const handleManualConnect = async () => {
    setLoading(true);
    setMsg(null);

    const payload: any = {};
    if (manualTokens.jiraToken) payload.jiraToken = manualTokens.jiraToken;
    if (manualTokens.ghToken) payload.ghToken = manualTokens.ghToken;
    if (manualTokens.slackToken) payload.slackToken = manualTokens.slackToken;
    if (manualTokens.clickupToken) payload.clickupToken = manualTokens.clickupToken;

    const res = await initSession(payload);
    setLoading(false);

    if (res.ok) {
      setMsg({ type: "success", text: "Manual credentials applied successfully." });
      localStorage.setItem("tp_jira", JSON.stringify({ email: manualTokens.jiraEmail, token: manualTokens.jiraToken, domain: manualTokens.jiraDomain }));
      localStorage.setItem("tp_gh", JSON.stringify({ token: manualTokens.ghToken }));
      localStorage.setItem("tp_slack", JSON.stringify({ token: manualTokens.slackToken }));
      localStorage.setItem("tp_cu", JSON.stringify({ token: manualTokens.clickupToken }));
    } else {
      setMsg({ type: "error", text: res.error });
    }
  };

  const saveOAuthKeys = async () => {
    if (!setupProvider) return;
    setSavingKeys(true);
    setMsg(null);

    try {
      await oauthSaveClient(setupProvider, cid, csec);
      setSetupProvider(null);
      setCid(""); setCsec("");
      await loadStatus();
      setMsg({ type: "success", text: `${setupProvider} keys saved successfully!` });
    } catch (e: any) {
      const errorMsg = e?.response?.data?.error || e?.message || "Failed to save keys.";
      setMsg({ type: "error", text: errorMsg });
    }
    setSavingKeys(false);
  };

  const handleDisconnect = async (id: string, name: string) => {
    if (!window.confirm(`Disconnect ${name}? Saved history stays, but live data from ${name} will stop.`)) return;
    setDisconnecting(id);
    setMsg(null);
    try {
      await oauthDisconnect(id);
      localStorage.removeItem(LOCAL_KEYS[id]);
      await loadStatus();
      setMsg({ type: "success", text: `${name} disconnected.` });
    } catch (e: any) {
      setMsg({ type: "error", text: e?.response?.data?.error || e?.message || "Disconnect failed." });
    }
    setDisconnecting(null);
  };

  return (
    <motion.section variants={staggerList} initial="initial" animate="animate" className="max-w-6xl mx-auto">
      <header className="mb-8">
        <h2 className="text-2xl font-semibold tracking-tight">Connect Platforms</h2>
        <p className="mt-1 text-sm text-slate-400">Authenticate via OAuth or manually enter API tokens to unlock real-time data.</p>
      </header>

      {msg && (
        <div className={`mb-6 rounded-xl border px-4 py-3 text-sm ${
          msg.type === "error" ? "border-red-500/30 bg-red-500/10 text-red-300" : "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
        }`}>
          {msg.text}
        </div>
      )}

      <div className="grid gap-8 lg:grid-cols-2">
        {/* Option 1: OAuth */}
        <div className="space-y-5">
          <div className="flex items-center gap-2 border-b border-navy-600 pb-2">
            <ShieldCheck className="text-accent-400" size={20} />
            <h3 className="text-lg font-semibold">Option 1: Connect via OAuth</h3>
          </div>
          <p className="text-sm text-slate-400">Authorize Team Pulse to securely read your platform data in real-time. Tokens are encrypted server-side.</p>

          <div className="grid gap-3">
            {PROVIDERS.map((p) => {
              const info = status?.providers?.[p.id];
              const isConnected = info?.connected;
              const isConfigured = info?.configured;

              return (
                <div key={p.id} className="flex items-center justify-between rounded-xl border border-navy-600 bg-navy-800/50 p-4">
                  <div className="flex items-center gap-3">
                    <p.icon size={20} className={p.color} />
                    <div>
                      <span className="font-medium">{p.name}</span>
                      {info?.account && <div className="text-[11px] text-slate-500">{info.account}</div>}
                    </div>
                  </div>

                  {isConnected ? (
                    <div className="flex items-center gap-2">
                      <span className="text-xs font-semibold text-emerald-400 bg-emerald-500/10 px-3 py-1 rounded-full">Connected</span>
                      <button
                        onClick={() => handleDisconnect(p.id, p.name)}
                        disabled={disconnecting === p.id}
                        className="text-xs text-red-300 hover:text-red-200 bg-red-500/10 hover:bg-red-500/20 px-3 py-1.5 rounded-lg transition-colors disabled:opacity-50"
                      >
                        {disconnecting === p.id ? "Disconnecting..." : "Disconnect"}
                      </button>
                    </div>
                  ) : isConfigured ? (
                    <button onClick={() => oauthConnect(p.id as any)} className="rounded-lg bg-accent-500 px-4 py-1.5 text-xs font-semibold text-white hover:bg-accent-400 transition-colors">
                      Connect
                    </button>
                  ) : (
                    <button onClick={() => setSetupProvider(p.id)} className="text-xs text-slate-400 hover:text-accent-400 bg-navy-700 hover:bg-navy-600 px-3 py-1.5 rounded-lg transition-colors">
                      Setup Auth →
                    </button>
                  )}
                </div>
              );
            })}
          </div>
        </div>

        {/* Option 2: Manual Entry */}
        <div className="space-y-5">
          <div className="flex items-center gap-2 border-b border-navy-600 pb-2">
            <Key className="text-accent-400" size={20} />
            <h3 className="text-lg font-semibold">Option 2: Manual Token Entry</h3>
          </div>
          <p className="text-sm text-slate-400">Paste your Personal Access Tokens. These are applied directly to your current browser session.</p>

          <Card>
            <div className="space-y-4">
              <div>
                <label className="mb-1 block text-xs uppercase text-slate-500">GitHub Token</label>
                <input className="input" placeholder="ghp_..." type="password" value={manualTokens.ghToken} onChange={(e) => setManualTokens({...manualTokens, ghToken: e.target.value})} />
              </div>
              <div>
                <label className="mb-1 block text-xs uppercase text-slate-500">Slack Token</label>
                <input className="input" placeholder="xoxb-..." type="password" value={manualTokens.slackToken} onChange={(e) => setManualTokens({...manualTokens, slackToken: e.target.value})} />
              </div>
              <div>
                <label className="mb-1 block text-xs uppercase text-slate-500">ClickUp Token</label>
                <input className="input" placeholder="pk_..." type="password" value={manualTokens.clickupToken} onChange={(e) => setManualTokens({...manualTokens, clickupToken: e.target.value})} />
              </div>
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="mb-1 block text-xs uppercase text-slate-500">Jira Email</label>
                  <input className="input" placeholder="you@company.com" value={manualTokens.jiraEmail} onChange={(e) => setManualTokens({...manualTokens, jiraEmail: e.target.value})} />
                </div>
                <div>
                  <label className="mb-1 block text-xs uppercase text-slate-500">Jira Token</label>
                  <input className="input" placeholder="ATATT..." type="password" value={manualTokens.jiraToken} onChange={(e) => setManualTokens({...manualTokens, jiraToken: e.target.value})} />
                </div>
              </div>
              <div>
                <label className="mb-1 block text-xs uppercase text-slate-500">Jira Domain</label>
                <input className="input" placeholder="yourcompany.atlassian.net" value={manualTokens.jiraDomain} onChange={(e) => setManualTokens({...manualTokens, jiraDomain: e.target.value})} />
              </div>

              <button onClick={handleManualConnect} disabled={loading} className="btn-primary w-full mt-2">
                {loading ? "Applying..." : "Apply Manual Tokens"}
              </button>
            </div>
          </Card>
        </div>
      </div>

      {/* Setup Modal */}
      <Modal open={!!setupProvider} onClose={() => setSetupProvider(null)}>
        <h3 className="mb-4 text-lg font-semibold capitalize">Setup {setupProvider} OAuth</h3>
        <div className="space-y-4">
          <div>
            <label className="text-xs text-slate-500">Client ID</label>
            <input className="input mt-1" placeholder="Enter Client ID" value={cid} onChange={(e) => setCid(e.target.value)} />
          </div>
          <div>
            <label className="text-xs text-slate-500">Client Secret</label>
            <input className="input mt-1" placeholder="Enter Client Secret" type="password" value={csec} onChange={(e) => setCsec(e.target.value)} />
          </div>
          <div className="flex gap-2 pt-2">
            <button onClick={saveOAuthKeys} disabled={!cid || !csec || savingKeys} className="btn-primary flex-1">
              {savingKeys ? "Saving..." : "Save Credentials"}
            </button>
            <button onClick={() => setSetupProvider(null)} className="rounded-xl bg-navy-700 px-4 py-2 text-sm text-slate-200 hover:bg-navy-600">Cancel</button>
          </div>
        </div>
      </Modal>
    </motion.section>
  );
}