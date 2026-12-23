/**
 * Runs before the upstream Octop shell (see entry.ts) and decides which mode
 * this launch is. Everything here happens before `app` is ready.
 */
import { cpSync, existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import { app, BrowserWindow, dialog, net } from "electron";
import { readLoginShellEnv } from "../../../desktop/src/main/supervisor/shell-env";
import {
  applyModeEnv,
  modeEnv,
  parsePreset,
  parseSavedMode,
  pickMode,
  relaunchArgs,
  switchTarget,
  THEME_ID,
  type Mode,
} from "./mode";
import { allowDownload, manifestUrl, requiredUpgrade, serverUrl, verifyDownload } from "./update";

function readText(path: string): string | null {
  try {
    return readFileSync(path, "utf8");
  } catch {
    return null;
  }
}

function resourcesRoot(): string {
  return app.isPackaged ? process.resourcesPath : join(__dirname, "../../resources");
}

/** Built theme: bundled next to the app, or the source tree's build in development. */
function themeSource(): string | null {
  const candidates = [
    (process.env.MINDPOOL_THEME_DIR ?? "").trim(),
    join(resourcesRoot(), "mindpool-theme"),
  ].filter(Boolean);
  return candidates.find((dir) => existsSync(join(dir, "theme.json"))) ?? null;
}

/**
 * Copy the bundled theme into the mode's home when it differs from what is
 * there. The built index.html names every hashed asset, so it changes with
 * each build even when theme.json does not.
 */
function installTheme(octopHome: string): void {
  const src = themeSource();
  if (!src) return;
  const dest = join(octopHome, "themes", THEME_ID);
  const stamp = `${readText(join(src, "theme.json")) ?? ""}\n${readText(join(src, "dist", "index.html")) ?? ""}`;
  const stampFile = join(dest, ".mindpool-stamp");
  if (readText(stampFile) === stamp) return;
  try {
    rmSync(dest, { recursive: true, force: true });
    mkdirSync(join(octopHome, "themes"), { recursive: true });
    cpSync(src, dest, { recursive: true });
    writeFileSync(stampFile, stamp);
  } catch (err) {
    console.error("[mindpool] could not install the theme:", err);
  }
}

const appData = app.getPath("appData");
const mindpoolDir = join(appData, "Mindpool");
const modeFile = join(mindpoolDir, "mode.json");
const preset = parsePreset(
  readText(join(resourcesRoot(), "mindpool.json")) ?? readText(join(mindpoolDir, "preset.json")),
);

export const mode: Mode = pickMode(process.argv, parseSavedMode(readText(modeFile)), preset);

function remember(m: Mode): void {
  try {
    mkdirSync(mindpoolDir, { recursive: true });
    writeFileSync(modeFile, JSON.stringify({ mode: m }, null, 2));
  } catch (err) {
    console.error("[mindpool] could not save the mode:", err);
  }
}

app.setName("Mindpool");
// Separate browser storage per mode: the dashboard keeps its login token in
// local storage, and the two modes are two different Octop accounts.
app.setPath("userData", join(mindpoolDir, mode));
remember(mode);

const launchServerUrl = process.env.MINDPOOL_SERVER_URL || process.env.MINDPOOL_LAUNCH_SERVER_URL || "";
const workHome =
  (process.env.MINDPOOL_WORK_HOME ?? "").trim() || join(homedir(), ".octop-work");

function refuseSharedHome(err: unknown): never {
  const message = err instanceof Error ? err.message : String(err);
  console.error("[mindpool] refusing to start:", message);
  dialog.showErrorBox(
    "Mindpool 无法启动",
    `${message}\n\n为避免两种模式的数据混在一起，已停止启动。请检查环境变量 OCTOP_HOME 和 MINDPOOL_WORK_HOME。`,
  );
  process.exit(1);
}

try {
  applyModeEnv(mode, { home: homedir(), env: process.env, preset });
} catch (err) {
  refuseSharedHome(err);
}
if (mode === "personal" && !process.env.OCTOP_HOME && process.platform !== "win32") {
  // With no OCTOP_HOME here the upstream shell takes the login shell's, read
  // the same way once its window is up. This read starts first. It must stay
  // asynchronous: a synchronous one never returns in a relaunched process.
  void readLoginShellEnv(process.env.SHELL).then((shell) => {
    try {
      modeEnv(mode, { home: homedir(), env: process.env, preset, personalHome: shell.OCTOP_HOME });
    } catch (err) {
      refuseSharedHome(err);
    }
  });
}
// The extension reports this to the company server (enrollment, every call).
process.env.MINDPOOL_VERSION = productVersion();
installTheme(
  process.env.OCTOP_HOME && process.env.OCTOP_HOME.trim()
    ? process.env.OCTOP_HOME.trim().replace(/^~(?=$|[\\/])/, homedir())
    : join(homedir(), ".octop"),
);

let switching = false;

/** Restart into `target`. The shell's normal quit path stops this mode's sidecar first. */
export function switchMode(target: Mode): void {
  if (switching || target === mode) return;
  switching = true;
  remember(target);
  app.relaunch({ args: relaunchArgs(process.argv.slice(1), target) });
  app.quit();
}

// The dashboard asks for a switch by navigating to /__mindpool/mode/<mode>
// (theme: src/ModeSwitch). Catch it before the shell's own navigation guard.
app.on("web-contents-created", (_event, contents) => {
  contents.on("will-navigate", (event, url) => {
    const target = switchTarget(url);
    if (!target) return;
    event.preventDefault();
    switchMode(target);
  });
});

// ── Updates from the company server (see update.ts and ../brand-plugin.ts) ──

/** The company server, whichever mode this is: personal mode updates from it too. */
function companyServer(): string {
  let saved = "";
  try {
    const cfg = JSON.parse(readText(join(workHome, "mindpool", "config.json")) ?? "{}") as {
      server_url?: unknown;
    };
    if (typeof cfg.server_url === "string") saved = cfg.server_url;
  } catch {
    saved = "";
  }
  return serverUrl({ env: launchServerUrl, preset: preset.server_url, saved });
}

(globalThis as Record<string, unknown>).__mindpoolUpdate = {
  endpoint: () => manifestUrl(companyServer()),
  allowDownload: (url: string) => allowDownload(url, companyServer()),
  verify: (path: string, selected: { asset?: { sha256?: unknown } }) =>
    verifyDownload(path, selected?.asset?.sha256),
};

function productVersion(): string {
  const candidates = [
    join(resourcesRoot(), "portable", "portable-version.json"),
    join((process.env.OCTOP_PORTABLE_DIR ?? "").trim() || "/nonexistent", "version.json"),
  ];
  for (const file of candidates) {
    try {
      const v = (JSON.parse(readText(file) ?? "{}") as { version?: unknown }).version;
      if (typeof v === "string" && v.trim()) return v.trim();
    } catch {
      // try the next one
    }
  }
  return app.getVersion();
}

const REQUIRED_CHECK_MS = 6 * 60 * 60 * 1000;
let asking = false;

/** A release the company marked as required blocks older clients until they upgrade. */
async function checkRequiredUpgrade(): Promise<void> {
  const server = companyServer();
  if (!server || asking) return;
  let body: unknown;
  try {
    const res = await net.fetch(manifestUrl(server), { cache: "no-store" });
    if (!res.ok) return;
    body = await res.json();
  } catch {
    return; // offline: try again later
  }
  const need = requiredUpgrade(body, productVersion());
  const win = BrowserWindow.getAllWindows().find((w) => !w.isDestroyed()) ?? null;
  if (!need || !win) return;
  asking = true;
  try {
    const { response } = await dialog.showMessageBox(win, {
      type: "warning",
      buttons: ["立即升级", "退出"],
      defaultId: 0,
      cancelId: 1,
      noLink: true,
      title: "需要升级 Mindpool",
      message: `公司要求 Mindpool 升级到 ${need.minimum} 或更新版本才能继续使用。`,
      detail: `当前版本 ${productVersion()}，最新版本 ${need.latest}。升级包从公司服务器下载。`,
    });
    if (response === 0) {
      await win.webContents.executeJavaScript(
        "window.octopDesktop && window.octopDesktop.installUpdate && window.octopDesktop.installUpdate()",
      );
    } else {
      app.quit();
    }
  } finally {
    asking = false;
  }
}

void app.whenReady().then(() => {
  setTimeout(() => void checkRequiredUpgrade(), 20_000);
  setInterval(() => void checkRequiredUpgrade(), REQUIRED_CHECK_MS);
});
