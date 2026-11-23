import { createTheme } from "@mui/material/styles";
import { THEMES, ThemeDef } from "./appearance/themes";

/** MUI theme built from the selected app theme, so any MUI component matches the rest of the UI. */
export const buildMuiTheme = (t: ThemeDef) =>
  createTheme({
    palette: {
      mode: t.mode,
      primary: { main: t.accent500 },
      secondary: { main: t.accent400 },
      background: { default: t.bg, paper: t.surface },
      text: { primary: t.text[200], secondary: t.text[400] },
      divider: t.border,
    },
    shape: { borderRadius: 14 },
    typography: {
      fontFamily: 'Inter, ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif',
      h5: { fontWeight: 600, letterSpacing: -0.3 },
      h6: { fontWeight: 600 },
      button: { textTransform: "none", fontWeight: 600 },
    },
    components: {
      MuiPaper: { styleOverrides: { root: { backgroundImage: "none", border: `1px solid ${t.border}` } } },
    },
  });

/** Kept for any file that still imports { theme } */
export const theme = buildMuiTheme(THEMES.midnight);
