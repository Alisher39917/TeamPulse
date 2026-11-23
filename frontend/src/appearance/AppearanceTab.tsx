import { Check } from "lucide-react";
import { Card } from "../components/ui/Card";
import { useAppTheme } from "./ThemeContext";
import type { ThemeDef } from "./themes";

/** Mini dashboard drawn with the theme's own colours so users see exactly what they get. */
function Preview({ t }: { t: ThemeDef }) {
  return (
    <div className="flex h-28 overflow-hidden rounded-xl border" style={{ background: t.bg, borderColor: t.border }}>
      <div className="w-1/4 space-y-1.5 border-r p-2" style={{ background: t.surface, borderColor: t.border }}>
        <div className="h-2 w-3/4 rounded" style={{ background: t.accent500 }} />
        <div className="h-1.5 w-full rounded" style={{ background: t.raised }} />
        <div className="h-1.5 w-2/3 rounded" style={{ background: t.raised }} />
        <div className="h-1.5 w-5/6 rounded" style={{ background: t.raised }} />
      </div>
      <div className="flex-1 space-y-2 p-2">
        <div className="flex gap-1.5">
          {[0, 1, 2].map((i) => (
            <div key={i} className="h-8 flex-1 rounded-md border p-1" style={{ background: t.surface, borderColor: t.border }}>
              <div className="h-1 w-1/2 rounded" style={{ background: t.text[500] }} />
              <div className="mt-1.5 h-2 w-2/3 rounded" style={{ background: i === 0 ? t.accent400 : t.text[300] }} />
            </div>
          ))}
        </div>
        <div className="flex h-12 items-end gap-1 rounded-md border p-1.5" style={{ background: t.surface, borderColor: t.border }}>
          {[40, 65, 50, 80, 60, 90, 70].map((h, i) => (
            <div key={i} className="flex-1 rounded-sm" style={{ height: `${h}%`, background: i % 2 ? t.accent400 : t.accent500 }} />
          ))}
        </div>
      </div>
    </div>
  );
}

export default function AppearanceTab() {
  const { theme, themes, setTheme } = useAppTheme();
  return (
    <div className="grid gap-5">
      <Card title="Theme">
        <p className="mb-4 text-sm text-slate-400">
          Choose how Team Pulse looks. Your choice is saved in this browser and applies to every page, chart and dialog.
        </p>
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          {themes.map((t) => {
            const active = t.id === theme.id;
            return (
              <button
                key={t.id}
                type="button"
                onClick={() => setTheme(t.id)}
                aria-pressed={active}
                className={`rounded-2xl border p-3 text-left transition ${
                  active ? "border-accent-500 ring-2 ring-accent-500/30" : "border-navy-600 hover:border-accent-500/50"
                }`}
              >
                <Preview t={t} />
                <div className="mt-3 flex items-center justify-between">
                  <span className="text-sm font-semibold text-slate-200">{t.name}</span>
                  {active && (
                    <span className="grid h-5 w-5 place-items-center rounded-full bg-accent-500 text-white"><Check size={12} /></span>
                  )}
                </div>
                <p className="mt-1 text-xs text-slate-500">{t.blurb}</p>
                <div className="mt-2.5 flex gap-1">
                  {t.palette.slice(0, 5).map((c) => <span key={c} className="h-2 flex-1 rounded-full" style={{ background: c }} />)}
                </div>
              </button>
            );
          })}
        </div>
      </Card>
    </div>
  );
}
