/**
 * Build-time Mindpool brand for the upstream desktop shell, without editing
 * desktop/src: user-visible "Octop" in the shell's own strings and pages
 * becomes "Mindpool", and the splash / error page logos come from mindpool/brand.
 * Code-level names (resolveOctopHome, OCTOP_*, file names such as
 * "Octop-portable-…") are left alone by the same rule the dashboard uses.
 */
import { resolve } from "node:path";
import type { Plugin } from "vite";

const BRAND = resolve(__dirname, "../brand");
const SHELL = resolve(__dirname, "../../desktop/src");
// Same rule as mindpool/brand/apply.py: a standalone word only.
const VISIBLE = /(?<![\w/.-])Octop(?![\w-])/g;

const ASSETS: Record<string, string> = {
  "renderer/src/assets/logo_horizontal_dark.png": "web/logo_horizontal_dark.png",
  "renderer/src/assets/logo_horizontal_white.png": "web/logo_horizontal_white.png",
  "renderer/src/assets/octop-mark.svg": "svg/mindpool-mark.svg",
};

export function rebrand(text: string): string {
  return text.replace(VISIBLE, "Mindpool");
}

function norm(p: string): string {
  return p.replace(/\\/g, "/");
}

export function mindpoolBrand(): Plugin {
  const assets = new Map(
    Object.entries(ASSETS).map(([from, to]) => [norm(resolve(SHELL, from)), resolve(BRAND, to)]),
  );
  const shell = norm(SHELL) + "/";
  return {
    name: "mindpool-brand",
    enforce: "pre",
    async resolveId(source, importer, options) {
      const hit = await this.resolve(source, importer, { ...options, skipSelf: true });
      if (!hit) return null;
      const [path, query] = hit.id.split("?");
      const swap = assets.get(norm(path));
      return swap ? (query ? `${swap}?${query}` : swap) : null;
    },
    transform(code, id) {
      const path = norm(id.split("?")[0]);
      if (!path.startsWith(shell) || path.includes("/node_modules/")) return null;
      if (!/\.(ts|tsx)$/.test(path) || /\.test\.tsx?$/.test(path)) return null;
      const next = rebrand(code);
      return next === code ? null : { code: next, map: null };
    },
    transformIndexHtml(html) {
      return rebrand(html);
    },
  };
}
