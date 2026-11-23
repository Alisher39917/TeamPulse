import { useEffect, useMemo, useState } from "react";
import { MessageSquare, Users, Hash, GitPullRequest, UserX, Calendar, AlertTriangle } from "lucide-react";
import { slackChannels, slackData, slackLists, slackFeedback, slackBugs } from "../../api/endpoints";
import { Card } from "../../components/ui/Card";
import { Skeleton } from "../../components/ui/Skeleton";
import { BarsCard } from "../../components/charts/Bars";
import { DateRangeFilter } from "../../components/DateRangeFilter";
import { GenerateReportButton } from "../../components/GenerateReportButton";

export default function SlackPage() {
  const [channels, setChannels] = useState<{ id: string; name: string }[]>([]);
  const [channel, setChannel] = useState<string>("");
  const [dateRange, setDateRange] = useState({ start: "", end: "" });
  const [data, setData] = useState<any>(null);

  // List Tracker States
  const [projectListId, setProjectListId] = useState("");
  const [projectList, setProjectList] = useState<any>(null);

  const [feedbackListId, setFeedbackListId] = useState("");
  const [feedbackList, setFeedbackList] = useState<any>(null);

  const [bugListId, setBugListId] = useState("");
  const [bugList, setBugList] = useState<any>(null);

  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    const saved = JSON.parse(localStorage.getItem("tp_slack") || "{}");
    slackChannels(saved.token || "__oauth__").then((r) => {
      if (r.ok) {
        setChannels(r.data.channels || []);
        if (r.data.channels?.length > 0) setChannel(r.data.channels[0].id);
      } else {
        setErr(r.error);
      }
    }).catch(() => setErr("Failed to load channels."));
  }, []);

  const load = async () => {
    if (!channel || !dateRange.start) return;
    setLoading(true); setErr(null); setData(null);

    try {
      const saved = JSON.parse(localStorage.getItem("tp_slack") || "{}");
      const r = await slackData({
        slackToken: saved.token || "__oauth__",
        channel,
        start_date: dateRange.start,
        end_date: dateRange.end,
        mentionThreshold: 2, workStart: 9, workEnd: 17,
      });

      if (!r.ok) setErr(r.error);
      else setData(r.data);
    } catch (e: any) {
      setErr(e.message || "Failed to load Slack data.");
    } finally {
      setLoading(false);
    }
  };

  const fetchList = async (type: "project" | "feedback" | "bug") => {
    const saved = JSON.parse(localStorage.getItem("tp_slack") || "{}");
    const token = saved.token || "__oauth__";

    if (type === "project" && projectListId) {
      const r = await slackLists({ slackToken: token, listId: projectListId });
      if (r.ok) setProjectList(r.data); else alert(r.error);
    }
    if (type === "feedback" && feedbackListId) {
      const r = await slackFeedback({ slackToken: token, listId: feedbackListId });
      if (r.ok) setFeedbackList(r.data); else alert(r.error);
    }
    if (type === "bug" && bugListId) {
      const r = await slackBugs({ slackToken: token, listId: bugListId });
      if (r.ok) setBugList(r.data); else alert(r.error);
    }
  };

  // Compact copy of what is on screen, used to write the AI report
  const reportContext = useMemo(() => {
    if (!data) return undefined;
    const timeline: any[] = Array.isArray(data.unified_timeline) ? data.unified_timeline : [];
    return {
      channel: channels.find((c) => c.id === channel)?.name,
      timeframe: dateRange,
      total_messages: data.total_messages || 0,
      active_employees: data.active_employees || 0,
      daily_activity: data.daily_activity,
      hourly_activity: data.hourly_activity,
      meetings: {
        total: data.total_meetings || 0,
        attendance_pct: data.attendance_pct || 0,
        huddles: data.meeting_charts?.types?.data?.[0] || 0,
        late_arrivals: data.meeting_charts?.punctuality?.data?.[1] || 0,
      },
      poor_communication: (Array.isArray(data.poor_comm_users) ? data.poor_comm_users : []).slice(0, 25),
      blockers_raised: timeline.filter((m) => m.is_blocker).length,
      help_requests: timeline.filter((m) => m.is_help).length,
      notice: data.notice,
    };
  }, [data, channel, channels, dateRange]);

  return (
    <div className="pb-10">
      <header className="mb-6 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="text-2xl font-semibold tracking-tight">Slack Analytics</h2>
          <p className="text-sm text-slate-400">Channel insights and NLP tracking.</p>
        </div>
        <div className="flex flex-wrap items-end gap-3 bg-navy-800/40 p-3 rounded-xl border border-navy-600">
          <div>
            <label className="mb-1 block text-[10px] uppercase text-slate-500">Channel</label>
            <select className="input w-auto min-w-[200px] text-sm" value={channel} onChange={(e) => setChannel(e.target.value)}>
              {channels.map((c) => <option key={c.id} value={c.id}>#{c.name}</option>)}
            </select>
          </div>
          <div>
            <label className="mb-1 block text-[10px] uppercase text-slate-500">Timeframe</label>
            <DateRangeFilter onChange={(start, end) => setDateRange({ start, end })} />
          </div>
          <button onClick={load} disabled={!channel || loading} className="btn-primary h-[38px]">
            {loading ? "Loading..." : "Load Data"}
          </button>
          <GenerateReportButton page="slack" variant="outline" className="h-[38px]" context={reportContext} />
        </div>
      </header>

      {err && <div className="mb-4 rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-300">{err}</div>}

      {/* Slack Lists Trackers */}
      <div className="grid gap-4 mb-6">
        {/* Project Tracker */}
        <Card title="📋 Slack Lists (Project Tracker)" className="border-l-4 border-l-amber-500">
          <div className="flex gap-3 mb-4">
            <input className="input flex-1" placeholder="Paste List ID (e.g., F012AB3CD)" value={projectListId} onChange={e => setProjectListId(e.target.value)} />
            <button onClick={() => fetchList("project")} className="bg-amber-500 hover:bg-amber-600 text-white font-semibold px-6 rounded-xl transition-colors">Fetch List</button>
          </div>
          {projectList && (
            <div className="overflow-auto max-h-64 rounded-lg border border-navy-600">
              <table className="w-full text-sm">
                <thead className="bg-navy-900 text-slate-400 text-xs uppercase sticky top-0">
                  <tr>{projectList.columns?.map((c: string) => <th key={c} className="px-3 py-2 text-left">{c}</th>)}</tr>
                </thead>
                <tbody className="divide-y divide-navy-600">
                  {projectList.rows?.map((r: any, i: number) => (
                    <tr key={i} className="hover:bg-white/5">
                      {projectList.columns?.map((c: string) => <td key={c} className="px-3 py-2">{r[c]}</td>)}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>

        {/* Feedback Tracker */}
        <Card title="💬 Slack Lists (Feedback Tracker)" className="border-l-4 border-l-pink-500">
          <div className="flex gap-3 mb-4">
            <input className="input flex-1" placeholder="Paste Feedback List ID" value={feedbackListId} onChange={e => setFeedbackListId(e.target.value)} />
            <button onClick={() => fetchList("feedback")} className="bg-pink-500 hover:bg-pink-600 text-white font-semibold px-6 rounded-xl transition-colors">Fetch Feedback</button>
          </div>
          {feedbackList && (
            <div className="overflow-auto max-h-64 rounded-lg border border-navy-600">
              <table className="w-full text-sm">
                <thead className="bg-navy-900 text-slate-400 text-xs uppercase sticky top-0">
                  <tr>{feedbackList.columns?.map((c: string) => <th key={c} className="px-3 py-2 text-left">{c}</th>)}</tr>
                </thead>
                <tbody className="divide-y divide-navy-600">
                  {feedbackList.rows?.map((r: any, i: number) => (
                    <tr key={i} className="hover:bg-white/5">
                      {feedbackList.columns?.map((c: string) => <td key={c} className="px-3 py-2">{r[c]}</td>)}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>

        {/* Bug Tracker */}
        <Card title="🐞 Slack Lists (Bug Tracker)" className="border-l-4 border-l-red-500">
          <div className="flex gap-3 mb-4">
            <input className="input flex-1" placeholder="Paste Bug Tracker List ID" value={bugListId} onChange={e => setBugListId(e.target.value)} />
            <button onClick={() => fetchList("bug")} className="bg-red-500 hover:bg-red-600 text-white font-semibold px-6 rounded-xl transition-colors">Fetch Bugs</button>
          </div>
          {bugList && (
            <div className="overflow-auto max-h-64 rounded-lg border border-navy-600">
              <table className="w-full text-sm">
                <thead className="bg-navy-900 text-slate-400 text-xs uppercase sticky top-0">
                  <tr>{bugList.columns?.map((c: string) => <th key={c} className="px-3 py-2 text-left">{c}</th>)}</tr>
                </thead>
                <tbody className="divide-y divide-navy-600">
                  {bugList.rows?.map((r: any, i: number) => (
                    <tr key={i} className="hover:bg-white/5">
                      {bugList.columns?.map((c: string) => <td key={c} className="px-3 py-2">{r[c]}</td>)}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      </div>

      {loading && <Skeleton className="h-64" />}

      {data && (
        <div className="grid gap-5">
          {data.notice && (
            <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-sm text-amber-300">
              {data.notice}
            </div>
          )}

          {/* KPI Cards */}
          <div className="grid gap-4 md:grid-cols-5">
            <KpiCard label="Total Messages" value={data.total_messages || 0} icon={MessageSquare} color="text-pink-400" bg="bg-pink-500/10" />
            <KpiCard label="Active Team" value={data.active_employees || 0} icon={Users} color="text-emerald-400" bg="bg-emerald-500/10" />
            <KpiCard label="Selected Channel" value={`#${channels.find(c => c.id === channel)?.name || "unknown"}`} icon={Hash} color="text-blue-400" bg="bg-blue-500/10" isText />
            <KpiCard label="Jira Sync Updates" value={Object.values(data.jira_sync_trend || {}).reduce((a: any, b: any) => a + (Number(b) || 0), 0)} icon={GitPullRequest} color="text-indigo-400" bg="bg-indigo-500/10" />
            <KpiCard label="Poor Comm Health" value={Array.isArray(data.poor_comm_users) ? data.poor_comm_users.length : 0} icon={UserX} color="text-red-400" bg="bg-red-500/10" />
          </div>

          {/* Charts */}
          <div className="grid gap-5 lg:grid-cols-2">
            <Card title="Daily Message Volume">
              <BarsCard
                data={data.daily_activity && typeof data.daily_activity === 'object' ? Object.entries(data.daily_activity).map(([d, v]) => ({ d, v: Number(v) || 0 })) : []}
                xKey="d" yKey="v" name="Messages" color="#ec4899"
              />
            </Card>
            <Card title="Hourly Activity">
              <BarsCard
                data={Array.isArray(data.hourly_activity) ? data.hourly_activity.map((v: number, i: number) => ({ h: `${i}:00`, v: Number(v) || 0 })) : []}
                xKey="h" yKey="v" name="Messages" color="#8b5cf6"
              />
            </Card>
          </div>

          {/* Meetings & Huddles */}
          <div>
            <h3 className="text-lg font-semibold text-slate-100 flex items-center gap-2 mb-3"><Calendar size={18} className="text-blue-400" /> Meetings & Huddle Tracking</h3>
            <div className="grid gap-4 md:grid-cols-4 mb-4">
              <Card><div className="text-xs text-slate-500 uppercase">Total Meetings</div><div className="text-2xl font-bold mt-1">{data.total_meetings || 0}</div></Card>
              <Card><div className="text-xs text-slate-500 uppercase">Attendance</div><div className="text-2xl font-bold text-emerald-400 mt-1">{data.attendance_pct || 0}%</div></Card>
              <Card><div className="text-xs text-slate-500 uppercase">Huddles</div><div className="text-2xl font-bold text-blue-400 mt-1">{data.meeting_charts?.types?.data?.[0] || 0}</div></Card>
              <Card><div className="text-xs text-slate-500 uppercase">Late Arrivals</div><div className="text-2xl font-bold text-amber-400 mt-1">{data.meeting_charts?.punctuality?.data?.[1] || 0}</div></Card>
            </div>

            <div className="grid lg:grid-cols-2 gap-5">
              <Card title="Upcoming Meetings">
                <ul className="divide-y divide-navy-600">
                  {(Array.isArray(data.meetings) ? data.meetings : []).slice(0, 5).map((m: any, i: number) => (
                    <li key={i} className="py-2 text-sm flex justify-between">
                      <div>
                        <div className="text-slate-200 font-medium">{m.text || "Meeting"}</div>
                        <div className="text-xs text-slate-500 mt-1">{m.time} · {m.attendees?.length || 0} attendees</div>
                      </div>
                      <span className="text-xs text-emerald-400 bg-emerald-500/10 px-2 py-1 rounded h-fit">{m.declined?.length || 0} declined</span>
                    </li>
                  ))}
                  {(!data.meetings || data.meetings.length === 0) && <li className="py-8 text-center text-slate-500 text-sm">No meetings found.</li>}
                </ul>
              </Card>

              <Card title="Poor Communication Health">
                <ul className="divide-y divide-navy-600">
                  {(Array.isArray(data.poor_comm_users) ? data.poor_comm_users : []).map((u: any, i: number) => (
                    <li key={i} className="py-2 text-sm flex justify-between items-center">
                      <div className="text-slate-200">{u.user}</div>
                      <span className={`text-xs px-2 py-1 rounded ${u.status === "Critical" ? "bg-red-500/10 text-red-400" : "bg-amber-500/10 text-amber-400"}`}>
                        {u.mentions} unanswered · {u.status}
                      </span>
                    </li>
                  ))}
                  {(!data.poor_comm_users || data.poor_comm_users.length === 0) && <li className="py-8 text-center text-slate-500 text-sm">No responsiveness issues found.</li>}
                </ul>
              </Card>
            </div>
          </div>

          {/* Raw Message Data */}
          <div>
            <h3 className="text-lg font-semibold text-slate-100 flex items-center gap-2 mb-3"><AlertTriangle size={18} className="text-pink-400" /> Raw Message Data</h3>
            <Card>
              <div className="overflow-auto max-h-96">
                <table className="w-full text-sm text-left">
                  <thead className="bg-navy-900 text-slate-400 text-xs uppercase sticky top-0">
                    <tr>
                      <th className="px-4 py-3">Time</th>
                      <th className="px-4 py-3">Sender</th>
                      <th className="px-4 py-3">Type</th>
                      <th className="px-4 py-3">Activity / Message</th>
                      <th className="px-4 py-3 text-right">Label</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-navy-600">
                    {(Array.isArray(data.unified_timeline) ? data.unified_timeline : []).slice(0, 30).map((msg: any, i: number) => (
                      <tr key={i} className="hover:bg-white/5">
                        <td className="px-4 py-2 text-slate-500 whitespace-nowrap">{msg.display_time || "N/A"}</td>
                        <td className="px-4 py-2 font-medium text-slate-200">{msg.user || "Unknown"}</td>
                        <td className="px-4 py-2">
                          <span className={`px-2 py-0.5 rounded text-[10px] uppercase font-bold ${msg.type === 'jira' ? 'bg-blue-500/10 text-blue-400' : 'bg-pink-500/10 text-pink-400'}`}>
                            {msg.type || "msg"}
                          </span>
                        </td>
                        <td className="px-4 py-2 text-slate-300">{msg.text || ""}</td>
                        <td className="px-4 py-2 text-right">
                          {msg.is_blocker && <span className="bg-red-500/10 text-red-400 px-2 py-0.5 rounded text-[10px]">Blocker</span>}
                          {msg.is_help && <span className="bg-amber-500/10 text-amber-400 px-2 py-0.5 rounded text-[10px] ml-1">Help</span>}
                        </td>
                      </tr>
                    ))}
                    {(!data.unified_timeline || data.unified_timeline.length === 0) && (
                      <tr><td colSpan={5} className="py-8 text-center text-slate-500">No raw messages found in this timeframe.</td></tr>
                    )}
                  </tbody>
                </table>
              </div>
            </Card>
          </div>
        </div>
      )}
    </div>
  );
}

function KpiCard({ label, value, icon: Icon, color, bg, isText = false }: { label: string; value: string | number; icon: any; color: string; bg: string; isText?: boolean }) {
  return (
    <Card>
      <div className="flex justify-between items-start">
        <div>
          <div className="text-[10px] uppercase tracking-widest text-slate-500 font-semibold mb-2">{label}</div>
          <div className={`font-bold ${isText ? "text-lg" : "text-3xl text-slate-100"}`}>{value}</div>
        </div>
        <div className={`p-2 rounded-xl ${bg} ${color}`}>
          <Icon size={20} />
        </div>
      </div>
    </Card>
  );
}