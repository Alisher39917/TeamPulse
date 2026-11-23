// Place at: src/components/GenerateReportButton.tsx   (replaces the previous version)
import { useState } from "react";
import { FileText, Loader2, X } from "lucide-react";
import { generateReport } from "../api/reports";
import { ReportView } from "./ReportView";
import { SaveReportButton } from "./SaveReportButton";
import { LlmPicker, useLlm } from "./LlmPicker";
import { PdfOptions, safeName } from "../lib/reportPdf";

const PERIODS: [string, string][] = [["7", "Last 7 days"], ["30", "Last 30 days"], ["90", "Last 90 days"], ["0", "All time"]];

/**
 * Drop this on any page:   <GenerateReportButton page="jira" />
 * page    - overview | unified | jira | github | slack | clickup | compare (any other text also works)
 * context - optional: the data currently on screen. Without it, the report is written from the saved snapshots.
 */
export function GenerateReportButton({ page, context, label = "Generate report", variant = "solid", className = "" }: {
  page: string; context?: unknown; label?: string; variant?: "solid" | "outline"; className?: string;
}) {
  const llm = useLlm();
  const [open, setOpen] = useState(false);
  const [days, setDays] = useState("30");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [pdf, setPdf] = useState<PdfOptions | null>(null);
  const hasContext = context !== undefined && context !== null;

  const close = () => { setOpen(false); setPdf(null); setErr(""); };

  const run = async () => {
    setBusy(true); setErr("");
    const r = await generateReport({ ...llm.payload, page: page.toLowerCase(), days: Number(days), context });
    setBusy(false);
    if (!r.ok) return setErr(r.error);
    setPdf({ title: r.data.title, subtitle: r.data.subtitle, md: r.data.report });
  };

  return (
    <>
      <button onClick={() => setOpen(true)}
        className={`flex items-center justify-center gap-2 rounded-xl px-4 py-2 text-sm font-semibold transition-colors ${
          variant === "outline"
            ? "border border-accent-500/50 bg-accent-500/10 text-accent-300 hover:bg-accent-500/20"
            : "bg-accent-500 text-white hover:bg-accent-600"} ${className}`}>
        <FileText size={15} /> {label}
      </button>

      {open && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4" onClick={close}>
          <div className="max-h-[94vh] w-full max-w-4xl overflow-y-auto rounded-2xl border border-navy-600 bg-navy-900 p-5 shadow-2xl"
               onClick={(e) => e.stopPropagation()}>
            <div className="mb-4 flex items-center justify-between">
              <h3 className="text-lg font-semibold">{pdf ? pdf.title : label}</h3>
              <button onClick={close} className="text-slate-400 hover:text-white"><X size={18} /></button>
            </div>

            {pdf ? (
              <ReportView pdf={pdf} height="66vh" fileName={`${safeName(pdf.title)}.pdf`}
                onBack={() => setPdf(null)} backLabel="Regenerate"
                actions={<SaveReportButton pdf={pdf} source={page.toLowerCase()} />} />
            ) : (
              <div className="mx-auto grid max-w-md gap-3 py-6">
                <p className="text-sm text-slate-400">
                  Generate an AI-written PDF report for this page. You can download it or save it to AI Reports.
                </p>
                <p className="text-[11px] text-slate-500">
                  {hasContext ? "Using the data currently shown on this page." : "Using saved snapshots for the selected period."}
                </p>
                {!hasContext && (
                  <label className="block">
                    <span className="mb-1 block text-[11px] uppercase tracking-widest text-slate-500">Period</span>
                    <select className="input" value={days} onChange={(e) => setDays(e.target.value)}>
                      {PERIODS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                    </select>
                  </label>
                )}
                <LlmPicker llm={llm} />
                {err && <div className="rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-sm text-red-300">{err}</div>}
                <button onClick={run} disabled={busy || !llm.ready} className="btn-primary flex items-center justify-center gap-2">
                  {busy ? <><Loader2 size={15} className="animate-spin" /> Generating…</> : <><FileText size={15} /> Generate report</>}
                </button>
              </div>
            )}
          </div>
        </div>
      )}
    </>
  );
}
