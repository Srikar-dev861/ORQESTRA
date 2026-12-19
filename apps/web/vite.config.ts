import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The dev server proxies /api to FastAPI, so the browser talks to one origin.
// API_PROXY_TARGET lets Docker Compose point it at the api container.
const target = process.env.API_PROXY_TARGET ?? "http://localhost:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { "/api": target, "/demo": target },
  },
  // Hosted deploys serve the built bundle with `vite preview` behind the platform's domain.
  preview: {
    proxy: { "/api": target, "/demo": target },
    allowedHosts: true,
  },
});
