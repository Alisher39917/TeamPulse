import { createContext, ReactNode, useCallback, useContext, useLayoutEffect, useMemo, useRef, useState } from "react";
import { CssBaseline, ThemeProvider as MuiThemeProvider } from "@mui/material";
import { buildMuiTheme } from "../theme";
import { THEMES, THEME_KEY, THEME_LIST, ThemeDef, ThemeId, applyTheme, getStoredThemeId } from "./themes";

type Ctx = { theme: ThemeDef; themes: ThemeDef[]; setTheme: (id: ThemeId) => void };
const ThemeCtx = createContext<Ctx>({ theme: THEMES.midnight, themes: THEME_LIST, setTheme: () => {} });

export function AppThemeProvider({ children }: { children: ReactNode }) {
  const [id, setId] = useState<ThemeId>(getStoredThemeId);
  const theme = THEMES[id];
  const muiTheme = useMemo(() => buildMuiTheme(theme), [theme]);
  const first = useRef(true);

  // First run: apply silently (initTheme already did). Later runs: cross-fade the whole UI.
  useLayoutEffect(() => {
    applyTheme(theme, !first.current);
    first.current = false;
  }, [theme]);

  const setTheme = useCallback((next: ThemeId) => {
    setId(next);
    try { localStorage.setItem(THEME_KEY, next); } catch { /* ignore */ }
  }, []);

  return (
    <ThemeCtx.Provider value={{ theme, themes: THEME_LIST, setTheme }}>
      <MuiThemeProvider theme={muiTheme}>
        <CssBaseline />
        {children}
      </MuiThemeProvider>
    </ThemeCtx.Provider>
  );
}

export const useAppTheme = () => useContext(ThemeCtx);

/** Colours for Recharts (it needs real values, not Tailwind classes). Re-renders when the theme changes. */
export function useChartTheme() {
  const { theme: t } = useAppTheme();
  return useMemo(() => ({
    grid: t.border,
    axis: t.text[500],
    text: t.text[300],
    palette: t.palette,
    accent: t.accent500,
    cursor: t.mode === "light" ? "rgba(15,23,42,.05)" : "rgba(255,255,255,.05)",
    tooltip: {
      background: t.surface, border: `1px solid ${t.border}`, borderRadius: 10,
      color: t.text[100], fontSize: 12, boxShadow: t.shadow,
    } as React.CSSProperties,
    item: { color: t.text[200] } as React.CSSProperties,
  }), [t]);
}
