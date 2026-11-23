import { useEffect, useState } from "react";
import { oauthStatus, oauthSaveClient } from "../api/endpoints";
import { Card } from "./ui/Card";

export function OAuthPanel() {
  const [status, setStatus] = useState<any>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [cid, setCid] = useState("");
  const [csec, setCsec] = useState("");
  const [msg, setMsg] = useState<string | null>(null);

  const load = async () => {
    try {
      const s = await oauthStatus();
      setStatus(s);
    } catch (e) {
      console.error(e);
    }
  };

  useEffect(() => { load(); }, []);

  const saveClient = async (p: string) => {
    try {
      await oauthSaveClient(p, cid, csec);
      setEditing(null);
      setMsg(`${p} OAuth app saved successfully.`);
      await load();
    } catch (e: any) {
      setMsg(e?.response?.data?.error || "Save failed.");
    }
  };

  if (!status || !status.providers) return null;

  return (
    <Card title="Admin: Configure OAuth Apps">
      {msg && <div className="mb-3 rounded-lg bg-navy-900/60 px-3 py-2 text-xs text-slate-300">{msg}</div>}

      <div className="space-y-4">
        {Object.entries(status.providers).map(([p, info]: any) => (
          <div key={p} className="rounded-xl border border-navy-600 bg-navy-900/40 p-3">
            <div className="flex items-center justify-between mb-2">
              <span className="text-sm font-semibold capitalize text-slate-200">{p}</span>
              {info.configured && <span className="text-[10px] text-emerald-400 bg-emerald-500/10 px-2 py-0.5 rounded">Configured</span>}
            </div>

            {editing === p ? (
              <div className="grid gap-2 mt-2">
                <input className="input text-xs" placeholder="Client ID" value={cid} onChange={(e) => setCid(e.target.value)} />
                <input className="input text-xs" placeholder="Client Secret" type="password" value={csec} onChange={(e) => setCsec(e.target.value)} />
                <div className="flex gap-2">
                  <button onClick={() => saveClient(p)} className="btn-primary text-xs py-1.5 flex-1">Save</button>
                  <button onClick={() => setEditing(null)} className="bg-navy-700 hover:bg-navy-600 text-xs py-1.5 px-3 rounded-lg flex-1">Cancel</button>
                </div>
              </div>
            ) : (
              <div className="flex items-center justify-between">
                <span className="text-xs text-slate-500">{info.configured ? "Keys saved" : "No keys found"}</span>
                <button onClick={() => { setEditing(p); setCid(""); setCsec(""); }} className="text-xs text-accent-400 hover:text-accent-300">
                  {info.configured ? "Update" : "Setup Keys"}
                </button>
              </div>
            )}
          </div>
        ))}
      </div>
    </Card>
  );
}