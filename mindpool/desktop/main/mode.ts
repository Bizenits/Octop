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
 */
import { join } from "node:path";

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

/**
 * Environment for the Octop sidecar in `mode`. Only keys that change are
 * returned; `undefined` means "remove".
 */
export function modeEnv(
  mode: Mode,
  opts: { home: string; env: NodeJS.ProcessEnv; preset: Preset },
): Record<string, string | undefined> {
  const out: Record<string, string | undefined> = { OCTOP_THEME: THEME_ID };
  const url = (opts.env.MINDPOOL_SERVER_URL ?? "").trim() || opts.preset.server_url;
  if (mode === "work") {
    out.OCTOP_HOME = (opts.env.MINDPOOL_WORK_HOME ?? "").trim() || join(opts.home, ".octop-work");
    out.MINDPOOL_ROLE = "work";
    out.MINDPOOL_SERVER_URL = url || undefined;
  } else if (url && opts.preset.personal_connect !== false) {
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
