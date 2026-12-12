import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev: the API runs on :8000; the browser talks to Vite on :5173, which proxies /api (same-origin cookies).
export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: { "/api": { target: "http://127.0.0.1:8000", changeOrigin: false } } },
  preview: { port: 4173, proxy: { "/api": { target: "http://127.0.0.1:8000", changeOrigin: false } } },
  // assetsInlineLimit 0: no data: URLs, so the strict CSP (font-src 'self') works.
  build: { outDir: "dist", sourcemap: false, chunkSizeWarningLimit: 900, assetsInlineLimit: 0 },
});
