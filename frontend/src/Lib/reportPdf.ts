// Place at: src/lib/reportPdf.ts      (create the lib folder if you don't have one)
// Requires:  npm install jspdf
import { jsPDF } from "jspdf";

export type PdfCheck = {
  platform: string; name: string; required: number | string; actual: number | string;
  passed: boolean; rule?: string;
};
export type PdfOptions = {
  title: string;
  subtitle?: string;
  badge?: string;          // e.g. "At Risk" - shown top-right of the header band
  md: string;              // the AI report (Markdown)
  checks?: PdfCheck[];     // optional criteria table appended at the end
};

type RGB = [number, number, number];
const M = 48;                                  // page margin (pt)
const INK: RGB = [30, 41, 59];
const MUTED: RGB = [100, 116, 139];
const ACCENT: RGB = [79, 70, 229];
const LIGHT: RGB = [238, 242, 255];
const LINE: RGB = [226, 232, 240];
const GREEN: RGB = [5, 150, 105];
const RED: RGB = [220, 38, 38];

// Built-in PDF fonts only cover Latin-1, so swap common symbols and drop anything else (emoji etc.).
const clean = (s: string) =>
  s.replace(/[\u2192\u2794\u279C]/g, "->")
    .replace(/[\u201C\u201D]/g, '"').replace(/[\u2018\u2019]/g, "'")
    .replace(/[\u2013\u2014]/g, "-").replace(/\u2026/g, "...")
    .replace(/[\u2022\u00B7\u25CF\u25AA]/g, "-")
    .replace(/[^\x20-\x7E\u00A0-\u00FF]/g, "");

type Word = { t: string; b: boolean };

export function buildReportPdf(o: PdfOptions): Blob {
  const doc = new jsPDF({ unit: "pt", format: "a4" });
  const W = doc.internal.pageSize.getWidth();
  const H = doc.internal.pageSize.getHeight();
  const CW = W - M * 2;
  let y = M;

  const setText = (c: RGB) => doc.setTextColor(c[0], c[1], c[2]);
  const setFill = (c: RGB) => doc.setFillColor(c[0], c[1], c[2]);
  const setDraw = (c: RGB) => doc.setDrawColor(c[0], c[1], c[2]);
  const ensure = (h: number) => { if (y + h > H - M - 10) { doc.addPage(); y = M; } };

  /* ---------- header band ---------- */
  setFill(ACCENT);
  doc.rect(0, 0, W, 92, "F");
  let badgeW = 0;
  if (o.badge) {
    doc.setFont("helvetica", "bold"); doc.setFontSize(10);
    badgeW = doc.getTextWidth(clean(o.badge)) + 24;
    setFill([255, 255, 255]);
    doc.roundedRect(W - M - badgeW, 30, badgeW, 24, 12, 12, "F");
    setText(ACCENT);
    doc.text(clean(o.badge), W - M - badgeW / 2, 46, { align: "center" });
  }
  doc.setFont("helvetica", "bold"); doc.setFontSize(19); setText([255, 255, 255]);
  const titleLines = doc.splitTextToSize(clean(o.title), CW - badgeW - 12) as string[];
  doc.text(titleLines[0] || "", M, 48);
  if (o.subtitle) {
    doc.setFont("helvetica", "normal"); doc.setFontSize(9.5); setText([224, 231, 255]);
    const sub = doc.splitTextToSize(clean(o.subtitle), CW) as string[];
    doc.text(sub.slice(0, 2), M, 68);
  }
  y = 92 + 26;

  /* ---------- rich paragraph (supports **bold**) ---------- */
  const toWords = (s: string, boldAll: boolean): Word[] => {
    const out: Word[] = [];
    clean(s).split(/(\*\*[^*]+\*\*)/).filter(Boolean).forEach((part) => {
      const isBold = part.length > 4 && part.startsWith("**") && part.endsWith("**");
      const txt = (isBold ? part.slice(2, -2) : part)
        .replace(/\*([^*\n]+)\*/g, "$1").replace(/`([^`]+)`/g, "$1");
      txt.split(/(\s+)/).forEach((w) => { if (w) out.push({ t: w, b: isBold || boldAll }); });
    });
    return out;
  };
  const isSpace = (w: Word) => /^\s+$/.test(w.t);

  const para = (s: string, x: number, width: number, size = 10, boldAll = false, col: RGB = INK) => {
    const lh = size * 1.5;
    let line: Word[] = [];
    let lw = 0;
    const trim = () => { while (line.length && isSpace(line[line.length - 1])) line.pop(); };
    const flush = () => {
      trim();
      if (!line.length) return;
      ensure(lh);
      let cx = x;
      line.forEach((w) => {
        doc.setFont("helvetica", w.b ? "bold" : "normal"); doc.setFontSize(size); setText(col);
        doc.text(w.t, cx, y + size);
        cx += doc.getTextWidth(w.t);
      });
      y += lh; line = []; lw = 0;
    };
    toWords(s, boldAll).forEach((w) => {
      doc.setFont("helvetica", w.b ? "bold" : "normal"); doc.setFontSize(size);
      const ww = doc.getTextWidth(w.t);
      if (!isSpace(w) && lw + ww > width && line.length) flush();
      if (isSpace(w) && !line.length) return;
      line.push(w); lw += ww;
    });
    flush();
  };

  /* ---------- table (used for Markdown tables and the checks table) ---------- */
  const drawTable = (head: string[], rows: string[][], widths: number[],
                     colorOf?: (col: number, v: string) => RGB | undefined) => {
    const size = 9, pad = 6, lh = size * 1.35;
    const lines = (v: string, w: number) =>
      doc.splitTextToSize(clean(v).replace(/\*\*|`/g, ""), w - pad * 2) as string[];
    const row = (cells: string[], isHead: boolean) => {
      doc.setFont("helvetica", isHead ? "bold" : "normal"); doc.setFontSize(size);
      const ls = cells.map((c, i) => lines(c, widths[i]));
      const h = Math.max(...ls.map((l) => l.length)) * lh + pad * 2;
      ensure(h);
      if (isHead) { setFill(LIGHT); doc.rect(M, y, CW, h, "F"); }
      let cx = M;
      ls.forEach((l, i) => {
        const col = !isHead && colorOf ? colorOf(i, cells[i]) : undefined;
        doc.setFont("helvetica", isHead || col ? "bold" : "normal"); doc.setFontSize(size);
        setText(col || INK);
        doc.text(l, cx + pad, y + pad + size - 1);
        cx += widths[i];
      });
      setDraw(LINE); doc.setLineWidth(0.6); doc.line(M, y + h, M + CW, y + h);
      y += h;
    };
    row(head, true);
    rows.forEach((r) => row(r, false));
    y += 8;
  };

  const heading = (level: number, text: string) => {
    const size = level === 1 ? 16 : level === 2 ? 14 : 12;
    ensure(size * 2.6);
    if (y > 130) y += level <= 2 ? 10 : 6;
    para(text, M, CW, size, true, level <= 2 ? ACCENT : INK);
    if (level <= 2) { setDraw(LINE); doc.setLineWidth(0.8); doc.line(M, y, M + CW, y); y += 6; }
    else y += 2;
  };

  /* ---------- walk the Markdown ---------- */
  const src = (o.md || "").replace(/\r/g, "").split("\n");
  for (let i = 0; i < src.length;) {
    const line = src[i].trimEnd();
    const t = line.trim();
    if (!t) { y += 5; i++; continue; }

    if (t.startsWith("|")) {                                   // table block
      const block: string[] = [];
      while (i < src.length && src[i].trim().startsWith("|")) block.push(src[i++].trim());
      const cells = block
        .filter((r) => !/^\|?[\s:|-]+\|?$/.test(r))
        .map((r) => r.replace(/^\||\|$/g, "").split("|").map((c) => c.trim()));
      if (cells.length) {
        const n = cells[0].length;
        const norm = cells.map((r) => Array.from({ length: n }, (_, k) => r[k] ?? ""));
        drawTable(norm[0], norm.slice(1), Array(n).fill(CW / n));
      }
      continue;
    }

    let m: RegExpMatchArray | null;
    if ((m = t.match(/^(#{1,6})\s+(.*)$/))) heading(m[1].length, m[2]);
    else if (/^(-{3,}|\*{3,}|_{3,})$/.test(t)) { setDraw(LINE); doc.line(M, y + 4, M + CW, y + 4); y += 12; }
    else if ((m = line.match(/^(\s*)[-*+]\s+(.*)$/))) {
      const x = M + 14 + Math.floor(m[1].length / 2) * 14;
      ensure(16);
      setFill(ACCENT); doc.circle(x - 8, y + 6.5, 1.8, "F");
      para(m[2], x, CW - (x - M));
      y += 1;
    } else if ((m = line.match(/^(\s*)(\d+)[.)]\s+(.*)$/))) {
      const x = M + 20 + Math.floor(m[1].length / 2) * 14;
      ensure(16);
      doc.setFont("helvetica", "bold"); doc.setFontSize(10); setText(ACCENT);
      doc.text(`${m[2]}.`, x - 18, y + 10);
      para(m[3], x, CW - (x - M));
      y += 1;
    } else { para(t, M, CW); y += 2; }
    i++;
  }

  /* ---------- criteria checks ---------- */
  if (o.checks?.length) {
    heading(2, "Criteria checks");
    const w = [0.15, 0.37, 0.14, 0.18, 0.16].map((p) => p * CW);
    drawTable(
      ["Platform", "Check", "Actual", "Required", "Result"],
      o.checks.map((c) => [
        c.platform, c.name, String(c.actual),
        `${c.rule === "max" ? "<=" : ">="} ${c.required}`, c.passed ? "PASS" : "FAIL",
      ]),
      w,
      (col, v) => (col === 4 ? (v === "PASS" ? GREEN : RED) : undefined),
    );
  }

  /* ---------- footer on every page ---------- */
  const pages = doc.getNumberOfPages();
  const stamp = new Date().toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
  for (let p = 1; p <= pages; p++) {
    doc.setPage(p);
    setDraw(LINE); doc.setLineWidth(0.6); doc.line(M, H - 38, W - M, H - 38);
    doc.setFont("helvetica", "normal"); doc.setFontSize(8); setText(MUTED);
    doc.text(`Team Pulse - Generated ${stamp}`, M, H - 24);
    doc.text(`Page ${p} of ${pages}`, W - M, H - 24, { align: "right" });
  }
  return doc.output("blob");
}

export function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url; a.download = filename;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1500);
}

export const safeName = (s: string) =>
  s.replace(/[^a-z0-9]+/gi, "-").replace(/^-+|-+$/g, "").toLowerCase() || "report";
