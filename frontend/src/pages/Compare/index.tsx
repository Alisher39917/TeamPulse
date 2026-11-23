// Replaces your Compare page (the file that exports ComparePage)
import { useEffect, useMemo, useState } from "react";
import { motion } from "motion/react";
import {
  Download, FileText, RotateCcw, Search, Sparkles, TrendingDown, TrendingUp, Minus,
  X, Loader2, ChevronDown,
} from "lucide-react";
import { overviewCompare, overviewCompareReport } from "../../api/endpoints";
import { Card } from "../../components/ui/Card";
import { Skeleton } from "../../components/ui/Skeleton";
import { ReportView } from "../../components/ReportView";
import { SaveReportButton } from "../../components/SaveReportButton";
import { LlmPicker, useLlm } from "../../components/LlmPicker";
import { PdfOptions, downloadBlob, safeName } from "../../lib/reportPdf";
import { staggerList } from "../../animations";

type Person = {
  key: string; name: string; platforms: string[];
  category: string; recovered: boolean;
  score_previous: number; score_current: number; delta: number; pct: number | null;
  issues_previous: number; issues_current: number;
  changes: { platform: string; metric: string; label: string; previous: number; current: number; delta: number; good: boolean | null }[];
  gaps: { platform: string; text: string }[];
  headline: string; tag: string; report_md: string;
};
type Group = "dropped" | "improved" | "steady";
type Row = Person & { group: Group };
type Compare = {
  has_data: boolean; any_data: boolean;
  meta: { days: number; min_activity: number; custom: boolean;
    current: { start: string; end: string }; previous: { start: string; end: string };
    metric: string; metric_label: string; metric_direction: "up" | "down";
    filters: Record<string, string | null>; };
  options: { employees: { key: string; name: string }[]; projects: string[] };
  summary: Record<string, number>;
  dropped: Person[]; improved: Person[]; steady: Person[];
};

type Period = "weekly" | "monthly" | "quarterly" | "custom";
const DAYS = { weekly: 7, monthly: 30, quarterly: 90 } as const;

const METRICS: [string, string][] = [
  ["activity", "Activity score"], ["commits", "Commits"], ["prs", "Pull requests"],
  ["reviews", "Code reviews"], ["issues_resolved", "Issues resolved"], ["tasks_done", "Tasks done"],
  ["in_progress", "Tasks in progress"], ["overdue", "Overdue tasks"], ["blocked", "Blocked tasks"],
  ["messages", "Slack messages"], ["blockers_raised", "Blockers raised"], ["help_requests", "Help requests"],
  ["after_hours", "After-hours messages"], ["issues", "Open issues (all)"],
];

const STATUS = {
  dropped:  { label: "Dropped",  icon: TrendingDown, text: "text-red-400",     badge: "border-red-500/30 bg-red-500/10 text-red-300",             bar: "bg-red-500",     avatar: "bg-red-500/15 text-red-300" },
  improved: { label: "Improved", icon: TrendingUp,   text: "text-emerald-400", badge: "border-emerald-500/30 bg-emerald-500/10 text-emerald-300", bar: "bg-emerald-500", avatar: "bg-emerald-500/15 text-emerald-300" },
  steady:   { label: "Steady",   icon: Minus,        text: "text-sky-400",     badge: "border-sky-500/30 bg-sky-500/10 text-sky-300",             bar: "bg-sky-500",     avatar: "bg-sky-500/15 text-sky-300" },
} as const;

export default function ComparePage() {
  const [period, setPeriod] = useState<Period>("weekly");
  const [metric, setMetric] = useState("activity");
  const [employee, setEmployee] = useState("");
  const [project, setProject] = useState("");
  const [platform, setPlatform] = useState("");
  const [custom, setCustom] = useState({ prev_start: "", prev_end: "", cur_start: "", cur_end: "" });
  const [data, setData] = useState<Compare | null>(null);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);

  const [status, setStatus] = useState<"all" | Group>("all");
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState<"change" | "name" | "score">("change");

  const [rep, setRep] = useState<{ scope: "person" | "team"; person?: Row } | null>(null);
  const llm = useLlm();
  const [repBusy, setRepBusy] = useState(false);
  const [repErr, setRepErr] = useState<string | null>(null);
  const [repPdf, setRepPdf] = useState<PdfOptions | null>(null);

  /* ---------- load ---------- */
  useEffect(() => {
    let cancelled = false;
    const body: any = {
      metric,
      employee: employee || undefined,
      project: project || undefined,
      platform: platform || undefined,
    };
    const fail = (m: string) => { setErr(m); setData(null); setLoading(false); };

    if (period === "custom") {
      const { cur_start, cur_end, prev_start, prev_end } = custom;
      if (!cur_start || !cur_end || !prev_start || !prev_end) return fail("Pick all four dates to compare custom periods.");
      if (prev_start > prev_end || cur_start > cur_end) return fail("A period's start date must be on or before its end date.");
      if (prev_end >= cur_start) return fail("The previous period must end before the current period starts.");
      Object.assign(body, custom);
    } else {
      Object.assign(body, { period, days: DAYS[period] });
    }

    setLoading(true); setErr(null);
    overviewCompare(body).then((r) => {
      if (cancelled) return;
      if (!r.ok) { setErr(r.error); setData(null); } else setData(r.data as Compare);
      setLoading(false);
    });
    return () => { cancelled = true; };
  }, [period, metric, employee, project, platform, custom.cur_start, custom.cur_end, custom.prev_start, custom.prev_end]);

  /* ---------- derived ---------- */
  const dir = data?.meta.metric_direction ?? "up";
  const all: Row[] = useMemo(() => !data ? [] : [
    ...data.dropped.map((p) => ({ ...p, group: "dropped" as const })),
    ...data.improved.map((p) => ({ ...p, group: "improved" as const })),
    ...data.steady.map((p) => ({ ...p, group: "steady" as const })),
  ], [data]);

  const counts = {
    dropped: data?.dropped.length ?? 0,
    improved: data?.improved.length ?? 0,
    steady: data?.steady.length ?? 0,
  };
  const total = counts.dropped + counts.improved + counts.steady;

  const visible = useMemo(() => {
    const q = query.trim().toLowerCase();
    const list = all.filter((p) => (status === "all" || p.group === status) && (!q || p.name.toLowerCase().includes(q)));
    return list.sort((a, b) =>
      sort === "name" ? a.name.localeCompare(b.name)
      : sort === "score" ? b.score_current - a.score_current
      : Math.abs(b.delta) - Math.abs(a.delta));
  }, [all, status, query, sort]);

  const filtersActive = !!(employee || project || platform || query || status !== "all" || metric !== "activity");
  const resetFilters = () => { setEmployee(""); setProject(""); setPlatform(""); setQuery(""); setStatus("all"); setMetric("activity"); };

  /* ---------- export + report ---------- */
  const exportCsv = () => {
    const esc = (v: unknown) => `"${String(v ?? "").replace(/"/g, '""')}"`;
    const head = ["Name", "Status", "Platforms", "Previous", "Current", "Change", "Change %", "Summary"];
    const rows = visible.map((p) => [p.name, STATUS[p.group].label, p.platforms.join(" / "),
      p.score_previous, p.score_current, p.delta, p.pct ?? "", p.headline]);
    const csv = "\ufeff" + [head, ...rows].map((r) => r.map(esc).join(",")).join("\r\n");
    downloadBlob(new Blob([csv], { type: "text/csv;charset=utf-8" }),
      `compare-${metric}-${new Date().toISOString().slice(0, 10)}.csv`);
  };

  const openReport = (scope: "person" | "team", person?: Row) => { setRep({ scope, person }); setRepPdf(null); setRepErr(null); };
  const closeReport = () => { setRep(null); setRepPdf(null); setRepErr(null); };

  const generate = async () => {
    if (!data || !rep) return;
    setRepBusy(true); setRepErr(null);
    const person = rep.person;
    const r = await overviewCompareReport({
      ...llm.payload, scope: rep.scope,
      person: rep.scope === "person" ? person : undefined,
      people: rep.scope === "team" ? [...data.dropped, ...data.improved] : undefined,
      meta: data.meta,
    });
    setRepBusy(false);
    if (!r.ok) return setRepErr(r.error);
    const m = data.meta;
    setRepPdf({
      title: rep.scope === "team" ? "Team Comparison Report" : `Performance Comparison - ${person!.name}`,
      subtitle: `${m.metric_label} | Current: ${m.current.start} to ${m.current.end} | Previous: ${m.previous.start} to ${m.previous.end}`,
      badge: person ? STATUS[person.group].label : undefined,
      md: r.data.report,
    });
  };

  /* ---------- render ---------- */
  return (
    <motion.section variants={staggerList} initial="initial" animate="animate">
      <header className="mb-6 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="text-2xl font-semibold tracking-tight">Compare Periods</h2>
          {data?.meta ? (
            <div className="mt-2 flex flex-wrap gap-2 text-xs">
              <span className="rounded-full border border-navy-600 bg-navy-800/70 px-3 py-1 text-slate-400">
                Previous <span className="text-slate-200">{data.meta.previous.start} → {data.meta.previous.end}</span>
              </span>
              <span className="rounded-full border border-accent-500/40 bg-accent-500/10 px-3 py-1 text-slate-400">
                Current <span className="text-slate-100">{data.meta.current.start} → {data.meta.current.end}</span>
              </span>
            </div>
          ) : <p className="mt-1 text-sm text-slate-400">See who dropped, improved or held steady between two periods.</p>}
        </div>
        <div className="flex gap-2">
          <button onClick={exportCsv} disabled={!visible.length}
            className="flex items-center gap-2 rounded-xl bg-navy-700 px-4 py-2 text-sm font-semibold text-slate-200 hover:bg-navy-600 disabled:opacity-40">
            <Download size={15} /> Export CSV
          </button>
          <button onClick={() => openReport("team")} disabled={!counts.dropped && !counts.improved}
            className="flex items-center gap-2 rounded-xl bg-accent-500 px-4 py-2 text-sm font-semibold text-white hover:bg-accent-600 disabled:opacity-40">
            <Sparkles size={15} /> Team report
          </button>
        </div>
      </header>

      {/* controls */}
      <Card>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <Segmented value={period} onChange={setPeriod}
            options={[["weekly", "Weekly"], ["monthly", "Monthly"], ["quarterly", "Quarterly"], ["custom", "Custom range"]]} />
          {filtersActive && (
            <button onClick={resetFilters} className="flex items-center gap-1.5 text-xs text-slate-400 hover:text-slate-200">
              <RotateCcw size={13} /> Reset filters
            </button>
          )}
        </div>

        {period === "custom" && (
          <div className="mt-4 grid gap-3 md:grid-cols-2">
            <DatePair label="Previous period" a={custom.prev_start} b={custom.prev_end}
              onA={(v) => setCustom({ ...custom, prev_start: v })} onB={(v) => setCustom({ ...custom, prev_end: v })} />
            <DatePair label="Current period" a={custom.cur_start} b={custom.cur_end}
              onA={(v) => setCustom({ ...custom, cur_start: v })} onB={(v) => setCustom({ ...custom, cur_end: v })} />
          </div>
        )}

        <div className="mt-4 grid gap-3 md:grid-cols-4">
          <Select label="Metric" value={metric} onChange={setMetric} options={METRICS} />
          <Select label="Employee" value={employee} onChange={setEmployee}
            options={[["", "All employees"], ...((data?.options.employees ?? []).map((e) => [e.key, e.name] as [string, string]))]} />
          <Select label="Project" value={project} onChange={setProject}
            options={[["", "All projects"], ...((data?.options.projects ?? []).map((p) => [p, p] as [string, string]))]} />
          <Select label="Platform" value={platform} onChange={setPlatform}
            options={[["", "All platforms"], ["jira", "Jira"], ["github", "GitHub"], ["slack", "Slack"], ["clickup", "ClickUp"]]} />
        </div>
      </Card>

      {err ? (
        <div className="mt-5 rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-300">{err}</div>
      ) : loading ? (
        <div className="mt-6 grid gap-5 md:grid-cols-3">{Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="h-44" />)}</div>
      ) : !data?.has_data || total === 0 ? (
        <Card><div className="py-12 text-center text-sm text-slate-500">No comparable data for this selection. Try a wider period or different filters.</div></Card>
      ) : (
        <>
          {/* KPI cards double as status filters */}
          <div className="mt-6 grid grid-cols-2 gap-4 md:grid-cols-4">
            <Kpi label="All people" value={total} tone="text-slate-100" active={status === "all"} onClick={() => setStatus("all")} />
            <Kpi label="Dropped" value={counts.dropped} tone="text-red-400" active={status === "dropped"} onClick={() => setStatus("dropped")} />
            <Kpi label="Improved" value={counts.improved} tone="text-emerald-400" active={status === "improved"} onClick={() => setStatus("improved")} />
            <Kpi label="Steady" value={counts.steady} tone="text-sky-400" active={status === "steady"} onClick={() => setStatus("steady")} />
          </div>
          <div className="mt-3 flex h-2 overflow-hidden rounded-full bg-navy-700">
            <div className="bg-red-500" style={{ width: `${(counts.dropped / total) * 100}%` }} />
            <div className="bg-emerald-500" style={{ width: `${(counts.improved / total) * 100}%` }} />
            <div className="bg-sky-500" style={{ width: `${(counts.steady / total) * 100}%` }} />
          </div>

          {/* list toolbar */}
          <div className="mt-6 flex flex-wrap items-center justify-between gap-3">
            <div className="text-sm text-slate-400">
              Showing <span className="font-semibold text-slate-200">{visible.length}</span> of {total} · {data.meta.metric_label}
              {dir === "down" && <span className="ml-1 text-slate-500">(lower is better)</span>}
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <div className="relative">
                <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" />
                <input className="input !pl-9 !py-2 text-sm" placeholder="Search employee" value={query} onChange={(e) => setQuery(e.target.value)} />
              </div>
              <select className="input !py-2 text-sm" value={sort} onChange={(e) => setSort(e.target.value as any)}>
                <option value="change">Sort: biggest change</option>
                <option value="score">Sort: highest score</option>
                <option value="name">Sort: name A–Z</option>
              </select>
            </div>
          </div>

          {visible.length === 0 ? (
            <div className="py-14 text-center text-sm text-slate-500">No one matches your filters.</div>
          ) : (
            <div className="mt-4 grid gap-4 md:grid-cols-2 xl:grid-cols-3">
              {visible.map((p) => <PersonCard key={p.key} p={p} dir={dir} onReport={() => openReport("person", p)} />)}
            </div>
          )}
        </>
      )}

      {/* report modal */}
      {rep && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4" onClick={closeReport}>
          <div className="max-h-[94vh] w-full max-w-4xl overflow-y-auto rounded-2xl border border-navy-600 bg-navy-900 p-5 shadow-2xl"
               onClick={(e) => e.stopPropagation()}>
            <div className="mb-4 flex items-center justify-between">
              <h3 className="text-lg font-semibold">{rep.scope === "team" ? "Team report" : `Report · ${rep.person?.name}`}</h3>
              <button onClick={closeReport} className="text-slate-400 hover:text-white"><X size={18} /></button>
            </div>
            {repPdf ? (
              <ReportView pdf={repPdf} height="66vh"
                fileName={`${rep.scope === "team" ? "team-comparison" : safeName(rep.person!.name) + "-comparison"}.pdf`}
                actions={<SaveReportButton pdf={repPdf} source="compare" />} />
            ) : (
              <div className="mx-auto grid max-w-md gap-3 py-6">
                <p className="text-sm text-slate-400">Generate the report as a downloadable PDF.</p>
                <LlmPicker llm={llm} />
                {repErr && <div className="rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-sm text-red-300">{repErr}</div>}
                <button onClick={generate} disabled={repBusy || !llm.ready} className="btn-primary flex items-center justify-center gap-2">
                  {repBusy ? <><Loader2 size={15} className="animate-spin" /> Generating…</> : <><FileText size={15} /> Generate PDF report</>}
                </button>
              </div>
            )}
          </div>
        </div>
      )}
    </motion.section>
  );
}

/* ---------------- small components ---------------- */

function Segmented<T extends string>({ value, onChange, options }: {
  value: T; onChange: (v: T) => void; options: [T, string][];
}) {
  return (
    <div className="inline-flex rounded-xl bg-navy-900/60 p-1">
      {options.map(([v, l]) => (
        <button key={v} onClick={() => onChange(v)}
          className={`rounded-lg px-3.5 py-1.5 text-xs font-semibold transition-colors ${value === v ? "bg-accent-500 text-white shadow" : "text-slate-400 hover:text-slate-200"}`}>
          {l}
        </button>
      ))}
    </div>
  );
}

function Select({ label, value, onChange, options }: {
  label: string; value: string; onChange: (v: string) => void; options: [string, string][];
}) {
  return (
    <div>
      <label className="mb-1 block text-[11px] uppercase tracking-widest text-slate-500">{label}</label>
      <select value={value} onChange={(e) => onChange(e.target.value)} className="input">
        {options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
      </select>
    </div>
  );
}

function DatePair({ label, a, b, onA, onB }: { label: string; a: string; b: string; onA: (v: string) => void; onB: (v: string) => void }) {
  return (
    <div className="rounded-xl border border-navy-600 p-3">
      <div className="mb-2 text-[11px] uppercase tracking-widest text-slate-500">{label}</div>
      <div className="flex items-center gap-2">
        <input type="date" className="input" value={a} onChange={(e) => onA(e.target.value)} />
        <span className="text-slate-500">→</span>
        <input type="date" className="input" value={b} onChange={(e) => onB(e.target.value)} />
      </div>
    </div>
  );
}

function Kpi({ label, value, tone, active, onClick }: {
  label: string; value: number; tone: string; active: boolean; onClick: () => void;
}) {
  return (
    <button onClick={onClick}
      className={`rounded-2xl border p-4 text-left transition ${active ? "border-accent-500 bg-navy-700/70 ring-1 ring-accent-500/40" : "border-navy-600 bg-navy-800/70 hover:bg-navy-700/50"}`}>
      <div className="text-[11px] uppercase tracking-widest text-slate-500">{label}</div>
      <div className={`mt-1 text-3xl font-semibold ${tone}`}>{value}</div>
    </button>
  );
}

function PersonCard({ p, dir, onReport }: { p: Row; dir: "up" | "down"; onReport: () => void }) {
  const [open, setOpen] = useState(false);
  const s = STATUS[p.group];
  const Icon = s.icon;
  const good = p.delta === 0 ? null : dir === "down" ? p.delta < 0 : p.delta > 0;
  const max = Math.max(p.score_previous, p.score_current, 1);
  const initials = p.name.split(/\s+/).map((w) => w[0]).slice(0, 2).join("").toUpperCase();
  const changes = [...p.changes].sort((a, b) => Math.abs(b.delta) - Math.abs(a.delta));
  const shown = open ? changes : changes.slice(0, 3);
  const chip = (g: boolean | null) =>
    g === true ? "bg-emerald-500/10 text-emerald-300" : g === false ? "bg-red-500/10 text-red-300" : "bg-navy-700 text-slate-300";

  return (
    <div className="flex flex-col rounded-2xl border border-navy-600 bg-navy-800/70 p-4">
      <div className="flex items-start justify-between gap-3">
        <div className="flex min-w-0 items-center gap-3">
          <div className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-full text-sm font-semibold ${s.avatar}`}>{initials}</div>
          <div className="min-w-0">
            <div className="truncate text-sm font-semibold text-slate-100">{p.name}</div>
            <div className="truncate text-[11px] capitalize text-slate-500">{p.platforms.join(" · ")}</div>
          </div>
        </div>
        <span className={`flex shrink-0 items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${s.badge}`}>
          <Icon size={12} /> {p.tag || s.label}
        </span>
      </div>

      <div className="mt-4 flex items-end justify-between">
        <div>
          <div className="text-3xl font-semibold leading-none text-slate-100">{p.score_current}</div>
          <div className="mt-1 text-[11px] text-slate-500">from {p.score_previous}</div>
        </div>
        <div className={`rounded-lg px-2.5 py-1 text-xs font-semibold ${good === null ? "bg-navy-700 text-slate-300" : good ? "bg-emerald-500/10 text-emerald-300" : "bg-red-500/10 text-red-300"}`}>
          {p.delta > 0 ? "▲ +" : p.delta < 0 ? "▼ " : ""}{p.delta}{p.pct !== null && ` (${p.pct > 0 ? "+" : ""}${p.pct}%)`}
        </div>
      </div>

      <div className="mt-3 space-y-1.5">
        {([["Previous", p.score_previous, "bg-slate-500"], ["Current", p.score_current, s.bar]] as const).map(([l, v, c]) => (
          <div key={l} className="flex items-center gap-2 text-[10px] text-slate-500">
            <span className="w-12">{l}</span>
            <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-navy-700">
              <div className={`h-full rounded-full ${c}`} style={{ width: `${(v / max) * 100}%` }} />
            </div>
          </div>
        ))}
      </div>

      <p className="mt-3 text-xs leading-relaxed text-slate-400">{p.headline}</p>

      {shown.length > 0 && (
        <div className="mt-3 flex flex-wrap gap-1.5">
          {shown.map((c) => (
            <span key={c.platform + c.metric} className={`rounded-md px-2 py-0.5 text-[11px] ${chip(c.good)}`}>
              {c.label} {c.previous} → {c.current}
            </span>
          ))}
        </div>
      )}
      {open && p.gaps.map((g) => <p key={g.text} className="mt-2 text-[11px] text-amber-400">{g.text}</p>)}

      <div className="mt-auto flex items-center justify-between pt-4">
        {changes.length > 3 || p.gaps.length ? (
          <button onClick={() => setOpen((o) => !o)} className="flex items-center gap-1 text-[11px] text-slate-400 hover:text-slate-200">
            {open ? "Less" : "All changes"} <ChevronDown size={13} className={open ? "rotate-180" : ""} />
          </button>
        ) : <span />}
        <button onClick={onReport}
          className="flex items-center gap-1.5 rounded-lg bg-navy-700 px-3 py-1.5 text-[11px] font-medium text-slate-200 hover:bg-navy-600">
          <FileText size={13} /> Report
        </button>
      </div>
    </div>
  );
}
