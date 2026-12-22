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

const HOOK = "(globalThis as any).__mindpoolUpdate";

/**
 * Point the shell's update flow at the company server (main/update.ts).
 * Each replacement must match exactly once, or the build stops: a silent miss
 * would leave the client asking Octop for upgrades.
 */
const UPDATE_PATCHES: { file: string; from: string; to: string }[] = [
  {
    file: "main/index.ts",
    from: "net.fetch(UPDATE_ENDPOINT, {",
    to: `net.fetch(${HOOK}.endpoint(), {`,
  },
  {
    file: "main/index.ts",
    from: "verify: async () => true,",
    to: `verify: async (path: string) => ${HOOK}.verify(path, selected),`,
  },
  {
    file: "main/update/update-coordinator.ts",
    from: 'return parsed.protocol === "https:" && parsed.hostname === ALLOWED_DOWNLOAD_HOST;',
    to: `return ${HOOK}.allowDownload(parsed.href);`,
  },
  {
    file: "main/update/update-coordinator.ts",
    from: "return null; // Linux is not in the current manifest keys (§6.1).",
    to: 'return arch === "x64" ? ("linux_x64" as PlatformKey) : null;',
  },
];

export function patchUpdates(path: string, code: string): string {
  let out = code;
  for (const p of UPDATE_PATCHES) {
    if (!path.endsWith(p.file)) continue;
    const n = out.split(p.from).length - 1;
    if (n !== 1) throw new Error(`mindpool-brand: expected one "${p.from}" in ${p.file}, found ${n}`);
    out = out.replace(p.from, p.to);
  }
  return out;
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
      const next = rebrand(patchUpdates(path, code));
      return next === code ? null : { code: next, map: null };
    },
    transformIndexHtml(html) {
      return rebrand(html);
    },
  };
}
