import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import { MotionConfig } from "motion/react";
import App from "./App";
import { AppThemeProvider } from "./appearance/ThemeContext";
import { initTheme } from "./appearance/themes";
import "./index.css";

initTheme(); // apply the saved theme before the first paint

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <AppThemeProvider>
      <MotionConfig reducedMotion="user">
        <BrowserRouter>
          <App />
        </BrowserRouter>
      </MotionConfig>
    </AppThemeProvider>
  </React.StrictMode>
);
