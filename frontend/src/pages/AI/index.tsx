// Replaces your AI Reports page (the file that exports AIPage)
// Employee Review and Team Insights are removed: this page now only holds the reports you saved.
import { useEffect, useState } from "react";
import { motion } from "motion/react";
import { Download, Eye, FileText, Loader2, Trash2 } from "lucide-react";
import { deleteReport, getReport, listReports, SavedReportRow, sourceLabel } from "../../api/reports";
import { Card } from "../../components/ui/Card";
import { ReportView } from "../../components/ReportView";
import { PdfOptions, buildReportPdf, downloadBlob, safeName } from "../../lib/reportPdf";
import { staggerList } from "../../animations";

export default function AIPage() {
  const [rows, setRows] = useState<SavedReportRow[] | null>(null);
  const [err, setErr] = useState("");
  const [filter, setFilter] = useState("");
  const [busyId, setBusyId] = useState<number | null>(null);
  const [open, setOpen] = useState<{ pdf: PdfOptions; title: string } | null>(null);

  useEffect(() => {
    listReports().then((r) => (r.ok ? setRows(r.data.reports) : (setErr(r.error), setRows([]))));
  }, []);

  const fetchPdf = async (id: number): Promise<PdfOptions | null> => {
    setBusyId(id); setErr("");
    const r = await getReport(id);
    setBusyId(null);
    if (!r.ok) { setErr(r.error); return null; }
    const x = r.data.report;
    return { title: x.title, subtitle: x.subtitle, badge: x.badge || undefined, md: x.md, checks: x.checks?.length ? x.checks : undefined };
  };

  const view = async (row: SavedReportRow) => {
    const pdf = await fetchPdf(row.id);
    if (pdf) setOpen({ pdf, title: row.title });
  };
  const download = async (row: SavedReportRow) => {
    const pdf = await fetchPdf(row.id);
    if (pdf) downloadBlob(buildReportPdf(pdf), `${safeName(row.title)}.pdf`);
  };
  const remove = async (row: SavedReportRow) => {
    if (!confirm(`Delete "${row.title}"? This cannot be undone.`)) return;
    const r = await deleteReport(row.id);
    if (r.ok) setRows((cur) => (cur || []).filter((x) => x.id !== row.id));
    else setErr(r.error);
  };

  const sources = Array.from(new Set((rows || []).map((r) => r.source)));
  const shown = (rows || []).filter((r) => !filter || r.source === filter);

  return (
    <motion.section variants={staggerList} initial="initial" animate="animate">
      <header className="mb-6">
        <h2 className="text-2xl font-semibold tracking-tight">AI Reports</h2>
        <p className="mt-1 text-sm text-slate-400">Reports you saved with “Generate report” on any page.</p>
      </header>

      {open ? (
        <ReportView pdf={open.pdf} fileName={`${safeName(open.title)}.pdf`}
                    onBack={() => setOpen(null)} backLabel="Back to saved reports" />
      ) : (
        <>
          {err && <div className="mb-4 rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-sm text-red-300">{err}</div>}
          {rows === null ? (
            <div className="flex items-center gap-2 py-12 text-sm text-slate-500"><Loader2 size={16} className="animate-spin" /> Loading saved reports…</div>
          ) : rows.length === 0 ? (
            <Card>
              <div className="py-14 text-center">
                <FileText size={28} className="mx-auto mb-3 text-slate-600" />
                <div className="text-sm font-medium text-slate-300">No saved reports yet</div>
                <p className="mx-auto mt-1 max-w-sm text-xs text-slate-500">
                  Click “Generate report” on any page, then “Save to AI Reports”. Saved reports appear here as PDFs.
                </p>
              </div>
            </Card>
          ) : (
            <>
              <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
                <div className="text-sm text-slate-400"><span className="font-semibold text-slate-200">{shown.length}</span> saved report{shown.length === 1 ? "" : "s"}</div>
                <select className="input !w-auto !py-2 text-sm" value={filter} onChange={(e) => setFilter(e.target.value)}>
                  <option value="">All pages</option>
                  {sources.map((s) => <option key={s} value={s}>{sourceLabel(s)}</option>)}
                </select>
              </div>
              <div className="grid gap-3">
                {shown.map((r) => (
                  <div key={r.id} className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-navy-600 bg-navy-800/70 p-4">
                    <div className="flex min-w-0 items-center gap-3">
                      <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-accent-500/15 text-accent-400"><FileText size={18} /></div>
                      <div className="min-w-0">
                        <div className="truncate text-sm font-semibold text-slate-100">{r.title}</div>
                        <div className="mt-0.5 flex flex-wrap items-center gap-2 text-[11px] text-slate-500">
                          <span className="rounded-full bg-navy-700 px-2 py-0.5 text-slate-300">{sourceLabel(r.source)}</span>
                          {r.badge && <span className="rounded-full bg-navy-700 px-2 py-0.5 text-slate-300">{r.badge}</span>}
                          {r.created_at && <span>{new Date(r.created_at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}</span>}
                        </div>
                      </div>
                    </div>
                    <div className="flex items-center gap-2">
                      {busyId === r.id && <Loader2 size={15} className="animate-spin text-slate-400" />}
                      <button onClick={() => view(r)} disabled={busyId === r.id}
                        className="flex items-center gap-1.5 rounded-lg bg-navy-700 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-navy-600"><Eye size={13} /> View</button>
                      <button onClick={() => download(r)} disabled={busyId === r.id}
                        className="flex items-center gap-1.5 rounded-lg bg-accent-500 px-3 py-1.5 text-xs font-medium text-white hover:bg-accent-600"><Download size={13} /> PDF</button>
                      <button onClick={() => remove(r)} title="Delete"
                        className="rounded-lg p-2 text-slate-500 hover:bg-red-500/10 hover:text-red-400"><Trash2 size={15} /></button>
                    </div>
                  </div>
                ))}
              </div>
            </>
          )}
        </>
      )}
    </motion.section>
  );
}
