import { motion } from "motion/react";
import { staggerItem } from "../../animations";
import { ReactNode } from "react";

export function Card({ title, children, action, className = "" }: {
  title?: string; children: ReactNode; action?: ReactNode; className?: string;
}) {
  return (
    <motion.div
      variants={staggerItem}
      whileHover={{ y: -2 }}
      className={`rounded-2xl border border-navy-600 bg-navy-800/90 p-5 shadow-card transition-colors hover:border-accent-500/30 ${className}`}
    >
      {(title || action) && (
        <div className="mb-4 flex items-center justify-between gap-3">
          {title && <h3 className="text-[13px] font-semibold tracking-wide text-slate-200">{title}</h3>}
          {action}
        </div>
      )}
      {children}
    </motion.div>
  );
}
