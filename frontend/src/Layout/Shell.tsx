import { ReactNode, useState } from "react";
import { NavLink, useLocation } from "react-router-dom";
import { motion } from "motion/react";
import {
  LayoutDashboard, Github, GitBranch, MessageSquare, Layers, Network,
  BarChart3, Bot, Settings, ChevronLeft, ChevronRight, LogOut, Plug,
} from "lucide-react";
import { JiraBell } from "../components/JiraBell";
import { logout } from "../api/endpoints";
import { ThemeSwitcher } from "../appearance/ThemeSwitcher";
import { THEME_KEY } from "../appearance/themes";

const GROUPS = [
  { label: "Workspace", items: [
    { to: "/overview", label: "Overview",     icon: LayoutDashboard },
    { to: "/unified",  label: "Unified View", icon: Network },
    { to: "/connect",  label: "Connect",      icon: Plug },
  ]},
  { label: "Platforms", items: [
    { to: "/jira",     label: "Jira",         icon: GitBranch },
    { to: "/github",   label: "GitHub",       icon: Github },
    { to: "/slack",    label: "Slack",        icon: MessageSquare },
    { to: "/clickup",  label: "ClickUp",      icon: Layers },
  ]},
  { label: "Insights", items: [
    { to: "/compare",  label: "Compare",      icon: BarChart3 },
    { to: "/ai",       label: "AI Reports",   icon: Bot },
  ]},
  { label: "Admin", items: [
    { to: "/settings", label: "Settings",     icon: Settings },
  ]},
];
const NAV = GROUPS.flatMap((g) => g.items);

export default function Shell({ children }: { children: ReactNode }) {
  const [collapsed, setCollapsed] = useState(false);
  const { pathname } = useLocation();
  const current = NAV.find((n) => pathname.startsWith(n.to));

  const onLogout = async () => {
    try { await logout(); } catch {}
    // keep the user's theme across logout; everything else is cleared as before
    let theme: string | null = null;
    try { theme = localStorage.getItem(THEME_KEY); } catch {}
    localStorage.clear();
    if (theme) { try { localStorage.setItem(THEME_KEY, theme); } catch {} }
    window.location.href = "/login";
  };

  return (
    <div className="flex min-h-screen bg-navy-900">
      {/* Sidebar */}
      <motion.aside
        animate={{ width: collapsed ? 88 : 288 }}
        transition={{ duration: 0.3, ease: [0.22, 1, 0.36, 1] }}
        style={{ backgroundImage: "linear-gradient(180deg, rgb(var(--accent-500) / 0.14) 0%, rgb(var(--accent-500) / 0.03) 38%, transparent 70%)" }}
        className="sticky top-0 z-10 flex h-screen shrink-0 flex-col border-r border-navy-600 bg-navy-800 backdrop-blur"
      >
        <div className={`flex items-center gap-3.5 px-6 py-6 ${collapsed ? "justify-center px-0" : ""}`}>
          <div className="grid h-11 w-11 shrink-0 place-items-center rounded-xl bg-gradient-to-br from-accent-400 to-accent-600 text-base font-black text-white shadow-lg shadow-accent-500/30">
            TP
          </div>
          {!collapsed && (
            <div className="leading-tight">
              <div className="text-base font-semibold text-slate-100">Team Pulse</div>
              <div className="text-[11px] font-medium uppercase tracking-[0.18em] text-slate-500">Enterprise</div>
            </div>
          )}
        </div>

        <nav className="flex flex-1 flex-col gap-5 overflow-y-auto px-4 pb-4 pt-1">
          {GROUPS.map((g) => (
            <div key={g.label}>
              {collapsed
                ? <div className="mx-3 mb-2 h-px bg-navy-600" />
                : <div className="mb-2 px-3 text-[11px] font-semibold uppercase tracking-[0.16em] text-slate-500">{g.label}</div>}
              <div className="flex flex-col gap-1">
                {g.items.map(({ to, label, icon: Icon }) => (
                  <NavLink
                    key={to}
                    to={to}
                    title={collapsed ? label : undefined}
                    className={({ isActive }) =>
                      `group relative flex items-center gap-3.5 rounded-xl px-3.5 py-3 text-[15px] transition-colors duration-200 ${collapsed ? "justify-center" : ""}
                       ${isActive ? "bg-accent-500/15 font-semibold text-accent-400 shadow-sm" : "text-slate-400 hover:bg-white/5 hover:text-slate-200"}`
                    }
                  >
                    {({ isActive }) => (
                      <>
                        {isActive && <span className="absolute -left-4 top-1/2 h-7 w-[4px] -translate-y-1/2 rounded-r-full bg-accent-500" />}
                        <Icon size={21} className="shrink-0" />
                        {!collapsed && <span className="truncate">{label}</span>}
                      </>
                    )}
                  </NavLink>
                ))}
              </div>
            </div>
          ))}
        </nav>

        <div className="flex flex-col gap-1 border-t border-navy-600 p-4">
          <button
            onClick={onLogout}
            className={`flex items-center gap-3.5 rounded-xl px-3.5 py-3 text-[15px] text-slate-400 transition-colors hover:bg-red-500/10 hover:text-red-400 ${collapsed ? "justify-center" : ""}`}
            title="Log out"
          >
            <LogOut size={21} className="shrink-0" />
            {!collapsed && <span>Log out</span>}
          </button>
          <button
            onClick={() => setCollapsed((c) => !c)}
            className={`flex items-center gap-3.5 rounded-xl px-3.5 py-3 text-[15px] text-slate-500 transition-colors hover:bg-white/5 hover:text-slate-200 ${collapsed ? "justify-center" : ""}`}
            aria-label="Toggle sidebar"
          >
            {collapsed ? <ChevronRight size={21} /> : <ChevronLeft size={21} />}
            {!collapsed && <span>Collapse</span>}
          </button>
        </div>
      </motion.aside>

      {/* Main */}
      <main className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex items-center justify-between gap-4 border-b border-navy-600 bg-navy-900/80 px-6 py-4 backdrop-blur">
          <div className="min-w-0">
            <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Team Pulse · Enterprise Analytics</div>
            <h1 className="truncate text-lg font-semibold tracking-tight text-slate-100">{current?.label ?? "Dashboard"}</h1>
          </div>
          <div className="flex shrink-0 items-center gap-3">
            <ThemeSwitcher />
            <JiraBell />
          </div>
        </header>
        <div
          className="mx-auto w-full max-w-[1400px] flex-1 px-6 py-8"
          style={{ backgroundImage: "radial-gradient(70rem 36rem at 100% -10%, rgb(var(--accent-500) / 0.12), transparent 60%), radial-gradient(50rem 30rem at 0% 110%, rgb(var(--accent-500) / 0.06), transparent 60%)" }}
        >
          {children}
        </div>
      </main>
    </div>
  );
}
