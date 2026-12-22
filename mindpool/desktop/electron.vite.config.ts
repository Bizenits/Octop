/**
 * Build the Mindpool desktop client from the upstream Octop shell
 * (desktop/src): the main-process entry is ./main/entry.ts, and the shell's
 * user-visible names and logos carry the Mindpool brand (./brand-plugin.ts).
 *
 * Run from desktop/src so dependencies resolve there:
 *   npx electron-vite build --config ../../mindpool/desktop/electron.vite.config.ts
 */
import { resolve } from "node:path";
import upstream from "../../desktop/src/electron.vite.config";
import { mindpoolBrand } from "./brand-plugin";

const main = upstream.main ?? {};
const renderer = upstream.renderer ?? {};

export default {
  ...upstream,
  main: {
    ...main,
    plugins: [mindpoolBrand(), ...(main.plugins ?? [])],
    build: {
      ...main.build,
      rollupOptions: {
        ...main.build?.rollupOptions,
        input: { index: resolve(__dirname, "main/entry.ts") },
      },
    },
  },
  renderer: {
    ...renderer,
    plugins: [mindpoolBrand(), ...(renderer.plugins ?? [])],
  },
};
