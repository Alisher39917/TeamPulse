import { useEffect, useState } from "react";
import { getTargets, saveTargets } from "../../api/endpoints";
import { Card } from "../../components/ui/Card";
import { Skeleton } from "../../components/ui/Skeleton";
import type { Target, TargetsSchema } from "./types";

export default function TargetsTab() {
  const [items, setItems] = useState<Target[]>([]);
  const [schema, setSchema] = useState<TargetsSchema | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [ok, setOk] = useState(false);

  useEffect(() => {
    getTargets().then((r) => {
      if (!r.ok) setErr(r.error);
      else { setItems(r.data.targets); setSchema(r.data.schema); }
      setLoading(false);
    });
  }, []);

  const add = () => setItems([...items, {
    id: `t${Date.now()}`, platform: "jira", variable: "tasks_done", target: 10,
    frequency: "weekly", direction: "min",
  }]);
  const update = (i: number, patch: Partial<Target>) =>
    setItems(items.map((t, idx) => idx === i ? { ...t, ...patch } : t));
  const remove = (i: number) => setItems(items.filter((_, idx) => idx !== i));

  const save = async () => {
    setSaving(true); setErr(null); setOk(false);
    const r = await saveTargets({ targets: items });
    setSaving(false);
    if (!r.ok) setErr(r.error);
    else { setItems(r.data.targets); setOk(true); setTimeout(() => setOk(false), 1800); }
  };

  if (loading || !schema) return <Skeleton className="h-64" />;

  return (
    <div className="grid gap-5">
      {err && <div className="rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-300">{err}</div>}
      {ok && <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-3 text-sm text-emerald-300">Saved.</div>}
      <Card title={`Targets (${items.length})`}>
        <div className="grid gap-2">
          {items.map((t, i) => (
            <div key={t.id} className="grid gap-2 rounded-xl border border-navy-600 bg-navy-900/40 p-3 md:grid-cols-6">
              <select value={t.platform} onChange={(e) => update(i, { platform: e.target.value })} className="input">
                {["jira","github","slack","clickup","custom"].map((p) => <option key={p} value={p}>{p}</option>)}
              </select>
              <input className="input md:col-span-2" placeholder="Variable (e.g. tasks_done)"
                value={t.variable} onChange={(e) => update(i, { variable: e.target.value })} />
              <input className="input" type="number" step="any" value={t.target}
                onChange={(e) => update(i, { target: Number(e.target.value) })} />
              <select value={t.frequency} onChange={(e) => update(i, { frequency: e.target.value as Target["frequency"] })} className="input">
                {schema.frequencies.map((f) => <option key={f} value={f}>{f}</option>)}
              </select>
              <div className="flex gap-2">
                <select value={t.direction} onChange={(e) => update(i, { direction: e.target.value as "min"|"max" })} className="input">
                  <option value="min">≥ min</option><option value="max">≤ max</option>
                </select>
                <button onClick={() => remove(i)} className="rounded-xl bg-red-500/15 px-3 text-sm text-red-300">×</button>
              </div>
            </div>
          ))}
        </div>
        <div className="mt-4 flex gap-3">
          <button onClick={add} className="rounded-xl bg-navy-700 px-4 py-2 text-sm text-slate-200 hover:bg-navy-600">+ Add target</button>
          <button onClick={save} disabled={saving} className="btn-primary">{saving ? "Saving…" : "Save"}</button>
        </div>
      </Card>
    </div>
  );
}