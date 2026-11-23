import { useState, useEffect, useMemo } from "react";
import { motion } from "motion/react";
import { Sparkles, RefreshCw, Layers, CheckCircle2, AlertTriangle, TrendingUp, ListTodo, ChevronDown, Info } from "lucide-react";
import {
  PieChart, Pie, Cell, BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid, Legend
} from "recharts";
import {
  clickupData, teamInsights,
  getClickUpWorkspaces, getClickUpSpaces, getClickUpProjects
} from "../../api/endpoints";
import { Card } from "../../components/ui/Card";
import { Skeleton } from "../../components/ui/Skeleton";
import { GenerateReportButton } from "../../components/GenerateReportButton";

const COLORS = ["#3b82f6", "#10b981", "#f59e0b", "#ef4444", "#8b5cf6"];

export default function ClickUpPage() {
  const [workspaces, setWorkspaces] = useState<{ id: string; name: string }[]>([]);
  const [spaces, setSpaces] = useState<{ id: string; name: string }[]>([]);
  const [projects, setProjects] = useState<{ id: string; name: string; folder: string }[]>([]);

  const [workspace, setWorkspace] = useState("");
  const [space, setSpace] = useState("");
  const [project, setProject] = useState("");

  const [datePreset, setDatePreset] = useState("30");
  const [customStart, setCustomStart] = useState("");
  const [customEnd, setCustomEnd] = useState("");

  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const [aiLoading, setAiLoading] = useState(false);
  const [aiSummary, setAiSummary] = useState<string | null>(null);

  // 1. Fetch Workspaces
  useEffect(() => {
    const saved = JSON.parse(localStorage.getItem("tp_cu") || "{}");
    getClickUpWorkspaces(saved.token || "__oauth__").then(r => {
      if (r.ok) {
        setWorkspaces(r.data.workspaces);
        if (r.data.workspaces.length > 0) setWorkspace(r.data.workspaces[0].id);
      } else setErr(r.error);
    });
  }, []);

  // 2. Fetch Spaces when Workspace changes
  useEffect(() => {
    if (!workspace) return;
    const saved = JSON.parse(localStorage.getItem("tp_cu") || "{}");
    setSpaces([]); setSpace(""); setProjects([]); setProject(""); setData(null);

    getClickUpSpaces(saved.token || "__oauth__", workspace).then(r => {
      if (r.ok) {
        setSpaces(r.data.spaces);
        if (r.data.spaces.length > 0) setSpace(r.data.spaces[0].id);
      } else setErr(r.error);
    });
  }, [workspace]);

  // 3. Fetch Projects when Space changes
  useEffect(() => {
    if (!space) return;
    const saved = JSON.parse(localStorage.getItem("tp_cu") || "{}");
    setProjects([]); setProject(""); setData(null);

    getClickUpProjects(saved.token || "__oauth__", space).then(r => {
      if (r.ok) {
        setProjects(r.data.projects);
        if (r.data.projects.length > 0) setProject(r.data.projects[0].id);
      } else setErr(r.error);
    });
  }, [space]);

  // 4. Load data on load / filter change
  useEffect(() => {
    if (!space) return;
    load();
  }, [project, space, datePreset]);

  const getDays = () => {
    if (datePreset === "7") return 7;
    if (datePreset === "30") return 30;
    if (datePreset === "90") return 90;
    if (datePreset === "all") return 0;
    return 30;
  };

  const load = async () => {
    setLoading(true); setErr(null); setData(null); setAiSummary(null);
    try {
      const saved = JSON.parse(localStorage.getItem("tp_cu") || "{}");
      const r = await clickupData({
        clickupToken: saved.token || "__oauth__",
        workspace,
        space,
        project,
        days: getDays(),
        start_date: datePreset === "custom" ? customStart : undefined,
        end_date: datePreset === "custom" ? customEnd : undefined,
        force: true,
      });

      if (!r.ok) {
        setErr(r.error);
      } else {
        const members = Array.isArray(r.data?.members) ? r.data.members : (Array.isArray(r.data) ? r.data : []);
        if (members.length === 0) {
          setErr("This ClickUp project has no tasks visible to this token. Try a different Project.");
        }
        setData({ members });
      }
    } catch (e: any) {
      setErr(e.message || "Failed to load ClickUp data.");
    } finally {
      setLoading(false);
    }
  };

  const generateAISummary = async () => {
    if (!data) return;
    setAiLoading(true);
    const promptData = { clickupData: data, focus: "Summarize the ClickUp task progress." };
    const r = await teamInsights({ llmApiKey: localStorage.getItem("tp_llm_key"), ...promptData });
    setAiLoading(false);
    if (r.ok) setAiSummary(r.data.report);
    else alert(r.error);
  };

  const members = (data?.members || []).filter((m: any) => m.id !== "unassigned" && m.name);

  const totals = useMemo(() => {
    return members.reduce((acc: any, m: any) => ({
      created: acc.created + (m.created || 0),
      completed: acc.completed + (m.completed || 0),
      open: acc.open + (m.open_now || 0),
      overdue: acc.overdue + (m.overdue_now || 0),
      blocked: acc.blocked + (m.blocked_now || 0),
    }), { created: 0, completed: 0, open: 0, overdue: 0, blocked: 0 });
  }, [members]);

  const completionRate = totals.created > 0 ? Math.round((totals.completed / totals.created) * 100) : 0;

  const pieData = [
    { name: "Completed", value: totals.completed },
    { name: "Open", value: totals.open },
    { name: "Overdue", value: totals.overdue },
    { name: "Blocked", value: totals.blocked },
  ].filter(d => d.value > 0);

  const workloadData = members.slice(0, 10).map((m: any) => ({
    name: m.name.split(" ")[0],
    open: m.open_now || 0,
    completed: m.completed || 0,
  }));

  // Compact copy of what is on screen, used to write the AI report
  const reportContext = data && members.length > 0 ? {
    workspace: workspaces.find(w => w.id === workspace)?.name,
    space: spaces.find(s => s.id === space)?.name,
    project: projects.find(p => p.id === project)?.name,
    timeframe: datePreset === "custom" ? { start: customStart, end: customEnd } : datePreset === "all" ? "all time" : `last ${datePreset} days`,
    totals: { ...totals, completion_rate_pct: completionRate },
    members: members.slice(0, 40).map((m: any) => ({
      name: m.name, created: m.created || 0, completed: m.completed || 0, open: m.open_now || 0,
      overdue: m.overdue_now || 0, blocked: m.blocked_now || 0, completion_rate_pct: Math.round(m.completion_rate || 0),
    })),
  } : undefined;

  return (
    <motion.section initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} className="pb-10">
      <header className="mb-6 border-b border-navy-600 pb-4">
        <div className="flex flex-wrap items-center justify-between gap-4 mb-6">
          <div>
            <div className="text-xs text-slate-400 mb-1">
              {workspaces.find(w => w.id === workspace)?.name || "Workspace"} / {spaces.find(s => s.id === space)?.name || "Space"}
            </div>
            <h2 className="text-2xl font-semibold tracking-tight text-slate-100">ClickUp Analytics</h2>
          </div>
          <div className="flex items-center gap-3">
            <GenerateReportButton page="clickup" variant="outline" context={reportContext} />
            <button onClick={generateAISummary} disabled={!data || aiLoading} className="bg-indigo-500 hover:bg-indigo-600 text-white font-semibold px-4 py-2 rounded-xl flex items-center gap-2 transition-colors disabled:opacity-50">
              <Sparkles size={16} /> AI Summary
            </button>
            <button onClick={load} disabled={loading || !space} className="bg-purple-500 hover:bg-purple-600 text-white font-semibold px-4 py-2 rounded-xl flex items-center gap-2 transition-colors">
              <RefreshCw size={16} className={loading ? "animate-spin" : ""} /> Refresh
            </button>
          </div>
        </div>

        <div className="flex flex-wrap items-end gap-4">
          <div className="flex flex-col">
            <label className="text-[10px] text-slate-500 mb-1 font-semibold uppercase">Workspace</label>
            <div className="relative">
              <select className="bg-navy-800 border border-navy-600 text-slate-200 text-sm rounded-lg pl-3 pr-8 py-1.5 appearance-none focus:outline-none min-w-[160px]" value={workspace} onChange={(e) => setWorkspace(e.target.value)}>
                {workspaces.length === 0 && <option value="">Loading…</option>}
                {workspaces.map(w => <option key={w.id} value={w.id}>{w.name}</option>)}
              </select>
              <ChevronDown size={14} className="absolute right-2.5 top-2 text-slate-500 pointer-events-none" />
            </div>
          </div>

          <div className="flex flex-col">
            <label className="text-[10px] text-slate-500 mb-1 font-semibold uppercase">Space</label>
            <div className="relative">
              <select className="bg-navy-800 border border-navy-600 text-slate-200 text-sm rounded-lg pl-3 pr-8 py-1.5 appearance-none focus:outline-none min-w-[160px]" value={space} onChange={(e) => setSpace(e.target.value)} disabled={!workspace}>
                {spaces.length === 0 && <option value="">Choose space…</option>}
                {spaces.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}
              </select>
              <ChevronDown size={14} className="absolute right-2.5 top-2 text-slate-500 pointer-events-none" />
            </div>
          </div>

          <div className="flex flex-col">
            <label className="text-[10px] text-slate-500 mb-1 font-semibold uppercase">Project (List)</label>
            <div className="relative">
              <select className="bg-navy-800 border border-navy-600 text-slate-200 text-sm rounded-lg pl-3 pr-8 py-1.5 appearance-none focus:outline-none min-w-[220px]" value={project} onChange={(e) => setProject(e.target.value)} disabled={!space}>
                {projects.length === 0 && <option value="">No lists found</option>}
                {projects.map(p => <option key={p.id} value={p.id}>{p.folder ? `${p.folder} / ` : ""}{p.name}</option>)}
              </select>
              <ChevronDown size={14} className="absolute right-2.5 top-2 text-slate-500 pointer-events-none" />
            </div>
          </div>

          <div className="flex flex-col">
            <label className="text-[10px] text-slate-500 mb-1 font-semibold uppercase">Activity window</label>
            <div className="relative">
              <select className="bg-navy-800 border border-navy-600 text-slate-200 text-sm rounded-lg pl-3 pr-8 py-1.5 appearance-none focus:outline-none min-w-[140px]" value={datePreset} onChange={(e) => setDatePreset(e.target.value)}>
                <option value="7">Last 7 Days</option>
                <option value="30">Last 30 Days</option>
                <option value="90">Last 90 Days</option>
                <option value="all">All Time</option>
                <option value="custom">Custom Range</option>
              </select>
              <ChevronDown size={14} className="absolute right-2.5 top-2 text-slate-500 pointer-events-none" />
            </div>
          </div>

          {datePreset === "custom" && (
            <div className="flex gap-2 items-center">
              <div className="flex flex-col">
                <label className="text-[10px] text-slate-500 mb-1 font-semibold uppercase">Start</label>
                <input type="date" className="bg-navy-800 border border-navy-600 text-slate-200 text-sm rounded-lg px-3 py-1.5 focus:outline-none" value={customStart} onChange={(e) => setCustomStart(e.target.value)} />
              </div>
              <div className="flex flex-col">
                <label className="text-[10px] text-slate-500 mb-1 font-semibold uppercase">End</label>
                <input type="date" className="bg-navy-800 border border-navy-600 text-slate-200 text-sm rounded-lg px-3 py-1.5 focus:outline-none" value={customEnd} onChange={(e) => setCustomEnd(e.target.value)} />
              </div>
            </div>
          )}
        </div>
      </header>

      {err && (
        <div className="mb-4 flex items-start gap-3 rounded-xl border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-sm text-amber-300">
          <Info size={18} className="shrink-0 mt-0.5" />
          <p>{err}</p>
        </div>
      )}

      {loading && <div className="grid gap-5 md:grid-cols-4">{Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-28" />)}</div>}

      {!data && !loading && !err && (
        <div className="border-2 border-dashed border-navy-600 rounded-2xl py-24 text-center">
          <Layers size={48} className="text-indigo-400 mb-4 mx-auto opacity-50" />
          <h3 className="text-xl font-semibold text-slate-200 mb-2">Choose a project to load your dashboard</h3>
          <p className="text-sm text-slate-500">Pick a Workspace, Space and Project above.</p>
        </div>
      )}

      {data && members.length > 0 && (
        <div className="grid gap-5">
          <div className="grid gap-4 md:grid-cols-4">
            <Card>
              <div className="flex justify-between items-start">
                <div><div className="text-xs text-slate-500 uppercase">Total Tasks</div><div className="text-3xl font-semibold mt-1">{totals.created}</div></div>
                <div className="p-2 bg-blue-500/10 text-blue-400 rounded-xl"><ListTodo size={20} /></div>
              </div>
            </Card>
            <Card>
              <div className="flex justify-between items-start">
                <div><div className="text-xs text-slate-500 uppercase">Completed</div><div className="text-3xl font-semibold text-emerald-400 mt-1">{totals.completed}</div></div>
                <div className="p-2 bg-emerald-500/10 text-emerald-400 rounded-xl"><CheckCircle2 size={20} /></div>
              </div>
            </Card>
            <Card>
              <div className="flex justify-between items-start">
                <div><div className="text-xs text-slate-500 uppercase">Overdue</div><div className="text-3xl font-semibold text-red-400 mt-1">{totals.overdue}</div></div>
                <div className="p-2 bg-red-500/10 text-red-400 rounded-xl"><AlertTriangle size={20} /></div>
              </div>
            </Card>
            <Card>
              <div className="flex justify-between items-start">
                <div><div className="text-xs text-slate-500 uppercase">Completion Rate</div><div className="text-3xl font-semibold text-accent-400 mt-1">{completionRate}%</div></div>
                <div className="p-2 bg-accent-500/10 text-accent-400 rounded-xl"><TrendingUp size={20} /></div>
              </div>
            </Card>
          </div>

          <div className="grid gap-5 lg:grid-cols-3">
            <Card title="Task Status Distribution">
              <div className="h-64">
                <ResponsiveContainer>
                  <PieChart>
                    <Pie data={pieData} dataKey="value" nameKey="name" innerRadius={55} outerRadius={80} paddingAngle={2}>
                      {pieData.map((_, i) => <Cell key={i} fill={COLORS[i % COLORS.length]} />)}
                    </Pie>
                    <Tooltip contentStyle={{ backgroundColor: "#0f172a", border: "1px solid #1b2740", borderRadius: 8, color: "#fff" }} itemStyle={{ color: "#fff" }} />
                    <Legend wrapperStyle={{ fontSize: 12 }} />
                  </PieChart>
                </ResponsiveContainer>
              </div>
            </Card>

            <Card title="Team Workload" className="lg:col-span-2">
              <div className="h-64">
                <ResponsiveContainer>
                  <BarChart data={workloadData} margin={{ top: 10, right: 10, left: -20, bottom: 0 }}>
                    <CartesianGrid stroke="#1b2740" strokeDasharray="3 3" vertical={false} />
                    <XAxis dataKey="name" stroke="#64748b" fontSize={12} tickLine={false} />
                    <YAxis stroke="#64748b" fontSize={12} tickLine={false} />
                    <Tooltip contentStyle={{ backgroundColor: "#0f172a", border: "1px solid #1b2740", borderRadius: 8, color: "#fff" }} itemStyle={{ color: "#fff" }} cursor={{ fill: '#1b2740' }} />
                    <Legend wrapperStyle={{ fontSize: 12 }} />
                    <Bar dataKey="completed" name="Completed" fill="#10b981" radius={[4, 4, 0, 0]} />
                    <Bar dataKey="open" name="Open" fill="#3b82f6" radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </Card>
          </div>

          <Card title="Detailed Team Metrics">
            <div className="overflow-auto max-h-[500px]">
              <table className="w-full text-sm">
                <thead className="bg-navy-900 text-slate-400 text-xs uppercase sticky top-0">
                  <tr>
                    <th className="px-4 py-3 text-left">Team Member</th>
                    <th className="px-4 py-3 text-right">Created</th>
                    <th className="px-4 py-3 text-right">Completed</th>
                    <th className="px-4 py-3 text-right">Open</th>
                    <th className="px-4 py-3 text-right">Overdue</th>
                    <th className="px-4 py-3 text-right">Blocked</th>
                    <th className="px-4 py-3 text-right">Completion %</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-navy-600">
                  {members.map((m: any) => (
                    <tr key={m.id ?? m.name} className="hover:bg-white/5">
                      <td className="px-4 py-3 font-medium text-slate-200 flex items-center gap-2">
                         <div className="w-6 h-6 rounded-full bg-navy-700 flex items-center justify-center text-[10px] text-slate-300">
                           {m.name.charAt(0)}
                         </div>
                         {m.name}
                      </td>
                      <td className="px-4 py-3 text-right text-slate-300">{m.created || 0}</td>
                      <td className="px-4 py-3 text-right font-semibold text-emerald-400">{m.completed || 0}</td>
                      <td className="px-4 py-3 text-right text-blue-400">{m.open_now || 0}</td>
                      <td className="px-4 py-3 text-right text-red-400">{m.overdue_now || 0}</td>
                      <td className="px-4 py-3 text-right text-amber-400">{m.blocked_now || 0}</td>
                      <td className="px-4 py-3 text-right">
                         <span className={`px-2 py-1 rounded-full text-[10px] font-semibold ${m.completion_rate > 70 ? "bg-emerald-500/10 text-emerald-400" : m.completion_rate > 40 ? "bg-amber-500/10 text-amber-400" : "bg-red-500/10 text-red-400"}`}>
                           {m.completion_rate ? Math.round(m.completion_rate) : 0}%
                         </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        </div>
      )}
    </motion.section>
  );
}