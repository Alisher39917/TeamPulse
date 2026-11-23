import { useEffect, useState } from "react";
import { motion, AnimatePresence } from "motion/react";
import { Bell } from "lucide-react";
import { jiraNotifications } from "../api/endpoints";

type Note = { id: string; summary: string; status: string; assignee: string; time: string; type: string };

export function JiraBell() {
  const [notes, setNotes] = useState<Note[]>([]);
  const [open, setOpen] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    const creds = (() => { try { return JSON.parse(localStorage.getItem("tp_jira") || "{}"); } catch { return {}; } })();
    if (!creds.email || !creds.token || !creds.domain || !creds.project) return;
    jiraNotifications({
      jiraEmail: creds.email, jiraToken: creds.token,
      jiraDomain: creds.domain, project: creds.project,
    }).then((r) => {
      if (!r.ok) setErr(r.error); else setNotes(r.data.notifications);
    });
  }, []);

  if (notes.length === 0 && !err) return null;

  return (
    <div className="relative">
      <button onClick={() => setOpen((o) => !o)}
        className="relative rounded-xl p-2 text-slate-400 hover:bg-white/5 hover:text-slate-200"
        aria-label="Jira notifications">
        <Bell size={18} />
        {notes.length > 0 && (
          <span className="absolute -right-0.5 -top-0.5 grid h-4 min-w-4 place-items-center rounded-full bg-red-500 px-1 text-[10px] font-bold text-white">
            {notes.length > 9 ? "9+" : notes.length}
          </span>
        )}
      </button>
      <AnimatePresence>
        {open && (
          <motion.div
            initial={{ opacity: 0, y: -8, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: -6, scale: 0.98 }}
            transition={{ duration: 0.2, ease: [0.22, 1, 0.36, 1] }}
            className="absolute right-0 top-11 z-50 w-80 rounded-2xl border border-navy-600 bg-navy-800 p-3 shadow-card">
            {err ? (
              <div className="p-3 text-sm text-red-300">{err}</div>
            ) : (
              <ul className="max-h-96 overflow-auto divide-y divide-navy-600">
                {notes.map((n) => (
                  <li key={n.id} className="py-2 text-xs">
                    <div className="flex justify-between gap-2">
                      <span className="truncate text-slate-200">{n.summary}</span>
                      <span className="shrink-0 text-slate-500">{n.time}</span>
                    </div>
                    <div className="text-slate-500">{n.assignee} · {n.status} · {n.type}</div>
                  </li>
                ))}
              </ul>
            )}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}