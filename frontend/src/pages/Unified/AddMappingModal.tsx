// Place at: src/pages/<your-unified-page-folder>/AddMappingModal.tsx
import { useEffect, useState } from "react";
import { X, Loader2 } from "lucide-react";
import {
  Mapping, Option, saveMapping, jiraProjects, githubRepos, slackChannels,
  clickupWorkspaces, clickupSpaces, clickupProjects,
} from "../../api/mappings";

type Src = { items: Option[]; loading: boolean; error: string };
const EMPTY: Src = { items: [], loading: false, error: "" };
const BLANK: Mapping = {
  name: "", jiraKey: "", githubRepo: "", slackChannel: "",
  clickupWorkspace: "", clickupSpace: "", clickupProject: "",
};

const inputCls =
  "w-full bg-slate-800 border border-white/10 text-slate-100 rounded-xl px-3 py-2 text-sm " +
  "focus:outline-none focus:ring-2 focus:ring-indigo-500 disabled:opacity-50";

/** Dropdown when the platform returned options; plain text box when it could not be loaded. */
function Field({ label, value, onChange, src, placeholder, disabled }: {
  label: string; value: string; onChange: (v: string) => void;
  src: Src; placeholder: string; disabled?: boolean;
}) {
  const useSelect = src.items.length > 0;
  return (
    <label className="block">
      <span className="flex items-center gap-2 text-xs font-medium text-slate-400 mb-1">
        {label} {src.loading && <Loader2 size={12} className="animate-spin" />}
      </span>
      {useSelect ? (
        <select className={inputCls} value={value} onChange={e => onChange(e.target.value)} disabled={disabled}>
          <option value="">— None —</option>
          {src.items.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
        </select>
      ) : (
        <input className={inputCls} value={value} placeholder={placeholder} disabled={disabled || src.loading}
               onChange={e => onChange(e.target.value)} />
      )}
      {src.error && !useSelect && (
        <span className="block text-[11px] text-amber-400 mt-1">Couldn't load list ({src.error}). Type it manually.</span>
      )}
    </label>
  );
}

export function AddMappingModal({ onClose, onSaved }: { onClose: () => void; onSaved: (m: Mapping) => void }) {
  const [form, setForm] = useState<Mapping>(BLANK);
  const [jira, setJira] = useState<Src>({ ...EMPTY, loading: true });
  const [gh, setGh] = useState<Src>({ ...EMPTY, loading: true });
  const [slack, setSlack] = useState<Src>({ ...EMPTY, loading: true });
  const [cuWs, setCuWs] = useState<Src>({ ...EMPTY, loading: true });
  const [cuSpace, setCuSpace] = useState<Src>(EMPTY);
  const [cuProj, setCuProj] = useState<Src>(EMPTY);
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState("");

  const set = (k: keyof Mapping) => (v: string) => setForm(f => ({ ...f, [k]: v }));

  const load = async (fn: () => Promise<any>, setter: (s: Src) => void) => {
    setter({ ...EMPTY, loading: true });
    const r = await fn();
    setter(r.ok ? { items: r.data, loading: false, error: "" } : { items: [], loading: false, error: r.error });
  };

  // Load the live lists from every connected platform when the modal opens.
  useEffect(() => {
    load(jiraProjects, setJira);
    load(githubRepos, setGh);
    load(slackChannels, setSlack);
    load(clickupWorkspaces, setCuWs);
  }, []);

  // ClickUp is a chain: workspace -> space -> folder/list.
  useEffect(() => {
    setCuSpace(EMPTY); setCuProj(EMPTY);
    setForm(f => ({ ...f, clickupSpace: "", clickupProject: "" }));
    if (form.clickupWorkspace) load(() => clickupSpaces(form.clickupWorkspace), setCuSpace);
  }, [form.clickupWorkspace]);

  useEffect(() => {
    setCuProj(EMPTY);
    setForm(f => ({ ...f, clickupProject: "" }));
    if (form.clickupSpace) load(() => clickupProjects(form.clickupSpace), setCuProj);
  }, [form.clickupSpace]);

  const submit = async () => {
    setErr("");
    if (!form.name.trim()) return setErr("Give the project a name.");
    setSaving(true);
    const r = await saveMapping(form);
    setSaving(false);
    if (!r.ok) return setErr(r.error);
    onSaved(r.data.mapping);
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4" onClick={onClose}>
      <div className="w-full max-w-lg max-h-[90vh] overflow-y-auto rounded-2xl bg-slate-900 border border-white/10 p-6 shadow-2xl"
           onClick={e => e.stopPropagation()}>
        <div className="flex items-center justify-between mb-1">
          <h3 className="text-lg font-semibold text-white">Add Project Mapping</h3>
          <button onClick={onClose} className="text-slate-400 hover:text-white"><X size={18} /></button>
        </div>
        <p className="text-xs text-slate-400 mb-5">Link one project across your tools. Leave a platform empty to skip it.</p>

        <div className="space-y-4">
          <label className="block">
            <span className="text-xs font-medium text-slate-400 mb-1 block">Project name *</span>
            <input className={inputCls} value={form.name} onChange={e => set("name")(e.target.value)}
                   placeholder="e.g. Weapon Detection" autoFocus />
          </label>

          <Field label="Jira project" src={jira} value={form.jiraKey} onChange={set("jiraKey")} placeholder="Jira key, e.g. WD" />
          <Field label="GitHub repository" src={gh} value={form.githubRepo} onChange={set("githubRepo")} placeholder="owner/repo" />
          <Field label="Slack channel" src={slack} value={form.slackChannel} onChange={set("slackChannel")} placeholder="Channel ID, e.g. C01ABC" />

          <div className="rounded-xl border border-white/10 p-3 space-y-3">
            <div className="text-xs font-semibold text-slate-300">ClickUp</div>
            <Field label="Workspace" src={cuWs} value={form.clickupWorkspace} onChange={set("clickupWorkspace")} placeholder="Workspace ID" />
            <Field label="Space" src={cuSpace} value={form.clickupSpace} onChange={set("clickupSpace")}
                   placeholder="Space ID" disabled={!form.clickupWorkspace && cuWs.items.length > 0} />
            <Field label="Folder / List (optional)" src={cuProj} value={form.clickupProject} onChange={set("clickupProject")}
                   placeholder="Folder or list ID" disabled={!form.clickupSpace && cuSpace.items.length > 0} />
          </div>
        </div>

        {err && <div className="mt-4 text-sm text-red-400">{err}</div>}

        <div className="mt-6 flex justify-end gap-3">
          <button onClick={onClose} className="px-4 py-2 rounded-xl text-sm text-slate-300 hover:bg-white/5">Cancel</button>
          <button onClick={submit} disabled={saving}
                  className="px-4 py-2 rounded-xl text-sm font-semibold bg-indigo-500 hover:bg-indigo-600 text-white disabled:opacity-60 flex items-center gap-2">
            {saving && <Loader2 size={14} className="animate-spin" />} Save Mapping
          </button>
        </div>
      </div>
    </div>
  );
}
