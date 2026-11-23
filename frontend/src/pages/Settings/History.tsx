// History.tsx
import { useEffect, useState } from "react";
import { settingsHistory, settingsPurge } from "../../api/endpoints";
import { Card } from "../../components/ui/Card";
import { Skeleton } from "../../components/ui/Skeleton";

export default function HistoryTab() {
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [platform, setPlatform] = useState("all");
  const [before, setBefore] = useState("");
  const [msg, setMsg] = useState<string | null>(null);

  const load = async () => {
    setLoading(true);
    const r = await settingsHistory();
    if (r.ok) setData(r.data);
    setLoading(false);
  };
  useEffect(() => { load(); }, []);

  const purge = async () => {
    if (!confirm(`Delete ${platform} snapshots${before ? ` before ${before}` : " (all)"}?`)) return;
    const r = await settingsPurge({ platform, before: before || undefined });
    setMsg(r.ok ? `Removed ${r.data.removed_rows} rows, ${r.data.removed_meetings} meetings.` : r.error);
    await load();
  };

  if (loading) return <Skeleton className="h-64" />;

  return (
    <div className="grid gap-5">
      {msg && <div className="rounded-xl border border-accent-500/30 bg-accent-500/10 px-4 py-3 text-sm text-accent-400">{msg}</div>}
      <Card title="Totals">
        <div className="grid grid-cols-3 gap-4 text-sm">
          <div>Employees: <b>{data.totals.employees}</b></div>
          <div>Days tracked: <b>{data.totals.total_days_tracked}</b></div>
          <div>Rows: <b>{data.totals.rows}</b></div>
        </div>
      </Card>
      <Card title="Per platform">
        <div className="grid gap-2">
          {Object.entries(data.platforms ?? {}).map(([p, v]: any) => (
            <div key={p} className="grid grid-cols-5 gap-2 rounded-lg bg-navy-900/40 p-2 text-xs">
              <span className="text-slate-200 font-semibold">{p}</span>
              <span>{v.rows} rows</span>
              <span>{v.people} people</span>
              <span>{v.days_saved} days</span>
              <span>{v.first} → {v.last}</span>
            </div>
          ))}
        </div>
      </Card>
      <Card title="Purge">
        <div className="grid gap-3 md:grid-cols-4">
          <select className="input" value={platform} onChange={(e) => setPlatform(e.target.value)}>
            <option value="all">all</option><option value="jira">jira</option>
            <option value="github">github</option><option value="slack">slack</option><option value="clickup">clickup</option>
          </select>
          <input className="input" type="date" value={before} onChange={(e) => setBefore(e.target.value)} />
          <button onClick={purge} className="rounded-xl bg-red-500/80 px-4 py-2 text-sm text-white hover:bg-red-500">Purge</button>
        </div>
      </Card>
    </div>
  );
}