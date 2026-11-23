import { useEffect, useState } from "react";
import { getCriteria, saveCriteria, resetCriteria } from "../../api/endpoints";
import { Card } from "../../components/ui/Card";
import { Skeleton } from "../../components/ui/Skeleton";
import type { Criteria, CriteriaSchema } from "./types";

const PLATFORMS = ["jira", "github", "slack", "clickup"] as const;

export default function CriteriaTab() {
  const [criteria, setCriteria] = useState<Criteria | null>(null);
  const [schema, setSchema] = useState<CriteriaSchema | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [ok, setOk] = useState(false);

  useEffect(() => {
    getCriteria().then((r) => {
      if (!r.ok) setErr(r.error);
      else { setCriteria(r.data.criteria); setSchema(r.data.schema); }
      setLoading(false);
    });
  }, []);

  const save = async () => {
    setSaving(true); setErr(null); setOk(false);
    const r = await saveCriteria({ criteria });
    setSaving(false);
    if (!r.ok) setErr(r.error);
    else { setOk(true); setTimeout(() => setOk(false), 1800); }
  };

  const reset = async () => {
    const r = await resetCriteria();
    if (!r.ok) setErr(r.error);
    else { setCriteria(r.data.criteria); setSchema(r.data.schema); }
  };

  if (loading || !criteria || !schema) return <Skeleton className="h-64" />;

  return (
    <div className="grid gap-5">
      {err && <div className="rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-300">{err}</div>}
      {ok && <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-3 text-sm text-emerald-300">Saved.</div>}
      {PLATFORMS.map((p) => (
        <Card key={p} title={p.toUpperCase()}>
          <label className="flex items-center gap-2 text-sm text-slate-300">
            <input type="checkbox" checked={!!criteria[p].enabled}
              onChange={(e) => setCriteria({ ...criteria, [p]: { ...criteria[p], enabled: e.target.checked } })}
              className="h-4 w-4 rounded border-navy-600 bg-navy-900" />
            Use manual criteria for this platform
          </label>
          <div className={`mt-4 grid gap-3 md:grid-cols-3 ${criteria[p].enabled ? "" : "opacity-50 pointer-events-none"}`}>
            {schema[p].map((rule) => (
              <div key={rule.key}>
                <label className="mb-1 block text-[11px] uppercase tracking-widest text-slate-500">
                  {rule.label} ({rule.op})
                </label>
                <input className="input" type="number" step="any"
                  value={criteria[p][rule.key] ?? ""}
                  placeholder={`default ${rule.default}`}
                  onChange={(e) => setCriteria({
                    ...criteria,
                    [p]: { ...criteria[p], [rule.key]: e.target.value === "" ? null : Number(e.target.value) },
                  })} />
              </div>
            ))}
          </div>
        </Card>
      ))}
      <div className="flex gap-3">
        <button onClick={save} disabled={saving} className="btn-primary">{saving ? "Saving…" : "Save Criteria"}</button>
        <button onClick={reset} className="rounded-xl bg-navy-700 px-4 py-2 text-sm text-slate-200 hover:bg-navy-600">Reset</button>
      </div>
    </div>
  );
}