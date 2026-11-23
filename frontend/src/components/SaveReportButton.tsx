// Place at: src/components/SaveReportButton.tsx
import { useEffect, useState } from "react";
import { Check, Loader2, Save } from "lucide-react";
import { saveReport } from "../api/reports";
import { PdfOptions } from "../lib/reportPdf";

/** Saves the report to the database so it appears under AI Reports -> Saved Reports. */
export function SaveReportButton({ pdf, source }: { pdf: PdfOptions; source: string }) {
  const [state, setState] = useState<"idle" | "saving" | "saved" | "error">("idle");
  const [msg, setMsg] = useState("");

  useEffect(() => { setState("idle"); setMsg(""); }, [pdf]);   // a new report can be saved again

  const save = async () => {
    setState("saving"); setMsg("");
    const r = await saveReport({
      source, title: pdf.title, subtitle: pdf.subtitle, badge: pdf.badge, md: pdf.md, checks: pdf.checks,
    });
    if (!r.ok) { setState("error"); setMsg(r.error); return; }
    setState("saved");
  };

  const tone = state === "saved" ? "bg-emerald-500/15 text-emerald-300" : state === "error"
    ? "bg-red-500/15 text-red-300" : "bg-navy-700 text-slate-200 hover:bg-navy-600";
  return (
    <button onClick={save} disabled={state === "saving" || state === "saved"} title={msg}
      className={`flex items-center gap-2 rounded-xl px-3 py-2 text-xs font-semibold disabled:cursor-default ${tone}`}>
      {state === "saving" ? <Loader2 size={14} className="animate-spin" /> : state === "saved" ? <Check size={14} /> : <Save size={14} />}
      {state === "saved" ? "Saved to AI Reports" : state === "saving" ? "Saving…" : state === "error" ? "Save failed - retry" : "Save to AI Reports"}
    </button>
  );
}
