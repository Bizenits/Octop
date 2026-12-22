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
const brand = resolve(__dirname, "../brand/desktop");
// The tray reads icon.ico / icon.png next to the app (upstream copies its own).
const ownIcons = (r: { to?: string }) => r.to !== "icon.ico" && r.to !== "icon.png";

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
    ...upstream.extraResources.filter(ownIcons),
    { from: join(brand, "icon.ico"), to: "icon.ico" },
    { from: join(brand, "appicon.png"), to: "icon.png" },
    { from: theme, to: "mindpool-theme" },
    ...(existsSync(preset) ? [{ from: preset, to: "mindpool.json" }] : []),
  ],
  afterPack(context: { electronPlatformName: string; appOutDir: string }): void {
    if (context.electronPlatformName !== "darwin") return;
    writeMacPrivacyLocalizations(join(context.appOutDir, `${productName}.app`, "Contents", "Resources"));
  },
  mac: { ...upstream.mac, icon: join(brand, "icons.icns") },
  win: { ...upstream.win, icon: join(brand, "icon.ico") },
  linux: {
    ...upstream.linux,
    icon: join(brand, "appicon.png"),
    executableName: "mindpool",
    maintainer: "Mindpool",
  },
  deb: { ...upstream.deb, packageName: "mindpool" },
  rpm: { ...upstream.rpm, packageName: "mindpool" },
};
