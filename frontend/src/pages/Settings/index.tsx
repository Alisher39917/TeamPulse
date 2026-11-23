import { useState } from "react";
import { motion } from "motion/react";
import CriteriaTab from "./Criteria";
import TargetsTab from "./Targets";
import HistoryTab from "./History";
import DBTab from "./DB";
import BackfillTab from "./Backfill"; // Added in Module 4
import { staggerList } from "../../animations";
import AppearanceTab from "../../appearance/AppearanceTab";
const TABS = [
  ["criteria", "Criteria"],
  ["targets", "Targets"],
  ["history", "History"],
  ["db", "Database"],
  ["backfill", "Backfill"],
  ["appearance", "Appearance"],
] as const;

export default function SettingsPage() {
  // This is the line that was missing! It declares the 'tab' variable.
  const [tab, setTab] = useState<typeof TABS[number][0]>("criteria");

  return (
    <motion.section variants={staggerList} initial="initial" animate="animate">
      <header className="mb-6">
        <h2 className="text-2xl font-semibold tracking-tight">Settings</h2>
      </header>

      <div className="mb-5 flex gap-2 border-b border-navy-600">
        {TABS.map(([k, label]) => (
          <button key={k} onClick={() => setTab(k)}
            className={`-mb-px border-b-2 px-4 py-2 text-sm transition ${tab === k ? "border-accent-500 text-accent-400" : "border-transparent text-slate-400 hover:text-slate-200"}`}>
            {label}
          </button>
        ))}
      </div>

      <motion.div key={tab} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.25 }}>
        {tab === "criteria" && <CriteriaTab />}
        {tab === "targets" && <TargetsTab />}
        {tab === "history" && <HistoryTab />}
        {tab === "db" && <DBTab />}
        {tab === "backfill" && <BackfillTab />}
        {tab === "appearance" && <AppearanceTab />}
      </motion.div>
    </motion.section>
  );
}