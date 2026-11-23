/**
 * Single source of truth for every colour in the app.
 * Each theme is applied as CSS variables on <html> (see applyTheme), and tailwind.config.js reads those
 * variables, so existing classes like bg-navy-800 / text-slate-300 / bg-accent-500 follow the theme
 * without editing every component.
 */
export type ThemeId = "midnight" | "daylight" | "aurora" | "emerald";

export type ThemeDef = {
  id: ThemeId;
  name: string;
  blurb: string;
  mode: "dark" | "light";
  bg: string;        // page background            -> navy-900
  surface: string;   // cards, sidebar             -> navy-800
  raised: string;    // inputs, chips, hover       -> navy-700
  border: string;    // borders, dividers          -> navy-600
  accent400: string; // accent text / links
  accent500: string; // buttons, active states
  accent600: string; // button hover
  text: { 100: string; 200: string; 300: string; 400: string; 500: string; 600: string; 700: string };
  palette: string[]; // chart series colours (first = primary, follows the accent)
  shadow: string;    // card shadow
};

export const THEMES: Record<ThemeId, ThemeDef> = {
  midnight: {
    id: "midnight", name: "Midnight", blurb: "Deep navy with a blue accent. The classic dark look.", mode: "dark",
    bg: "#0b1220", surface: "#0f172a", raised: "#16213a", border: "#1f2d4a",
    accent400: "#60a5fa", accent500: "#3b82f6", accent600: "#2563eb",
    text: { 100: "#f1f5f9", 200: "#e2e8f0", 300: "#cbd5e1", 400: "#94a3b8", 500: "#7587a3", 600: "#475569", 700: "#334155" },
    palette: ["#3b82f6", "#10b981", "#ec4899", "#8b5cf6", "#f59e0b", "#22d3ee", "#64748b"],
    shadow: "0 10px 30px -12px rgba(2,6,23,.6)",
  },
  daylight: {
    id: "daylight", name: "Daylight", blurb: "Bright and clean. Best for well-lit offices and screenshots.", mode: "light",
    bg: "#eef3f9", surface: "#ffffff", raised: "#f1f5f9", border: "#d5deea",
    accent400: "#1d4ed8", accent500: "#2563eb", accent600: "#1d4ed8",
    text: { 100: "#0f172a", 200: "#1e293b", 300: "#334155", 400: "#475569", 500: "#64748b", 600: "#94a3b8", 700: "#cbd5e1" },
    palette: ["#2563eb", "#059669", "#db2777", "#7c3aed", "#d97706", "#0891b2", "#64748b"],
    shadow: "0 1px 2px rgba(15,23,42,.06), 0 10px 28px -14px rgba(15,23,42,.18)",
  },
  aurora: {
    id: "aurora", name: "Aurora", blurb: "Rich violet dark theme with a purple accent.", mode: "dark",
    bg: "#110b20", surface: "#1a1230", raised: "#261b45", border: "#382a62",
    accent400: "#c4b5fd", accent500: "#8b5cf6", accent600: "#7c3aed",
    text: { 100: "#f5f3ff", 200: "#ede9fe", 300: "#d6cff0", 400: "#aca2cf", 500: "#8478ad", 600: "#5f5584", 700: "#433a63" },
    palette: ["#a78bfa", "#34d399", "#f472b6", "#60a5fa", "#fbbf24", "#22d3ee", "#94a3b8"],
    shadow: "0 10px 32px -12px rgba(6,0,24,.7)",
  },
  emerald: {
    id: "emerald", name: "Emerald", blurb: "Deep forest green dark theme with an emerald accent.", mode: "dark",
    bg: "#06140e", surface: "#0a1f16", raised: "#10291d", border: "#1c4030",
    accent400: "#34d399", accent500: "#059669", accent600: "#047857",
    text: { 100: "#ecfdf5", 200: "#d1fae5", 300: "#b4dcc9", 400: "#8bbaa4", 500: "#5f9179", 600: "#46715c", 700: "#314f41" },
    palette: ["#34d399", "#38bdf8", "#f472b6", "#a78bfa", "#fbbf24", "#22d3ee", "#94a3b8"],
    shadow: "0 10px 30px -12px rgba(0,12,6,.7)",
  },
};

export const THEME_LIST: ThemeDef[] = [THEMES.midnight, THEMES.daylight, THEMES.aurora, THEMES.emerald];
export const DEFAULT_THEME: ThemeId = "midnight";
export const THEME_KEY = "tp_theme";   // also preserved by the logout handler in Shell.tsx

/** "#0b1220" -> "11 18 32" (the space-separated form Tailwind needs for opacity modifiers) */
const triplet = (hex: string) => {
  const h = hex.replace("#", "");
  return [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16)).join(" ");
};

export function applyTheme(t: ThemeDef, animate = false) {
  const root = document.documentElement;
  if (animate) {
    // Smoothly cross-fade every colour for a moment (class is removed again so normal hover/transform behaviour is untouched)
    root.classList.add("theme-anim");
    window.setTimeout(() => root.classList.remove("theme-anim"), 500);
  }
  const set = (k: string, v: string) => root.style.setProperty(k, v);
  set("--navy-900", triplet(t.bg));
  set("--navy-800", triplet(t.surface));
  set("--navy-700", triplet(t.raised));
  set("--navy-600", triplet(t.border));
  set("--accent-400", triplet(t.accent400));
  set("--accent-500", triplet(t.accent500));
  set("--accent-600", triplet(t.accent600));
  (Object.keys(t.text) as unknown as (keyof ThemeDef["text"])[]).forEach((k) => set(`--slate-${k}`, triplet(t.text[k])));
  set("--shadow-card", t.shadow);
  root.dataset.theme = t.id;
  root.dataset.mode = t.mode;
  root.style.colorScheme = t.mode;   // native date pickers, scrollbars, form controls

  if (import.meta.env.DEV) {
    console.debug(`[theme] applied → ${t.id}`, {
      "--navy-900": triplet(t.bg),
      "--navy-800": triplet(t.surface),
      "--accent-500": triplet(t.accent500),
    });
  }
}
export function getStoredThemeId(): ThemeId {
  try {
    const v = localStorage.getItem(THEME_KEY) as ThemeId | null;
    if (v && THEMES[v]) return v;
  } catch { /* storage blocked: fall back to default */ }
  return DEFAULT_THEME;
}

/** Call once before React renders so the first paint already uses the saved theme (no flash). */
export function initTheme() {
  applyTheme(THEMES[getStoredThemeId()]);
}
