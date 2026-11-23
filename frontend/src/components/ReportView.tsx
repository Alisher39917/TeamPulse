// Place at: src/components/ReportView.tsx   (replaces the previous version)
import { ReactNode, useEffect, useMemo, useState } from "react";
import { ArrowLeft, Download, ExternalLink } from "lucide-react";
import { buildReportPdf, downloadBlob, PdfOptions } from "../lib/reportPdf";

/** Shows a generated report as a PDF preview with Download (and optional extra actions such as Save). */
export function ReportView({ pdf, fileName, onBack, backLabel = "New report", height = "78vh", actions }: {
  pdf: PdfOptions; fileName: string; onBack?: () => void; backLabel?: string; height?: string; actions?: ReactNode;
}) {
  const built = useMemo(() => {
    try { return { blob: buildReportPdf(pdf), error: "" }; }
    catch (e: any) { return { blob: null as Blob | null, error: e?.message || "Could not build the PDF." }; }
  }, [pdf]);

  // created in an effect so React StrictMode's double-mount doesn't leave a revoked URL behind
  const [url, setUrl] = useState("");
  useEffect(() => {
    if (!built.blob) return;
    const u = URL.createObjectURL(built.blob);
    setUrl(u);
    return () => URL.revokeObjectURL(u);
  }, [built.blob]);

  if (built.error) {
    return <div className="rounded-xl border border-red-500/30 bg-red-500/10 p-4 text-sm text-red-300">{built.error}</div>;
  }

  return (
    <div>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        {onBack ? (
          <button onClick={onBack}
            className="flex items-center gap-2 rounded-xl bg-navy-700 px-3 py-2 text-xs font-semibold text-slate-200 hover:bg-navy-600">
            <ArrowLeft size={14} /> {backLabel}
          </button>
        ) : <span />}
        <div className="flex flex-wrap items-center gap-2">
          <a href={url || undefined} target="_blank" rel="noreferrer"
            className="flex items-center gap-2 rounded-xl bg-navy-700 px-3 py-2 text-xs font-semibold text-slate-200 hover:bg-navy-600">
            <ExternalLink size={14} /> Open in new tab
          </a>
          {actions}
          <button onClick={() => built.blob && downloadBlob(built.blob, fileName)}
            className="flex items-center gap-2 rounded-xl bg-accent-500 px-4 py-2 text-xs font-semibold text-white hover:bg-accent-600">
            <Download size={14} /> Download PDF
          </button>
        </div>
      </div>
      {url && (
        <iframe title="Report preview" src={`${url}#view=FitH`}
          className="w-full rounded-xl border border-navy-600 bg-white" style={{ height }} />
      )}
    </div>
  );
}
