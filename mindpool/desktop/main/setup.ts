/**
 * Runs before the upstream Octop shell (see entry.ts) and decides which mode
 * this launch is. Everything here happens before `app` is ready.
 */
import { cpSync, existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import { app } from "electron";
import {
  modeEnv,
  parsePreset,
  parseSavedMode,
  pickMode,
  relaunchArgs,
  switchTarget,
  THEME_ID,
  type Mode,
} from "./mode";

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

for (const [key, value] of Object.entries(modeEnv(mode, { home: homedir(), env: process.env, preset }))) {
  if (value === undefined) delete process.env[key];
  else process.env[key] = value;
}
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
