import { useEffect, useMemo, useState } from "react";
import { motion } from "motion/react";
import {
  AreaChart, Area, BarChart, Bar, PieChart, Pie, Cell,
  XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid, Legend
} from "recharts";
import { Users, Trophy, CheckCircle2, AlertTriangle } from "lucide-react";
import { overviewData, overviewRefresh } from "../../api/endpoints";
import { Card } from "../../components/ui/Card";
import { Skeleton } from "../../components/ui/Skeleton";
import { useCounter } from "../../hooks/useCounter";
import { GenerateReportButton } from "../../components/GenerateReportButton";
import { useChartTheme } from "../../appearance/ThemeContext";
import type { TeamOverview, Platform } from "./types";

const COLORS = ["#3b82f6", "#10b981", "#ec4899", "#8b5cf6", "#f59e0b"];

const PLATFORM_META: Record<Platform, { label: string; color: string }> = {
  jira:    { label: "Jira",    color: "#3b82f6" },
  github:  { label: "GitHub",  color: "#10b981" },
  slack:   { label: "Slack",   color: "#ec4899" },
  clickup: { label: "ClickUp", color: "#8b5cf6" },
};

export default function OverviewPage() {
  const [days, setDays] = useState<number>(30);
  const [data, setData] = useState<TeamOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const ct = useChartTheme(); // theme-aware chart colours

  const load = async () => {
    setLoading(true); setErr(null);
    const r = await overviewData({ days });
    if (!r.ok) setErr(r.error); else setData(r.data as TeamOverview);
    setLoading(false);
  };

  useEffect(() => { load(); }, [days]);

  const onSnapshot = async () => {
    setRefreshing(true);
    const r = await overviewRefresh({ days, mappings: [] });
    setRefreshing(false);
    if (!r.ok) { setErr(r.error); return; }
    await load();
  };

  if (loading) {
    return <div className="grid gap-5 md:grid-cols-4">{Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-28" />)}</div>;
  }

  if (!data?.has_data) {
    return (
      <Card>
        <div className="py-16 text-center text-sm text-slate-400">
          No snapshots yet. Connect a platform and click <b>Snapshot Now</b>.
        </div>
      </Card>
    );
  }

  // Format data for charts
  const trendData = data.trend?.labels?.map((l, i) => ({
    date: l.slice(5), risk: data.trend.risk[i], throughput: data.trend.throughput[i]
  })) || [];

  const weeklyData = data.weekly?.labels?.map((l, i) => ({
    week: l.slice(5), tasks: data.weekly.tasks_done[i], commits: data.weekly.commits[i], messages: data.weekly.messages[i]
  })) || [];

  const contributionData = Object.entries(data.platform_contribution || {}).map(([name, value]) => ({ name, value }));

  const employeeTypes = [
    { name: "High Performer", value: data.totals.high_performers },
    { name: "On Track", value: data.totals.on_track },
    { name: "At Risk", value: data.totals.at_risk },
    { name: "Activity Only", value: data.totals.activity_only },
  ].filter(d => d.value > 0);

  // Compact copy of what is on screen, used to write the AI report
  const pick = (o: any, keys: string[]) => Object.fromEntries(keys.filter((k) => o?.[k] !== undefined).map((k) => [k, o[k]]));
  const reportContext = {
    range: data.range,
    window: days === 0 ? "all time" : `last ${days} days`,
    totals: data.totals,
    platform_contribution: data.platform_contribution,
    platforms: Object.fromEntries((["jira", "github", "slack", "clickup"] as Platform[]).map((p) => {
      const b = data.platforms[p];
      return [p, b?.has_data
        ? { primary_metric: b.primary, totals: b.totals, top_contributors: b.people.slice(0, 5).map((x) => ({ name: x.name, ...x.metrics })) }
        : { has_data: false }];
    })),
    weekly: data.weekly,
    average_risk_and_throughput: trendData.slice(-14),
    employees: ((data as any).employees || []).slice(0, 30)
      .map((e: any) => pick(e, ["name", "label", "risk", "platforms", "jira_done", "clickup_done", "commits", "messages"])),
  };

  return (
    <motion.section initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }}>
      <header className="mb-6 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-2xl font-semibold tracking-tight">Team Overview</h2>
          {data?.range && (
            <p className="mt-1 text-sm text-slate-400">
              {data.range.start} → {data.range.end} · {data.window_days} day window
            </p>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {[7, 14, 30, 90, 0].map((d) => (
            <button key={d} onClick={() => setDays(d)}
              className={`rounded-xl px-3 py-1.5 text-xs font-semibold ${days === d ? "bg-accent-500 text-white" : "bg-navy-700 text-slate-300 hover:bg-navy-600"}`}>
              {d === 0 ? "All Time" : `${d}d`}
            </button>
          ))}
          <GenerateReportButton page="overview" variant="outline" className="ml-2" context={reportContext} />
          <button onClick={onSnapshot} disabled={refreshing} className="btn-primary disabled:opacity-50">
            {refreshing ? "Snapshotting…" : "Refresh"}
          </button>
        </div>
      </header>

      {err && <div className="mb-4 rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-300">{err}</div>}

      {/* KPI Cards */}
      <div className="grid grid-cols-2 gap-5 md:grid-cols-4 mb-6">
        <Kpi label="Total Employees" value={data.totals.employees} icon={Users} tone="blue" />
        <Kpi label="High Performers" value={data.totals.high_performers} icon={Trophy} tone="emerald" />
        <Kpi label="On Track" value={data.totals.on_track} icon={CheckCircle2} tone="indigo" />
        <Kpi label="At Risk" value={data.totals.at_risk} icon={AlertTriangle} tone="red" />
      </div>

      {/* Platform Progress Cards */}
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4 mb-6">
        {(["jira", "github", "slack", "clickup"] as Platform[]).map(p => {
          const block = data.platforms[p];
          if (!block.has_data) return (
            <Card key={p}>
              <div className="text-sm font-semibold text-slate-200">{PLATFORM_META[p].label}</div>
              <div className="py-8 text-center text-xs text-slate-500">No data available</div>
            </Card>
          );

          const topPeople = block.people.slice(0, 3);
          const maxVal = Math.max(...topPeople.map(pp => pp.metrics[block.primary] || 1), 1);

          return (
            <Card key={p}>
              <div className="flex items-center justify-between mb-4">
                <div className="flex items-center gap-2">
                  <div className={`w-6 h-6 rounded-md flex items-center justify-center text-white`} style={{ background: PLATFORM_META[p].color }}>
                    {PLATFORM_META[p].label[0]}
                  </div>
                  <span className="font-semibold text-slate-100">{PLATFORM_META[p].label}</span>
                </div>
                <span className="text-[10px] uppercase text-slate-500 bg-navy-900 px-2 py-1 rounded">Latest Snapshot</span>
              </div>

              <div className="mb-4">
                <div className="text-3xl font-bold text-slate-100">{block.totals[block.primary] || 0}</div>
                <div className="text-xs text-slate-500 capitalize">{block.primary.replace(/_/g, " ")}</div>
              </div>

              <div className="grid grid-cols-2 gap-2 mb-4">
                {block.fields.filter(f => f !== block.primary).slice(0, 4).map(f => (
                  <div key={f} className="bg-navy-900/50 rounded-lg p-2">
                    <div className="text-[10px] uppercase text-slate-500 truncate">{f.replace(/_/g, " ")}</div>
                    <div className="text-sm font-semibold text-slate-200">{block.totals[f] || 0}</div>
                  </div>
                ))}
              </div>

              <div>
                <div className="text-[10px] uppercase text-slate-500 mb-2">Top Contributors</div>
                <div className="space-y-2">
                  {topPeople.map(person => (
                    <div key={person.name} className="flex items-center gap-2 text-xs">
                      <div className="w-5 h-5 rounded-full bg-navy-700 text-[9px] flex items-center justify-center text-slate-300">
                        {person.name.slice(0, 2).toUpperCase()}
                      </div>
                      <div className="flex-1 truncate text-slate-300">{person.name}</div>
                      <div className="font-medium text-slate-200">{person.metrics[block.primary] || 0}</div>
                      <div className="w-16 h-1.5 bg-navy-700 rounded-full overflow-hidden">
                        <div className="h-full rounded-full" style={{ width: `${((person.metrics[block.primary] || 0) / maxVal) * 100}%`, background: PLATFORM_META[p].color }} />
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </Card>
          );
        })}
      </div>

      {/* Charts Row 1 */}
      <div className="grid gap-5 lg:grid-cols-2 mb-6">
        <Card title="Performance Trend (Daily Avg Risk + Throughput)">
          <div className="h-64">
            <ResponsiveContainer>
              <AreaChart data={trendData}>
                <CartesianGrid stroke={ct.grid} strokeDasharray="3 3" />
                <XAxis dataKey="date" stroke={ct.axis} tick={{ fill: ct.axis }} fontSize={10} />
                <YAxis stroke={ct.axis} tick={{ fill: ct.axis }} fontSize={10} />
                <Tooltip contentStyle={ct.tooltip} itemStyle={ct.item}/>
                <Legend wrapperStyle={{ fontSize: 11 }} />
                <Area type="monotone" dataKey="throughput" stroke="#3b82f6" fill="#3b82f6" fillOpacity={0.2} name="Throughput" />
                <Area type="monotone" dataKey="risk" stroke="#ef4444" fill="#ef4444" fillOpacity={0.2} name="Avg Risk" />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </Card>

        <Card title="Platform Contribution">
          <div className="h-64">
            <ResponsiveContainer>
              <PieChart>
                <Pie data={contributionData} dataKey="value" nameKey="name" innerRadius={60} outerRadius={80} paddingAngle={2}>
                  {contributionData.map((entry, index) => <Cell key={index} fill={COLORS[index % COLORS.length]} />)}
                </Pie>
                <Tooltip contentStyle={ct.tooltip} itemStyle={ct.item} />
                <Legend wrapperStyle={{ fontSize: 11 }} />
              </PieChart>
            </ResponsiveContainer>
          </div>
        </Card>
      </div>

      {/* Charts Row 2 */}
      <div className="grid gap-5 lg:grid-cols-2 mb-6">
        <Card title="Team Performance — Weekly">
          <div className="h-64">
            <ResponsiveContainer>
              <BarChart data={weeklyData}>
                <CartesianGrid stroke={ct.grid} strokeDasharray="3 3" />
                <XAxis dataKey="week" stroke={ct.axis} tick={{ fill: ct.axis }} fontSize={10} />
                <YAxis stroke={ct.axis} tick={{ fill: ct.axis }} fontSize={10} />
                <Tooltip contentStyle={ct.tooltip} itemStyle={ct.item} />
                <Legend wrapperStyle={{ fontSize: 11 }} />
                <Bar dataKey="tasks" fill="#3b82f6" name="Tasks Done" radius={[2, 2, 0, 0]} />
                <Bar dataKey="commits" fill="#10b981" name="Commits" radius={[2, 2, 0, 0]} />
                <Bar dataKey="messages" fill="#ec4899" name="Messages" radius={[2, 2, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Card>

        <Card title="Team Performance — Employee Type">
          <div className="h-64">
            <ResponsiveContainer>
              <PieChart>
                <Pie data={employeeTypes} dataKey="value" nameKey="name" innerRadius={60} outerRadius={80} paddingAngle={2}>
                  {employeeTypes.map((entry, index) => <Cell key={index} fill={COLORS[index % COLORS.length]} />)}
                </Pie>
                <Tooltip contentStyle={ct.tooltip} itemStyle={ct.item} />
                <Legend wrapperStyle={{ fontSize: 11 }} />
              </PieChart>
            </ResponsiveContainer>
          </div>
        </Card>
      </div>
    </motion.section>
  );
}

function Kpi({ label, value, icon: Icon, tone }: { label: string; value: number; icon: any; tone: "blue"|"emerald"|"indigo"|"red" }) {
  const animated = useCounter(value);
  const colors = {
    blue: "text-blue-400 bg-blue-500/10",
    emerald: "text-emerald-400 bg-emerald-500/10",
    indigo: "text-indigo-400 bg-indigo-500/10",
    red: "text-red-400 bg-red-500/10",
  };
  return (
    <Card>
      <div className="flex items-start justify-between">
        <div>
          <div className="text-xs uppercase tracking-widest text-slate-500">{label}</div>
          <div className={`mt-2 text-3xl font-semibold ${colors[tone].split(' ')[0]}`}>
            {Math.round(animated).toLocaleString()}
          </div>
        </div>
        <div className={`p-2 rounded-xl ${colors[tone]}`}>
          <Icon size={20} />
        </div>
      </div>
    </Card>
  );
}