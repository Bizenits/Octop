/**
 * Mindpool desktop installers: the upstream Octop builder config with the
 * Mindpool name and two extra resources (the theme, and an optional preset).
 *
 * Run from desktop/src after building with ../../mindpool/desktop/electron.vite.config.ts:
 *   pnpm exec electron-builder --config ../../mindpool/desktop/electron-builder.config.ts
 */
import { existsSync } from "node:fs";
import { join, resolve } from "node:path";
import upstream from "../../desktop/src/electron-builder.config";
import { writeMacPrivacyLocalizations } from "../../desktop/src/mac-privacy-plist";

const productName = "Mindpool";
const version = process.env.OCTOP_VERSION ?? "";
const plat = process.env.OCTOP_PLATFORM;
const theme = resolve(__dirname, "../theme/build/mindpool-workbench");
// IT can bake the company server address into the installer (see README).
const preset = resolve(__dirname, "build/mindpool.json");

if (!existsSync(join(theme, "theme.json"))) {
  throw new Error(`Build the theme first: ${theme} is missing (bash mindpool/theme/scripts/build.sh)`);
}

export default {
  ...upstream,
  appId: "com.bizenits.mindpool",
  productName,
  artifactName: plat
    ? `Mindpool-desktop-${plat}-${version}.\${ext}`
    : "Mindpool-desktop-${os}-${arch}-${version}.${ext}",
  extraResources: [
    ...upstream.extraResources,
    { from: theme, to: "mindpool-theme" },
    ...(existsSync(preset) ? [{ from: preset, to: "mindpool.json" }] : []),
  ],
  afterPack(context: { electronPlatformName: string; appOutDir: string }): void {
    if (context.electronPlatformName !== "darwin") return;
    writeMacPrivacyLocalizations(join(context.appOutDir, `${productName}.app`, "Contents", "Resources"));
  },
  linux: { ...upstream.linux, executableName: "mindpool", maintainer: "Mindpool" },
  deb: { ...upstream.deb, packageName: "mindpool" },
  rpm: { ...upstream.rpm, packageName: "mindpool" },
};
