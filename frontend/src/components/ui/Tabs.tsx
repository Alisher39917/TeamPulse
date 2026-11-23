import { motion } from "motion/react";

export function Tabs<K extends string>({
  tabs, active, onChange,
}: { tabs: { key: K; label: string }[]; active: K; onChange: (k: K) => void }) {
  return (
    <div className="mb-5 flex flex-wrap gap-1 border-b border-navy-600">
      {tabs.map((t) => (
        <button key={t.key} onClick={() => onChange(t.key)}
          className={`relative -mb-px px-4 py-2 text-sm transition-colors ${
            active === t.key ? "text-accent-400" : "text-slate-400 hover:text-slate-200"
          }`}>
          {t.label}
          {active === t.key && (
            <motion.div layoutId="tab-underline"
              className="absolute inset-x-2 -bottom-px h-0.5 rounded-full bg-accent-500" />
          )}
        </button>
      ))}
    </div>
  );
}