import path from "node:path";
import type { Plugin } from "vite";

/**
 * Mindpool builds the upstream dashboard unchanged and swaps a few modules
 * for thin overlays. Each overlay re-exports the upstream module and only
 * overrides what the task workbench needs, so `git merge upstream/main`
 * rarely conflicts: no file under `dashboard/` is edited.
 */
export const THEME_DIR = __dirname;
export const DASHBOARD_DIR = path.resolve(__dirname, "../../dashboard");
const DASHBOARD_SRC = path.join(DASHBOARD_DIR, "src");

/** Upstream module (absolute path, no extension) → overlay file. */
export const OVERLAYS: Record<string, string> = {
  [path.join(DASHBOARD_SRC, "routes/index")]: path.join(
    THEME_DIR,
    "overlay/routes.tsx",
  ),
  [path.join(DASHBOARD_SRC, "layouts/sidebarNav")]: path.join(
    THEME_DIR,
    "overlay/sidebarNav.tsx",
  ),
  [path.join(DASHBOARD_SRC, "layouts/sidebarNavLayout")]: path.join(
    THEME_DIR,
    "overlay/sidebarNavLayout.ts",
  ),
  [path.join(DASHBOARD_SRC, "api/modules/themes")]: path.join(
    THEME_DIR,
    "overlay/themesApi.ts",
  ),
  [path.join(DASHBOARD_SRC, "components/AuthGuard")]: path.join(
    THEME_DIR,
    "overlay/AuthGuard.tsx",
  ),
  [path.join(DASHBOARD_SRC, "pages/Setup/index")]: path.join(
    THEME_DIR,
    "overlay/Setup.tsx",
  ),
  [path.join(DASHBOARD_SRC, "pages/Login/index")]: path.join(
    THEME_DIR,
    "overlay/Login.tsx",
  ),
  [path.join(DASHBOARD_SRC, "hooks/useGitHubStarInvite")]: path.join(
    THEME_DIR,
    "overlay/useGitHubStarInvite.ts",
  ),
  [path.join(DASHBOARD_SRC, "sw-register")]: path.join(
    THEME_DIR,
    "overlay/sw-register.ts",
  ),
};

const OVERLAY_FILES = new Set(Object.values(OVERLAYS));

function stripExt(file: string): string {
  return file.replace(/\.(tsx?|jsx?)$/, "");
}

export function mindpoolOverlay(): Plugin {
  return {
    name: "mindpool-overlay",
    enforce: "pre",
    async resolveId(source, importer, options) {
      const resolved = await this.resolve(source, importer, {
        ...options,
        skipSelf: true,
      });
      if (!resolved || resolved.external) return resolved;
      const overlay = OVERLAYS[stripExt(resolved.id.split("?")[0])];
      if (!overlay) return resolved;
      // Vitest re-resolves already-resolved absolute ids; leave those alone so
      // the overlay's own import of the upstream module stays upstream.
      if (
        path.isAbsolute(source.split("?")[0]) &&
        (!importer || importer.endsWith(".html"))
      ) {
        return resolved;
      }
      // The overlay itself imports the real upstream module.
      const importerClean = importer?.split("?")[0];
      if (importerClean && OVERLAY_FILES.has(importerClean)) return resolved;
      return overlay;
    },
  };
}
