import { useEffect, useMemo, useState } from "react";
import { motion } from "motion/react";
import { ghData, ghRepos } from "../../api/endpoints";
import { Card } from "../../components/ui/Card";
import { Skeleton } from "../../components/ui/Skeleton";
import { BarsCard } from "../../components/charts/Bars";
import { DateRangeFilter } from "../../components/DateRangeFilter";
import { staggerList } from "../../animations";
import { GenerateReportButton } from "../../components/GenerateReportButton";

export default function GitHubPage() {
  const [repos, setRepos] = useState<string[]>([]);
  const [repo, setRepo] = useState<string>("");
  const [dateRange, setDateRange] = useState({ start: "", end: "" });
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    const saved = JSON.parse(localStorage.getItem("tp_gh") || "{}");
    ghRepos(saved.token || "__oauth__", saved.user || undefined).then((r) => {
      if (r.ok) {
        setRepos(r.data.repos);
        if (r.data.repos.length > 0) setRepo(r.data.repos[0]);
      } else setErr(r.error);
    });
  }, []);

  const load = async () => {
    if (!repo || !dateRange.start) return;
    setLoading(true); setErr(null);
    const saved = JSON.parse(localStorage.getItem("tp_gh") || "{}");

    const r = await ghData({ ghToken: saved.token || "__oauth__", repo, start_date: dateRange.start, end_date: dateRange.end, paginate: true });
    setLoading(false);
    if (!r.ok) setErr(r.error); else setData(r.data);
  };

  // Calculate totals from contributors
  const totalCommits = data?.contributors.reduce((acc: number, c: any) => acc + c.Commits, 0) || 0;
  const totalPRs = data?.contributors.reduce((acc: number, c: any) => acc + c.PRs, 0) || 0;
  const totalReviews = data?.contributors.reduce((acc: number, c: any) => acc + c.Reviews, 0) || 0;
  const totalLines = data?.contributors.reduce((acc: number, c: any) => acc + c.LinesAdded, 0) || 0;

  // Compact copy of what is on screen, used to write the AI report
  const reportContext = useMemo(() => data ? {
    repository: repo,
    timeframe: dateRange,
    totals: { commits: totalCommits, pull_requests: totalPRs, reviews: totalReviews, lines_added: totalLines, contributors: data.contributors.length },
    contributors: data.contributors.slice(0, 30).map(({ Avatar, ...c }: any) => c),
    commits_per_week: data.weeks_array.map((w: string, i: number) => ({ week: w, commits: data.commits_per_week[i] })),
    recent_activity: (data.recent_activity || []).slice(0, 15),
  } : undefined, [data, repo, dateRange]);

  return (
    <motion.section variants={staggerList} initial="initial" animate="animate">
      <header className="mb-6 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="text-2xl font-semibold tracking-tight">GitHub Analytics</h2>
          <p className="text-sm text-slate-400">Select repository and timeframe.</p>
        </div>
        <div className="flex flex-wrap items-end gap-3 bg-navy-800/40 p-3 rounded-xl border border-navy-600">
          <div>
            <label className="mb-1 block text-[10px] uppercase text-slate-500">Repository</label>
            <select className="input w-auto min-w-[200px] text-sm" value={repo} onChange={(e) => setRepo(e.target.value)}>
              {repos.map((r) => <option key={r} value={r}>{r}</option>)}
            </select>
          </div>
          <div>
            <label className="mb-1 block text-[10px] uppercase text-slate-500">Timeframe</label>
            <DateRangeFilter onChange={(start, end) => setDateRange({ start, end })} />
          </div>
          <button onClick={load} disabled={!repo || loading} className="btn-primary h-[38px]">
            {loading ? "Loading..." : "Load Data"}
          </button>
          <GenerateReportButton page="github" variant="outline" className="h-[38px]" context={reportContext} />
        </div>
      </header>

      {err && <div className="mb-4 rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-300">{err}</div>}
      {loading && <div className="grid gap-5 md:grid-cols-4">{Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-28" />)}</div>}

      {data && (
        <div className="grid gap-5">
          {/* KPI Cards */}
          <div className="grid gap-5 md:grid-cols-5">
            <Card><div className="text-xs text-slate-500">COMMITS</div><div className="text-3xl font-semibold mt-1 text-accent-400">{totalCommits}</div></Card>
            <Card><div className="text-xs text-slate-500">PULL REQUESTS</div><div className="text-3xl font-semibold mt-1 text-purple-400">{totalPRs}</div></Card>
            <Card><div className="text-xs text-slate-500">REVIEWS</div><div className="text-3xl font-semibold mt-1 text-cyan-400">{totalReviews}</div></Card>
            <Card><div className="text-xs text-slate-500">LINES ADDED</div><div className="text-3xl font-semibold mt-1 text-emerald-400">+{totalLines}</div></Card>
            <Card><div className="text-xs text-slate-500">CONTRIBUTORS</div><div className="text-3xl font-semibold mt-1">{data.contributors.length}</div></Card>
          </div>

          <Card title="Commits per week"><BarsCard data={data.weeks_array.map((w: string, i: number) => ({ w, c: data.commits_per_week[i] }))} xKey="w" yKey="c" name="Commits" color="#a78bfa" /></Card>

          <div className="grid lg:grid-cols-2 gap-5">
            <Card title="Contributors">
              <div className="overflow-auto max-h-[350px]">
                <table className="w-full text-sm">
                  <thead className="text-xs uppercase tracking-widest text-slate-500 sticky top-0 bg-navy-800">
                    <tr><th className="py-2 text-left">User</th><th className="text-right">Commits</th><th className="text-right">PRs</th><th className="text-right">Reviews</th></tr>
                  </thead>
                  <tbody className="divide-y divide-navy-600">
                    {data.contributors.map((c: any) => (
                      <tr key={c.User} className="hover:bg-white/5">
                        <td className="py-2 flex items-center gap-2">
                          {c.Avatar && <img src={c.Avatar} alt="" className="h-5 w-5 rounded-full" />}
                          <span className="text-slate-200">{c.User}</span>
                        </td>
                        <td className="text-right">{c.Commits}</td>
                        <td className="text-right">{c.PRs}</td>
                        <td className="text-right">{c.Reviews}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>

            <Card title="Recent Activity">
              <div className="overflow-auto max-h-[350px]">
                <ul className="divide-y divide-navy-600">
                  {data.recent_activity.slice(0, 50).map((a: any, i: number) => (
                    <li key={i} className="py-2.5 text-sm flex items-start gap-3">
                      <span className="text-accent-400 font-medium min-w-[80px]">{a.user}</span>
                      <span className="text-slate-300">{a.text}</span>
                    </li>
                  ))}
                </ul>
              </div>
            </Card>
          </div>
        </div>
      )}
    </motion.section>
  );
}