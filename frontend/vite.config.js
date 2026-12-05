import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

const apiTarget = process.env.BIOASTRA_API_TARGET || "http://127.0.0.1:8000";

// Dev forwards /api to FastAPI; prod serves frontend/dist from FastAPI.
export default defineConfig({
  plugins: [react()],
  test: { environment: "jsdom", globals: true, setupFiles: "./src/setup.js" },
  server: { proxy: { "/api": { target: apiTarget, changeOrigin: true }, "/dsn": { target: "https://eyes.nasa.gov", changeOrigin: true } } },
});
