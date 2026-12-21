/**
 * Build the Mindpool desktop client from the upstream Octop shell
 * (desktop/src) with one change: the main-process entry is ./main/entry.ts.
 *
 * Run from desktop/src so dependencies resolve there:
 *   npx electron-vite build --config ../../mindpool/desktop/electron.vite.config.ts
 */
import { resolve } from "node:path";
import upstream from "../../desktop/src/electron.vite.config";

const main = upstream.main ?? {};

export default {
  ...upstream,
  main: {
    ...main,
    build: {
      ...main.build,
      rollupOptions: {
        ...main.build?.rollupOptions,
        input: { index: resolve(__dirname, "main/entry.ts") },
      },
    },
  },
};
