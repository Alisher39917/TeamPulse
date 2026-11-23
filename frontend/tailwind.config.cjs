/** @type {import('tailwindcss').Config} */
// Colours come from CSS variables that src/appearance/themes.ts sets on <html>,
// so every existing class (bg-navy-800, text-slate-300, bg-accent-500/15 ...) follows the selected theme.
/** @type {import('tailwindcss').Config} */
// Colours come from CSS variables that src/appearance/themes.ts sets on <html>,
// so every existing class (bg-navy-800, text-slate-300, bg-accent-500/15 ...) follows the selected theme.
const v = (name) => `rgb(var(--${name}) / <alpha-value>)`;

module.exports = {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        navy: { 900: v("navy-900"), 800: v("navy-800"), 700: v("navy-700"), 600: v("navy-600") },
        accent: { 400: v("accent-400"), 500: v("accent-500"), 600: v("accent-600") },
        slate: {
          100: v("slate-100"), 200: v("slate-200"), 300: v("slate-300"), 400: v("slate-400"),
          500: v("slate-500"), 600: v("slate-600"), 700: v("slate-700"),
        },
      },
      boxShadow: { card: "var(--shadow-card)" },
    },
  },
  plugins: [],
};