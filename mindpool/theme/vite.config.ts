import path from "node:path";
import { defineConfig, type PluginOption, type UserConfig } from "vite";
import dashboardConfig from "../../dashboard/vite.config";
import { DASHBOARD_DIR, THEME_DIR, mindpoolOverlay } from "./overlayPlugin";

/**
 * Builds the Mindpool task-workbench theme from the upstream dashboard.
 * Output: mindpool/theme/build/mindpool-workbench/dist (+ theme.json beside it).
 */
function dropPwa(plugins: PluginOption[] | undefined): PluginOption[] {
  const out: PluginOption[] = [];
  for (const plugin of plugins ?? []) {
    if (Array.isArray(plugin)) {
      out.push(...dropPwa(plugin));
      continue;
    }
    const name =
      plugin && typeof plugin === "object" && "name" in plugin
        ? String(plugin.name)
        : "";
    // Themes must not register a site-wide service worker (docs/themes.md).
    if (name.startsWith("vite-plugin-pwa")) continue;
    out.push(plugin);
  }
  return out;
}

export default defineConfig(async (env) => {
  const factory = dashboardConfig as unknown as (
    e: typeof env,
  ) => UserConfig | Promise<UserConfig>;
  const base = await factory(env);
  return {
    ...base,
    root: DASHBOARD_DIR,
    envDir: DASHBOARD_DIR,
    publicDir: path.join(DASHBOARD_DIR, "public"),
    plugins: [mindpoolOverlay(), ...dropPwa(base.plugins)],
    build: {
      ...base.build,
      outDir: path.join(THEME_DIR, "build/mindpool-workbench/dist"),
      emptyOutDir: true,
    },
    server: {
      ...base.server,
      fs: { allow: [DASHBOARD_DIR, THEME_DIR] },
    },
  } satisfies UserConfig;
});
