/**
 * Personal / work mode for the Mindpool desktop client.
 *
 * Pure helpers (no Electron import) so they run under `node --test`.
 *
 * One desktop app, two Octop instances that never share data:
 *   personal → the user's normal Octop home (OCTOP_HOME or ~/.octop); with a
 *              company server it connects with the company account (role
 *              "personal": company models, separate quota, usage reported)
 *   work     → ~/.octop-work, with the Mindpool extension in the work role
 *
 * The app runs one mode at a time. Switching restarts the app into the other
 * mode, so each mode keeps its own sidecar, login, local storage and data.
 *
 * A switch is `app.relaunch`, so the new process inherits this process's
 * environment verbatim — including OCTOP_HOME after work mode overwrote it
 * with the work home. `rememberPersonalHome` runs on every launch and keeps
 * the personal home in MINDPOOL_PERSONAL_HOME so modeEnv can restore it.
 */
import { realpathSync } from "node:fs";
import { basename, dirname, join, resolve } from "node:path";

export type Mode = "personal" | "work";
export const MODES: readonly Mode[] = ["personal", "work"];

export const THEME_ID = "mindpool-workbench";
export const SWITCH_PATH = /^\/__mindpool\/mode\/(personal|work)\/?$/;
const ARG = "--mindpool-mode=";

export function isMode(v: unknown): v is Mode {
  return v === "personal" || v === "work";
}

/** `--mindpool-mode=work` on the command line wins (that is how a switch relaunches). */
export function modeFromArgv(argv: readonly string[]): Mode | null {
  for (const a of argv) {
    if (a.startsWith(ARG)) {
      const v = a.slice(ARG.length);
      if (isMode(v)) return v;
    }
  }
  return null;
}

/** The args for relaunching into `mode`: the old mode flag replaced. */
export function relaunchArgs(argv: readonly string[], mode: Mode): string[] {
  return [...argv.filter((a) => !a.startsWith(ARG)), `${ARG}${mode}`];
}

/** A navigation the page makes to ask for a switch, e.g. octop://app/__mindpool/mode/work. */
export function switchTarget(url: string): Mode | null {
  try {
    const m = SWITCH_PATH.exec(new URL(url).pathname);
    return m && isMode(m[1]) ? m[1] : null;
  } catch {
    return null;
  }
}

export interface Preset {
  /** Company server address baked in by IT; the employee cannot change it. */
  server_url?: string;
  /** Mode on the very first launch. Defaults to work. */
  default_mode?: Mode;
  /** Connect personal mode to the company server too. Defaults to true. */
  personal_connect?: boolean;
}

export function parsePreset(raw: string | null): Preset {
  if (!raw) return {};
  try {
    const v = JSON.parse(raw) as Record<string, unknown>;
    const out: Preset = {};
    if (typeof v.server_url === "string" && /^https?:\/\/[^\s/]+/.test(v.server_url.trim())) {
      out.server_url = v.server_url.trim().replace(/\/+$/, "");
    }
    if (isMode(v.default_mode)) out.default_mode = v.default_mode;
    if (typeof v.personal_connect === "boolean") out.personal_connect = v.personal_connect;
    return out;
  } catch {
    return {};
  }
}

export function parseSavedMode(raw: string | null): Mode | null {
  if (!raw) return null;
  try {
    const v = (JSON.parse(raw) as { mode?: unknown }).mode;
    return isMode(v) ? v : null;
  } catch {
    return null;
  }
}

/** Which mode this launch runs: command line, then last used, then the preset, then work. */
export function pickMode(argv: readonly string[], saved: Mode | null, preset: Preset): Mode {
  return modeFromArgv(argv) ?? saved ?? preset.default_mode ?? "work";
}

/** Expand a leading `~` against `home` (same rules as the upstream shell). */
export function expandHome(raw: string, home: string): string {
  const trimmed = raw.trim();
  if (trimmed === "~") return home;
  if (trimmed.startsWith("~/") || trimmed.startsWith("~\\")) {
    return join(home, trimmed.slice(2));
  }
  return trimmed;
}

/** One spelling per directory: symlinks followed, case folded where the OS ignores it. */
function canonicalDir(path: string): string {
  let head = resolve(path);
  let tail = "";
  for (;;) {
    try {
      head = realpathSync.native(head);
      break;
    } catch {
      // Not created yet: resolve the nearest parent that exists.
      const parent = dirname(head);
      if (parent === head) break;
      tail = join(basename(head), tail);
      head = parent;
    }
  }
  const full = join(head, tail).replace(/(?<=.)[\\/]+$/, "");
  return process.platform === "darwin" || process.platform === "win32" ? full.toLowerCase() : full;
}

function sameDir(a: string, b: string): boolean {
  return canonicalDir(a) === canonicalDir(b);
}

function workHomeOf(env: NodeJS.ProcessEnv, home: string): string {
  return expandHome((env.MINDPOOL_WORK_HOME ?? "").trim() || join(home, ".octop-work"), home);
}

/**
 * The personal Octop home to remember in MINDPOOL_PERSONAL_HOME, so a later
 * mode switch can restore it after work mode overwrote OCTOP_HOME. An empty
 * string means "the default ~/.octop".
 *
 * An inherited MINDPOOL_PERSONAL_HOME (from the previous launch) wins. The
 * launcher's explicit OCTOP_HOME is remembered next, unless it equals the
 * work home: that value is a leak from a mode-switched process, never a
 * personal home.
 */
export function rememberPersonalHome(env: NodeJS.ProcessEnv, home: string): string {
  const remembered = (env.MINDPOOL_PERSONAL_HOME ?? "").trim();
  if (remembered) return remembered;
  const given = (env.OCTOP_HOME ?? "").trim();
  return given && !sameDir(expandHome(given, home), workHomeOf(env, home)) ? given : "";
}

/**
 * Environment for the Octop sidecar in `mode`. Only keys that change are
 * returned; `undefined` means "remove".
 *
 * Throws when the two modes resolve to the same Octop home: sharing one data
 * directory silently is exactly what this split exists to prevent.
 */
export function modeEnv(
  mode: Mode,
  opts: { home: string; env: NodeJS.ProcessEnv; preset: Preset; personalHome?: string },
): Record<string, string | undefined> {
  const { home, env, preset } = opts;
  const personalHome = expandHome(opts.personalHome ?? "", home);
  const workHome = workHomeOf(env, home);
  if (sameDir(personalHome || join(home, ".octop"), workHome)) {
    throw new Error(`个人模式和工作模式指向了同一个数据目录：${workHome}`);
  }
  const launchUrl = (env.MINDPOOL_SERVER_URL ?? "").trim() || (env.MINDPOOL_LAUNCH_SERVER_URL ?? "").trim();
  const url = launchUrl || preset.server_url;
  const out: Record<string, string | undefined> = {
    OCTOP_THEME: THEME_ID,
    OCTOP_HOME: mode === "work" ? workHome : personalHome || undefined,
    MINDPOOL_PERSONAL_HOME: personalHome || undefined,
    // Plain personal mode drops MINDPOOL_SERVER_URL; keep a launcher-given one for work.
    MINDPOOL_LAUNCH_SERVER_URL: launchUrl || undefined,
  };
  if (mode === "work") {
    out.MINDPOOL_ROLE = "work";
    out.MINDPOOL_SERVER_URL = url || undefined;
  } else if (url && preset.personal_connect !== false) {
    // Personal mode stays in the user's own home and connects with the company
    // account: company models through the gateway, a separate personal quota.
    out.MINDPOOL_ROLE = "personal";
    out.MINDPOOL_SERVER_URL = url;
  } else {
    // No company server (or IT turned it off): plain Octop in the user's home.
    out.MINDPOOL_ROLE = undefined;
    out.MINDPOOL_SERVER_URL = undefined;
  }
  return out;
}

/**
 * Apply `mode` to the inherited environment in place. This is the whole of
 * what one launch does to it, so a chain of calls is a chain of relaunches.
 */
export function applyModeEnv(
  mode: Mode,
  opts: { home: string; env: NodeJS.ProcessEnv; preset: Preset },
): void {
  const { home, env, preset } = opts;
  const personalHome = rememberPersonalHome(env, home);
  for (const [key, value] of Object.entries(modeEnv(mode, { home, env, preset, personalHome }))) {
    if (value === undefined) delete env[key];
    else env[key] = value;
  }
}
