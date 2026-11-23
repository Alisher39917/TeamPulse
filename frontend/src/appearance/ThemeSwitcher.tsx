import { useEffect, useRef, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import { Check, ChevronDown, Palette } from "lucide-react";
import { useAppTheme } from "./ThemeContext";
import type { ThemeDef } from "./themes";

const swatch = (t: ThemeDef) => ({ background: `linear-gradient(135deg, ${t.bg} 0%, ${t.surface} 45%, ${t.accent500} 46%, ${t.accent400} 100%)` });

/** Header theme picker: shows the current theme, opens a menu with all themes. */
export function ThemeSwitcher() {
  const { theme, themes, setTheme } = useAppTheme();
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", away); document.removeEventListener("keydown", esc); };
  }, [open]);

  return (
    <div ref={box} className="relative">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-haspopup="menu"
        aria-expanded={open}
        className="flex items-center gap-2.5 rounded-xl border border-navy-600 bg-navy-800/80 py-1.5 pl-2 pr-2.5 text-sm text-slate-300 transition hover:border-accent-500/50 hover:text-slate-100"
      >
        <span className="h-6 w-6 rounded-lg border border-navy-600" style={swatch(theme)} />
        <span className="hidden font-medium sm:inline">{theme.name}</span>
        <ChevronDown size={15} className={`text-slate-500 transition-transform ${open ? "rotate-180" : ""}`} />
      </button>

      <AnimatePresence>
        {open && (
          <motion.div
            role="menu"
            initial={{ opacity: 0, y: -6, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: -6, scale: 0.98 }}
            transition={{ duration: 0.16 }}
            className="absolute right-0 z-50 mt-2 w-72 origin-top-right rounded-2xl border border-navy-600 bg-navy-800 p-2 shadow-card"
          >
            <div className="flex items-center gap-2 px-2.5 pb-2 pt-1.5 text-[11px] font-semibold uppercase tracking-[0.16em] text-slate-500">
              <Palette size={13} /> Appearance
            </div>
            {themes.map((t) => {
              const active = t.id === theme.id;
              return (
                <button
                  key={t.id}
                  role="menuitemradio"
                  aria-checked={active}
                  onClick={() => { setTheme(t.id); setOpen(false); }}
                  className={`flex w-full items-center gap-3 rounded-xl px-2.5 py-2 text-left transition-colors ${active ? "bg-accent-500/15" : "hover:bg-white/5"}`}
                >
                  <span className="h-9 w-9 shrink-0 rounded-lg border border-navy-600" style={swatch(t)} />
                  <span className="min-w-0 flex-1">
                    <span className={`block text-sm font-semibold ${active ? "text-accent-400" : "text-slate-200"}`}>{t.name}</span>
                    <span className="block truncate text-xs text-slate-500">{t.mode === "light" ? "Light" : "Dark"} · {t.blurb.split(".")[0]}</span>
                  </span>
                  {active && <Check size={16} className="shrink-0 text-accent-400" />}
                </button>
              );
            })}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
