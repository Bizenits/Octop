/// <reference types="vitest" />
import path from "node:path";
import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";
import { DASHBOARD_DIR, THEME_DIR, mindpoolOverlay } from "./overlayPlugin";

export default defineConfig({
  root: THEME_DIR,
  plugins: [mindpoolOverlay(), react()],
  resolve: {
    alias: { "@": path.join(DASHBOARD_DIR, "src") },
    dedupe: ["react", "react-dom"],
  },
  server: { fs: { allow: [DASHBOARD_DIR, THEME_DIR] } },
  define: { BASE_URL: JSON.stringify(""), MOBILE: false },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: [path.join(DASHBOARD_DIR, "src/test/setup.ts")],
    css: false,
    include: [
      "src/**/*.test.ts",
      "src/**/*.test.tsx",
      "overlay/**/*.test.ts",
      "overlay/**/*.test.tsx",
    ],
  },
});
