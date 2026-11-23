import { useEffect, useState } from "react";
import { motion } from "motion/react";
import { RefreshCw, Plus, Trash2, Zap } from "lucide-react";
import { overviewRefresh } from "../../api/endpoints";
import { listMappings, deleteMapping, Mapping } from "../../api/mappings";
import { Card } from "../../components/ui/Card";
import { DateRangeFilter } from "../../components/DateRangeFilter";
import { Skeleton } from "../../components/ui/Skeleton";
import { AddMappingModal } from "./AddMappingModal";
import { GenerateReportButton } from "../../components/GenerateReportButton";

export default function UnifiedPage() {
  const [mappings, setMappings] = useState<Mapping[]>([]);
  const [mappingsLoading, setMappingsLoading] = useState(true);
  const [selectedProject, setSelectedProject] = useState("");   // mapping name
  const [dateRange, setDateRange] = useState({ start: "", end: "" });
  const [loading, setLoading] = useState(false);
  const [data, setData] = useState<any>(null);
  const [showAdd, setShowAdd] = useState(false);

  // Saved mappings now come from the database instead of a hardcoded array.
  const loadMappings = async () => {
    setMappingsLoading(true);
    const r = await listMappings();
    setMappingsLoading(false);
    if (r.ok) {
      setMappings(r.data.mappings);
      // drop the selection if that mapping no longer exists
      setSelectedProject(sel => (r.data.mappings.some(m => m.name === sel) ? sel : ""));
    } else {
      alert(r.error);
    }
  };

  useEffect(() => { loadMappings(); }, []);

  const loadMerged = async () => {
    const mapping = mappings.find(m => m.name === selectedProject);
    if (!mapping) return;
    setLoading(true);
    setData(null);

    // Days from the chosen range when we have one, otherwise the default 30.
    const days = dateRange.start && dateRange.end
      ? Math.max(1, Math.round((+new Date(dateRange.end) - +new Date(dateRange.start)) / 86400000) + 1)
      : 30;

    const r = await overviewRefresh({
      days,
      mappings: [mapping],
      // OAuth markers: the backend swaps them for the stored tokens.
      jiraToken: "__oauth__", ghToken: "__oauth__", slackToken: "__oauth__", clickupToken: "__oauth__",
      jiraEmail: "__oauth__", jiraDomain: "__oauth__",
    });

    setLoading(false);
    if (r.ok) setData({ saved: r.data.saved_rows });
    else alert(r.error);
  };

  const removeSelected = async () => {
    const mapping = mappings.find(m => m.name === selectedProject);
    if (!mapping?.id) return;
    if (!confirm(`Delete mapping "${mapping.name}"? Saved snapshots are not affected.`)) return;
    const r = await deleteMapping(mapping.id);
    if (!r.ok) return alert(r.error);
    setData(null);
    loadMappings();
  };

  return (
    <motion.section initial={{ opacity: 0 }} animate={{ opacity: 1 }}>
      <header className="mb-6 flex items-center justify-between">
        <div>
          <h2 className="text-2xl font-semibold tracking-tight">Team Pulse · Unified Project View</h2>
        </div>
        <div className="flex items-center gap-2">
          <GenerateReportButton page="unified" />
          <button onClick={loadMappings}
                  className="flex items-center gap-2 bg-indigo-500 hover:bg-indigo-600 text-white font-semibold px-4 py-2 rounded-xl transition-colors">
            <RefreshCw size={16} className={mappingsLoading ? "animate-spin" : ""} /> Refresh
          </button>
        </div>
      </header>

      {/* Purple Gradient Header Bar */}
      <div className="bg-gradient-to-r from-indigo-600 to-purple-600 rounded-2xl p-6 text-white mb-6 shadow-lg shadow-indigo-500/20">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h3 className="text-xl font-bold flex items-center gap-2"><Zap size={20} /> Unified Project View</h3>
            <p className="text-indigo-100 text-sm mt-1">One project. One team. Jira + GitHub + Slack merged per member.</p>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <select
              className="bg-white/10 border border-white/20 text-white rounded-xl px-4 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-white/50"
              value={selectedProject}
              onChange={e => { setSelectedProject(e.target.value); setData(null); }}
            >
              <option value="" className="text-black">
                {mappingsLoading ? "Loading…" : mappings.length ? "-- Select a mapped project --" : "-- No mappings yet --"}
              </option>
              {mappings.map(m => <option key={m.id} value={m.name} className="text-black">{m.name}</option>)}
            </select>

            <button onClick={loadMerged} disabled={!selectedProject || loading}
                    className="bg-white/20 hover:bg-white/30 disabled:opacity-50 disabled:cursor-not-allowed text-white font-semibold px-4 py-2 rounded-xl flex items-center gap-2 transition-colors">
              <Zap size={16} /> Load Merged Data
            </button>

            <button onClick={() => setShowAdd(true)}
                    className="bg-white text-indigo-600 font-semibold px-4 py-2 rounded-xl flex items-center gap-2 transition-colors hover:bg-indigo-50">
              <Plus size={16} /> Add Mapping
            </button>

            <button onClick={removeSelected} disabled={!selectedProject} title="Delete selected mapping"
                    className="bg-red-500 hover:bg-red-600 disabled:opacity-40 disabled:cursor-not-allowed text-white p-2 rounded-xl transition-colors">
              <Trash2 size={18} />
            </button>
          </div>
        </div>

        <div className="mt-4 flex items-center gap-4 text-sm text-indigo-100">
          <span className="font-medium">Date Range:</span>
          <DateRangeFilter onChange={(start, end) => setDateRange({ start, end })} />
        </div>
      </div>

      {loading && <div className="grid gap-5 md:grid-cols-2"><Skeleton className="h-64" /><Skeleton className="h-64" /></div>}

      {!loading && !data && (
        <div className="py-20 text-center text-slate-500">
          {mappings.length || mappingsLoading
            ? "Select a mapped project above to load the unified dashboard."
            : "No project mappings yet. Click “Add Mapping” to link a project across Jira, GitHub, Slack and ClickUp."}
        </div>
      )}

      {data && (
        <Card>
          <div className="text-center py-10">
            <h3 className="text-lg font-semibold text-emerald-400 mb-2">Data Merged Successfully!</h3>
            <p className="text-slate-400 text-sm">Saved {data.saved} rows from Jira, GitHub, Slack and ClickUp into the unified database.</p>
            <p className="text-slate-500 text-xs mt-4">To see the merged results, go to the "Overview" tab and select "All Time".</p>
          </div>
        </Card>
      )}

      {showAdd && (
        <AddMappingModal
          onClose={() => setShowAdd(false)}
          onSaved={m => { setShowAdd(false); loadMappings().then(() => setSelectedProject(m.name)); }}
        />
      )}
    </motion.section>
  );
}
