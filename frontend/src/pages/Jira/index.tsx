import { useEffect, useMemo, useState } from "react";
import { motion } from "motion/react";
import { jiraProjects, jiraData } from "../../api/endpoints";
import { Card } from "../../components/ui/Card";
import { Skeleton } from "../../components/ui/Skeleton";
import { Tabs } from "../../components/ui/Tabs";
import { PieCard } from "../../components/charts/Pie";
import { BarsCard } from "../../components/charts/Bars";
import { DateRangeFilter } from "../../components/DateRangeFilter";
import { staggerList } from "../../animations";
import type { JiraData } from "./types";
import { GenerateReportButton } from "../../components/GenerateReportButton";

const SUB_TABS = [
  { key: "task",        label: "Task Progress" },
  { key: "sprint",      label: "Sprint" },
  { key: "timeliness",  label: "Timeliness" },
  { key: "productivity",label: "Productivity" },
  { key: "quality",     label: "Quality" },
  { key: "workload",    label: "Workload" },
  { key: "workflow",    label: "Workflow" },
  { key: "contribution",label: "Contribution" },
] as const;
type SubTab = typeof SUB_TABS[number]["key"];

export default function JiraPage() {
  const [projects, setProjects] = useState<{ key: string; name: string }[]>([]);
  const [project, setProject] = useState<string>("");
  const [dateRange, setDateRange] = useState({ start: "", end: "" });

  const [data, setData] = useState<JiraData | null>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [sub, setSub] = useState<SubTab>("task");

  // Compact copy of what is on screen, used to write the AI report
  const reportContext = useMemo(() => data ? {
    project,
    timeframe: dateRange,
    task_progress: data.task_progress,
    status_counts: data.status_counts,
    sprints: data.sprint_progress?.sprints,
    timeliness: data.timeliness,
    productivity: data.productivity,
    quality: data.quality,
    workload: {
      unassigned: data.workload?.unassigned,
      imbalance_score: data.workload?.imbalance_score,
      per_employee: Object.entries(data.workload?.per_employee || {}).map(([name, s]: [string, any]) => ({
        name, total: s.total, done: s.done?.length ?? 0, overdue: s.overdue, story_points: s.story_points,
      })),
    },
    workflow: { started: data.workflow?.started, in_review: data.workflow?.in_review, completed: data.workflow?.completed },
    project_contribution: data.project_contribution,
  } : undefined, [data, project, dateRange]);

  // Auto-load projects on mount
  useEffect(() => {
    const saved = JSON.parse(localStorage.getItem("tp_jira") || "{}");
    const email = saved.email || "__oauth__";
    const token = saved.token || "__oauth__";
    const domain = saved.domain || "__oauth__";

    jiraProjects({ jiraEmail: email, jiraToken: token, jiraDomain: domain }).then((r) => {
      if (r.ok) {
        setProjects(r.data.projects);
        if (r.data.projects.length > 0) setProject(r.data.projects[0].key);
      } else {
        setErr(r.error);
      }
    });
  }, []);

  const load = async () => {
    if (!project || !dateRange.start) return;
    setLoading(true); setErr(null);

    const saved = JSON.parse(localStorage.getItem("tp_jira") || "{}");

    const r = await jiraData({
      jiraEmail: saved.email || "__oauth__",
      jiraToken: saved.token || "__oauth__",
      jiraDomain: saved.domain || "__oauth__",
      project,
      start_date: dateRange.start,
      end_date: dateRange.end,
    });

    setLoading(false);
    if (!r.ok) setErr(r.error); else setData(r.data as JiraData);
  };

  return (
    <motion.section variants={staggerList} initial="initial" animate="animate">
      <header className="mb-6 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="text-2xl font-semibold tracking-tight">Jira Analytics</h2>
          <p className="text-sm text-slate-400">Select a project and timeframe to view real-time data.</p>
        </div>
        <div className="flex flex-wrap items-end gap-3 bg-navy-800/40 p-3 rounded-xl border border-navy-600">
          <div>
            <label className="mb-1 block text-[10px] uppercase text-slate-500">Project</label>
            <select className="input w-auto min-w-[200px] text-sm" value={project} onChange={(e) => setProject(e.target.value)}>
              {projects.map((p) => <option key={p.key} value={p.key}>{p.key} — {p.name}</option>)}
            </select>
          </div>
          <div>
            <label className="mb-1 block text-[10px] uppercase text-slate-500">Timeframe</label>
            <DateRangeFilter onChange={(start, end) => setDateRange({ start, end })} />
          </div>
          <button onClick={load} disabled={!project || loading} className="btn-primary h-[38px]">
            {loading ? "Loading..." : "Load Data"}
          </button>
          <GenerateReportButton page="jira" variant="outline" className="h-[38px]" context={reportContext} />
        </div>
      </header>

      {err && <div className="mb-4 rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-300">{err}</div>}

      {loading && <div className="grid gap-5 md:grid-cols-2 lg:grid-cols-4">{Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-28" />)}</div>}

      {data && (
        <>
          <Tabs tabs={SUB_TABS as any} active={sub} onChange={(k) => setSub(k as SubTab)} />
          <motion.div key={sub} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.2 }}>
            {sub === "task" && <TaskTab data={data} />}
            {sub === "sprint" && <SprintTab data={data} />}
            {sub === "timeliness" && <TimelinessTab data={data} />}
            {sub === "productivity" && <ProductivityTab data={data} />}
            {sub === "quality" && <QualityTab data={data} />}
            {sub === "workload" && <WorkloadTab data={data} />}
            {sub === "workflow" && <WorkflowTab data={data} />}
            {sub === "contribution" && <ContributionTab data={data} />}
          </motion.div>
        </>
      )}
    </motion.section>
  );
}

/* ---------------------------------- */
/* SUB-COMPONENTS FOR EACH TAB        */
/* ---------------------------------- */

function Stat({ label, value, tone = "slate" }: { label: string; value: string | number; tone?: string }) {
  const color = { emerald: "text-emerald-400", red: "text-red-400", amber: "text-amber-400", slate: "text-slate-200" }[tone] ?? "text-slate-200";
  return (
    <Card>
      <div className="text-xs uppercase tracking-widest text-slate-500">{label}</div>
      <div className={`mt-2 text-3xl font-semibold ${color}`}>{value}</div>
    </Card>
  );
}

function TaskTab({ data }: { data: JiraData }) {
  const completed = Object.entries(data.task_progress.completed_per_employee || {}).map(([name, value]) => ({ name, value }));
  return (
    <div className="grid gap-5">
      <div className="grid gap-5 md:grid-cols-4">
        <Stat label="Total Tasks" value={data.task_progress.total} />
        <Stat label="Completed" value={data.task_progress.completed} tone="emerald" />
        <Stat label="In Progress" value={data.task_progress.in_progress} tone="amber" />
        <Stat label="Completion Rate" value={`${data.task_progress.completion_pct}%`} tone="emerald" />
      </div>
      <div className="grid gap-5 lg:grid-cols-2">
        <Card title="Status Distribution"><PieCard data={data.status_counts || {}} color="#22c55e" /></Card>
        <Card title="Completed per Employee">
          {completed.length > 0 ? <BarsCard data={completed} xKey="name" yKey="value" name="Done" color="#22c55e" /> : <div className="py-12 text-center text-slate-500">No completed tasks</div>}
        </Card>
      </div>
    </div>
  );
}

function SprintTab({ data }: { data: JiraData }) {
  const b = data.sprint_progress?.burndown;
  const rows = b?.dates?.map((d, i) => ({ d, remaining: b.remaining[i] })) || [];
  return (
    <div className="grid gap-5">
      <Card title="Sprint Burndown">
        {rows.length > 0 ? <BarsCard data={rows} xKey="d" yKey="remaining" name="Remaining Tasks" color="#22c55e" /> : <div className="py-12 text-center text-slate-500">No burndown data available</div>}
      </Card>
      <Card title="Sprint Summary">
        {data.sprint_progress?.sprints?.length > 0 ? (
          <table className="w-full text-sm">
            <thead className="text-xs uppercase tracking-widest text-slate-500 border-b border-navy-600">
              <tr><th className="py-2 text-left">Sprint Name</th><th className="text-right">Committed</th>
                <th className="text-right">Completed</th><th className="text-right">Carryover</th>
                <th className="text-right">SP Planned</th><th className="text-right">SP Delivered</th>
                <th className="text-right">Completion</th></tr>
            </thead>
            <tbody className="divide-y divide-navy-600">
              {data.sprint_progress.sprints.map((s) => (
                <tr key={s.sprint} className="hover:bg-white/5">
                  <td className="py-3 font-medium">{s.sprint}</td>
                  <td className="text-right">{s.committed}</td>
                  <td className="text-right text-emerald-400">{s.completed}</td>
                  <td className="text-right text-amber-400">{s.carryover}</td>
                  <td className="text-right">{s.planned_sp}</td>
                  <td className="text-right">{s.delivered_sp}</td>
                  <td className="text-right">{s.completion_pct}%</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : <div className="py-12 text-center text-slate-500">No sprint data</div>}
      </Card>
    </div>
  );
}

function TimelinessTab({ data }: { data: JiraData }) {
  const t = data.timeliness;
  return (
    <div className="grid gap-5 md:grid-cols-3">
      <Stat label="On-time Tasks" value={t.on_time} tone="emerald" />
      <Stat label="Late Tasks" value={t.late} tone="red" />
      <Stat label="Overdue Open" value={t.overdue_open} tone="red" />
      <Stat label="Upcoming Deadlines (7d)" value={t.upcoming_deadlines} tone="amber" />
      <Stat label="Avg Completion (days)" value={t.avg_completion_days} />
      <Stat label="Due Date Compliance" value={`${t.compliance_rate}%`} tone="emerald" />
    </div>
  );
}

function ProductivityTab({ data }: { data: JiraData }) {
  const p = data.productivity;
  const weeks = Object.entries(p.work_per_week || {}).map(([w, v]) => ({ w, v }));
  return (
    <div className="grid gap-5">
      <div className="grid gap-5 md:grid-cols-4">
        <Stat label="SP Assigned" value={p.sp_assigned} />
        <Stat label="SP Completed" value={p.sp_completed} tone="emerald" />
        <Stat label="Bugs Resolved" value={p.bugs_resolved} tone="emerald" />
        <Stat label="Features Delivered" value={p.features_delivered} />
      </div>
      <Card title="Work Completed per Week">
        {weeks.length > 0 ? <BarsCard data={weeks} xKey="w" yKey="v" name="Tasks Resolved" color="#3b82f6" /> : <div className="py-12 text-center text-slate-500">No weekly data</div>}
      </Card>
    </div>
  );
}

function QualityTab({ data }: { data: JiraData }) {
  const q = data.quality;
  return (
    <div className="grid gap-5 md:grid-cols-3">
      <Stat label="Blocked Tasks" value={q.blocked} tone="red" />
      <Stat label="Open Bugs" value={q.open_bugs} tone="red" />
      <Stat label="High Priority Issues" value={q.high_priority} tone="amber" />
      <Stat label="Waiting Review" value={q.waiting_review} tone="amber" />
      <Stat label="Avg Bug Resolution (days)" value={q.avg_bug_resolution_days} />
    </div>
  );
}

function WorkloadTab({ data }: { data: JiraData }) {
  const rows = Object.entries(data.workload.per_employee || {}).map(([name, s]) => ({
    name, total: s.total, done: s.done.length, overdue: s.overdue, sp: s.story_points,
  }));
  return (
    <div className="grid gap-5">
      <div className="grid gap-5 md:grid-cols-3">
        <Stat label="Unassigned Tasks" value={data.workload.unassigned} tone="amber" />
        <Stat label="Imbalance Score" value={data.workload.imbalance_score} />
        <Stat label="Active Employees" value={rows.length} />
      </div>
      <Card title="Per-employee Workload">
        <div className="overflow-auto max-h-[400px]">
          <table className="w-full text-sm">
            <thead className="text-xs uppercase tracking-widest text-slate-500 sticky top-0 bg-navy-800">
              <tr><th className="py-2 text-left">Employee</th><th className="text-right">Total Assigned</th>
                <th className="text-right">Completed</th><th className="text-right">Overdue</th><th className="text-right">Story Points</th></tr>
            </thead>
            <tbody className="divide-y divide-navy-600">
              {rows.map((r) => (
                <tr key={r.name} className="hover:bg-white/5">
                  <td className="py-2 font-medium">{r.name}</td>
                  <td className="text-right">{r.total}</td>
                  <td className="text-right text-emerald-400">{r.done}</td>
                  <td className="text-right text-red-400">{r.overdue}</td>
                  <td className="text-right">{r.sp}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}

function WorkflowTab({ data }: { data: JiraData }) {
  const w = data.workflow;
  const updates = Object.entries(w.update_frequency || {}).map(([d, v]) => ({ d, v }));
  return (
    <div className="grid gap-5">
      <div className="grid gap-5 md:grid-cols-3">
        <Stat label="Tasks Started" value={w.started} />
        <Stat label="In Review" value={w.in_review} tone="amber" />
        <Stat label="Completed" value={w.completed} tone="emerald" />
      </div>
      <Card title="Update Frequency">
        {updates.length > 0 ? <BarsCard data={updates} xKey="d" yKey="v" name="Updates" color="#22d3ee" /> : <div className="py-12 text-center text-slate-500">No update data</div>}
      </Card>
    </div>
  );
}

function ContributionTab({ data }: { data: JiraData }) {
  const projEntries = Object.entries(data.project_contribution || {});
  return (
    <div className="grid gap-5">
      {projEntries.length === 0 && <div className="py-12 text-center text-slate-500">No project data</div>}
      {projEntries.map(([proj, people]) => (
        <Card key={proj} title={proj}>
          <table className="w-full text-sm">
            <thead className="text-xs uppercase tracking-widest text-slate-500 border-b border-navy-600">
              <tr><th className="py-2 text-left">Person</th><th className="text-right">Tasks Assigned</th>
                <th className="text-right">Tasks Done</th><th className="text-right">Story Points</th></tr>
            </thead>
            <tbody className="divide-y divide-navy-600">
              {Object.entries(people).map(([name, s]) => (
                <tr key={name} className="hover:bg-white/5">
                  <td className="py-2">{name}</td>
                  <td className="text-right">{s.tasks}</td>
                  <td className="text-right text-emerald-400">{s.done}</td>
                  <td className="text-right">{s.sp}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      ))}
    </div>
  );
}