import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const FLASK = process.env.VITE_FLASK_URL || "http://127.0.0.1:5000";

const flaskProxy = {
  target: FLASK,
  changeOrigin: false,          // keep Host header → same-origin cookie behavior
  configure: (proxy) => {
    proxy.on("proxyReq", (req) => {
      req.removeHeader("origin");
    });
  },
};

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    strictPort: true,           // fail instead of silently moving to 5174/5175
    proxy: {
      "/api":   flaskProxy,
      "/oauth": flaskProxy,
    },
  },
  build: { sourcemap: true, target: "es2020" },
});