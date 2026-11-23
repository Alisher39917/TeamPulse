// Place at: src/pages/settings/DB.tsx   (replaces the old DB.tsx)
import { useEffect, useMemo, useState } from "react";
import { ChevronLeft, ChevronRight, ChevronsLeft, ChevronsRight, Copy, Database, Download, Loader2, RefreshCw, Search, X } from "lucide-react";
import { dbExport, dbRows, dbTables, DbRows, DbTable } from "../../api/db";
import { downloadBlob } from "../../lib/reportPdf";
import { Card } from "../../components/ui/Card";

const SIZES = [25, 50, 100, 250, 500];
const HIDDEN = "\u2022\u2022\u2022\u2022\u2022\u2022\u2022\u2022";

export default function DBTab() {
  const [tables, setTables] = useState<DbTable[] | null>(null);
  const [selected, setSelected] = useState("");
  const [page, setPage] = useState(0);
  const [size, setSize] = useState(50);
  const [order, setOrder] = useState<"desc" | "asc">("desc");
  const [searchInput, setSearchInput] = useState("");
  const [search, setSearch] = useState("");
  const [data, setData] = useState<DbRows | null>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState("");
  const [exporting, setExporting] = useState("");
  const [cell, setCell] = useState<{ col: string; value: string } | null>(null);
  const [copied, setCopied] = useState(false);

  const loadTables = () =>
    dbTables().then((r) => {
      if (r.ok) setTables(r.data.tables); else { setErr(r.error); setTables([]); }
    });
  useEffect(() => { loadTables(); }, []);

  // search is sent to the server after a short pause so every row of the table is searched, not just this page
  useEffect(() => {
    const t = setTimeout(() => { setSearch(searchInput.trim()); setPage(0); }, 350);
    return () => clearTimeout(t);
  }, [searchInput]);

  const loadRows = () => {
    if (!selected) return;
    setLoading(true); setErr("");
    dbRows({ table: selected, limit: size, offset: page * size, search, order }).then((r) => {
      setLoading(false);
      if (r.ok) setData(r.data); else setErr(r.error);
    });
  };
  useEffect(loadRows, [selected, page, size, search, order]);

  const pick = (name: string) => { setSelected(name); setPage(0); setSearchInput(""); setSearch(""); setData(null); };

  const totalRows = useMemo(() => (tables || []).reduce((a, t) => a + t.rows, 0), [tables]);
  const pages = data ? Math.max(1, Math.ceil(data.total / size)) : 1;
  const from = data && data.total ? page * size + 1 : 0;
  const to = data ? Math.min((page + 1) * size, data.total) : 0;

  const exportIt = async (table?: string) => {
    setExporting(table || "all"); setErr("");
    try {
      downloadBlob(await dbExport(table), table ? `${table}.csv` : "team-pulse-database.zip");
    } catch { setErr("Export failed. Check that the backend is running and you are logged in."); }
    setExporting("");
  };

  const pretty = (v: string) => {
    if (/^\s*[{[]/.test(v)) { try { return JSON.stringify(JSON.parse(v), null, 2); } catch { /* not JSON */ } }
    return v;
  };
  const copy = async (v: string) => { await navigator.clipboard.writeText(v); setCopied(true); setTimeout(() => setCopied(false), 1200); };

  return (
    <div className="grid gap-5">
      <Card>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-accent-500/15 text-accent-400"><Database size={18} /></div>
            <div>
              <div className="text-sm font-semibold text-slate-100">Database</div>
              <div className="text-xs text-slate-500">
                {tables ? `${tables.length} tables · ${totalRows.toLocaleString()} rows in total` : "Loading…"} · read-only
              </div>
            </div>
          </div>
          <div className="flex gap-2">
            <button onClick={loadTables} className="flex items-center gap-2 rounded-xl bg-navy-700 px-3 py-2 text-xs font-semibold text-slate-200 hover:bg-navy-600">
              <RefreshCw size={13} /> Refresh
            </button>
            <button onClick={() => exportIt()} disabled={!!exporting}
              className="flex items-center gap-2 rounded-xl bg-accent-500 px-3 py-2 text-xs font-semibold text-white hover:bg-accent-600 disabled:opacity-60">
              {exporting === "all" ? <Loader2 size={13} className="animate-spin" /> : <Download size={13} />} Export everything (ZIP)
            </button>
          </div>
        </div>

        <div className="mt-4 grid grid-cols-2 gap-2 md:grid-cols-3 xl:grid-cols-4">
          {(tables || []).map((t) => (
            <button key={t.name} onClick={() => pick(t.name)}
              className={`rounded-lg px-3 py-2 text-left text-xs transition-colors ${selected === t.name ? "bg-accent-500/15 text-accent-400 ring-1 ring-accent-500/40" : "bg-navy-900/40 text-slate-300 hover:bg-navy-700"}`}>
              <div className="truncate font-semibold">{t.name}</div>
              <div className="text-slate-500">{t.rows.toLocaleString()} rows · {t.columns} columns</div>
            </button>
          ))}
        </div>
      </Card>

      {err && <div className="rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-300">{err}</div>}
      {!selected && tables && tables.length > 0 && (
        <div className="py-10 text-center text-sm text-slate-500">Select a table above to browse all of its data.</div>
      )}

      {selected && (
        <Card>
          <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
            <div>
              <div className="text-sm font-semibold text-slate-100">{selected}</div>
              <div className="text-xs text-slate-500">
                {data ? `${data.total.toLocaleString()} ${search ? "matching " : ""}rows${data.total ? ` · showing ${from.toLocaleString()}–${to.toLocaleString()}` : ""}` : "Loading…"}
                {data && data.hidden_columns.length > 0 && <span className="ml-2 text-amber-400">Hidden for security: {data.hidden_columns.join(", ")}</span>}
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <div className="relative">
                <Search size={13} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" />
                <input className="input !py-1.5 !pl-8 text-xs" placeholder="Search all rows" value={searchInput} onChange={(e) => setSearchInput(e.target.value)} />
              </div>
              <select className="input !w-auto !py-1.5 text-xs" value={size} onChange={(e) => { setSize(Number(e.target.value)); setPage(0); }}>
                {SIZES.map((n) => <option key={n} value={n}>{n} rows / page</option>)}
              </select>
              <select className="input !w-auto !py-1.5 text-xs" value={order} onChange={(e) => { setOrder(e.target.value as any); setPage(0); }}>
                <option value="desc">Newest first</option>
                <option value="asc">Oldest first</option>
              </select>
              <button onClick={() => exportIt(selected)} disabled={!!exporting}
                className="flex items-center gap-2 rounded-lg bg-navy-700 px-3 py-1.5 text-xs font-semibold text-slate-200 hover:bg-navy-600 disabled:opacity-60">
                {exporting === selected ? <Loader2 size={13} className="animate-spin" /> : <Download size={13} />} CSV (all rows)
              </button>
            </div>
          </div>

          <div className={`relative overflow-auto rounded-lg border border-navy-600 ${loading ? "opacity-60" : ""}`} style={{ maxHeight: "65vh" }}>
            {data && (
              <table className="w-full text-xs">
                <thead className="sticky top-0 z-10 bg-navy-900 text-slate-400">
                  <tr>
                    <th className="px-2 py-2 text-right font-medium text-slate-600">#</th>
                    {data.columns.map((c) => <th key={c} className="whitespace-nowrap px-3 py-2 text-left font-semibold">{c}</th>)}
                  </tr>
                </thead>
                <tbody className="divide-y divide-navy-600">
                  {data.rows.map((row, i) => (
                    <tr key={i} className="hover:bg-white/5">
                      <td className="px-2 py-1.5 text-right text-slate-600">{data.offset + i + 1}</td>
                      {row.map((v, j) => (
                        <td key={j} onClick={() => v && setCell({ col: data.columns[j], value: v })}
                            title={v ? "Click to view the full value" : ""}
                            className={`max-w-[260px] truncate px-3 py-1.5 font-mono ${v ? "cursor-pointer" : ""} ${v === HIDDEN ? "text-slate-600" : "text-slate-300"}`}>
                          {v}
                        </td>
                      ))}
                    </tr>
                  ))}
                  {data.rows.length === 0 && (
                    <tr><td colSpan={data.columns.length + 1} className="py-10 text-center text-slate-500">{search ? "No rows match your search." : "This table is empty."}</td></tr>
                  )}
                </tbody>
              </table>
            )}
            {loading && !data && <div className="flex items-center gap-2 p-6 text-sm text-slate-500"><Loader2 size={15} className="animate-spin" /> Loading rows…</div>}
          </div>

          <div className="mt-3 flex flex-wrap items-center justify-between gap-3 text-xs text-slate-500">
            <span>Page {page + 1} of {pages.toLocaleString()}</span>
            <div className="flex items-center gap-1">
              {([[ChevronsLeft, () => setPage(0), page === 0], [ChevronLeft, () => setPage((p) => p - 1), page === 0],
                 [ChevronRight, () => setPage((p) => p + 1), page + 1 >= pages], [ChevronsRight, () => setPage(pages - 1), page + 1 >= pages]] as const)
                .map(([Icon, fn, off], k) => (
                  <button key={k} onClick={fn} disabled={off} className="rounded-lg bg-navy-700 p-1.5 text-slate-200 hover:bg-navy-600 disabled:opacity-40"><Icon size={14} /></button>
                ))}
            </div>
          </div>
        </Card>
      )}

      {cell && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4" onClick={() => setCell(null)}>
          <div className="flex max-h-[88vh] w-full max-w-3xl flex-col rounded-2xl border border-navy-600 bg-navy-900 p-5 shadow-2xl" onClick={(e) => e.stopPropagation()}>
            <div className="mb-3 flex items-center justify-between">
              <div className="text-sm font-semibold text-slate-100">{selected} · <span className="text-accent-400">{cell.col}</span></div>
              <div className="flex items-center gap-3">
                <button onClick={() => copy(cell.value)} className="flex items-center gap-1.5 text-xs text-slate-400 hover:text-white"><Copy size={13} /> {copied ? "Copied" : "Copy"}</button>
                <button onClick={() => setCell(null)} className="text-slate-400 hover:text-white"><X size={18} /></button>
              </div>
            </div>
            <pre className="overflow-auto whitespace-pre-wrap break-words rounded-lg bg-navy-800/60 p-4 font-mono text-xs text-slate-200">{pretty(cell.value)}</pre>
          </div>
        </div>
      )}
    </div>
  );
}
