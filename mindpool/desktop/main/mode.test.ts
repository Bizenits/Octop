import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, rmSync, symlinkSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import {
  applyModeEnv,
  expandHome,
  modeEnv,
  modeFromArgv,
  parsePreset,
  parseSavedMode,
  pickMode,
  rememberPersonalHome,
  relaunchArgs,
  switchTarget,
  type Mode,
  type Preset,
} from "./mode.ts";

test("mode comes from the command line, then the last mode, then the preset, then work", () => {
  assert.equal(pickMode(["electron", "--mindpool-mode=personal"], "work", {}), "personal");
  assert.equal(pickMode([], "personal", { default_mode: "work" }), "personal");
  assert.equal(pickMode([], null, { default_mode: "personal" }), "personal");
  assert.equal(pickMode([], null, {}), "work");
  assert.equal(modeFromArgv(["--mindpool-mode=bogus"]), null);
});

test("relaunch replaces the old mode flag", () => {
  assert.deepEqual(relaunchArgs(["--x", "--mindpool-mode=work"], "personal"), ["--x", "--mindpool-mode=personal"]);
});

test("only the switch address asks for a switch", () => {
  assert.equal(switchTarget("octop://app/__mindpool/mode/work"), "work");
  assert.equal(switchTarget("octop://app/__mindpool/mode/personal/"), "personal");
  assert.equal(switchTarget("octop://app/__mindpool/mode/admin"), null);
  assert.equal(switchTarget("https://evil.example/x/__mindpool/mode/work/extra"), null);
  assert.equal(switchTarget("not a url"), null);
});

test("presets and saved modes ignore junk", () => {
  assert.deepEqual(parsePreset('{"server_url":"https://ai.example.com/","default_mode":"work"}'), {
    server_url: "https://ai.example.com",
    default_mode: "work",
  });
  assert.deepEqual(parsePreset('{"server_url":"javascript:alert(1)"}'), {});
  assert.deepEqual(parsePreset("not json"), {});
  assert.equal(parseSavedMode('{"mode":"personal"}'), "personal");
  assert.equal(parseSavedMode('{"mode":"server"}'), null);
});

test("work mode gets its own home and role; personal mode actively drops them", () => {
  const work = modeEnv("work", { home: "/home/a", env: {}, preset: { server_url: "https://ai.example.com" } });
  assert.equal(work.OCTOP_HOME, join("/home/a", ".octop-work"));
  assert.equal(work.MINDPOOL_ROLE, "work");
  assert.equal(work.MINDPOOL_SERVER_URL, "https://ai.example.com");
  assert.equal(work.OCTOP_THEME, "mindpool-workbench");
  // Personal mode with no remembered personal home must REMOVE OCTOP_HOME:
  // leaving the work home in place is the mode-switch data leak.
  const personal = modeEnv("personal", { home: "/home/a", env: { MINDPOOL_ROLE: "work" }, preset: {} });
  assert.equal(personal.OCTOP_HOME, undefined);
  assert.equal("OCTOP_HOME" in personal, true);
  assert.equal(personal.MINDPOOL_ROLE, undefined);
  assert.equal("MINDPOOL_ROLE" in personal, true);
});

test("personal mode connects with the company account when a server is set", () => {
  const preset = { server_url: "https://ai.example.com" };
  const personal = modeEnv("personal", { home: "/home/a", env: {}, preset });
  assert.equal(personal.OCTOP_HOME, undefined);
  assert.equal("OCTOP_HOME" in personal, true);
  assert.equal(personal.MINDPOOL_ROLE, "personal");
  assert.equal(personal.MINDPOOL_SERVER_URL, "https://ai.example.com");
  const off = modeEnv("personal", { home: "/home/a", env: {}, preset: { ...preset, personal_connect: false } });
  assert.equal(off.MINDPOOL_ROLE, undefined);
  assert.equal(off.MINDPOOL_SERVER_URL, undefined);
  assert.equal(parsePreset('{"personal_connect":false}').personal_connect, false);
});

// ── Mode-switch environment (MINDPOOL_PERSONAL_HOME) ─────────────────────
// A switch is app.relaunch: the new process inherits this one's environment
// verbatim, including the work-home overwrite of OCTOP_HOME. These tests
// simulate that inheritance across repeated restarts.

const HOME = "/home/a";
const P = "/data/personal";
const W = "/data/work";
const PRESET: Preset = { server_url: "https://ai.example.com" };
const MODE_VARS = ["OCTOP_HOME", "MINDPOOL_ROLE", "MINDPOOL_SERVER_URL", "MINDPOOL_PERSONAL_HOME", "OCTOP_THEME"] as const;

/** One launch, against a copy of the environment it inherits. */
function launch(
  inherited: Record<string, string | undefined>,
  argv: readonly string[],
  opts: { preset?: Preset; saved?: Mode } = {},
): { env: Record<string, string | undefined>; mode: Mode } {
  const env = { ...inherited };
  const preset = opts.preset ?? PRESET;
  const mode = pickMode(argv, opts.saved ?? null, preset);
  applyModeEnv(mode, { home: HOME, env, preset });
  return { env, mode };
}

/** The process app.relaunch spawns for a mode switch: same env, new mode flag. */
function relaunch(prev: { env: Record<string, string | undefined> }, mode: Mode) {
  return launch(prev.env, [`--mindpool-mode=${mode}`]);
}

function modeVars(env: Record<string, string | undefined>): Record<string, string | undefined> {
  return Object.fromEntries(MODE_VARS.map((k) => [k, env[k]]));
}

test("work↔personal switches keep an explicit personal OCTOP_HOME across restarts", () => {
  // The launcher named the personal home and the app starts in work mode.
  let s = launch({ OCTOP_HOME: P, MINDPOOL_WORK_HOME: W }, []);
  assert.equal(s.mode, "work");
  assert.equal(s.env.OCTOP_HOME, W);
  assert.equal(s.env.MINDPOOL_PERSONAL_HOME, P);
  // Also when MINDPOOL_WORK_HOME is left to its default.
  let d = launch({ OCTOP_HOME: P }, []);
  assert.equal(d.env.MINDPOOL_PERSONAL_HOME, P);
  for (const next of ["personal", "work", "personal", "work", "personal"] as const) {
    s = relaunch(s, next);
    d = relaunch(d, next);
    assert.equal(s.env.OCTOP_HOME, next === "personal" ? P : W);
    assert.equal(s.env.MINDPOOL_ROLE, next);
    assert.equal(d.env.OCTOP_HOME, next === "personal" ? P : join(HOME, ".octop-work"));
  }
});

test("no explicit personal home: personal mode falls back to the default ~/.octop", () => {
  let s = launch({}, []);
  assert.equal(s.env.OCTOP_HOME, join(HOME, ".octop-work"));
  for (const next of ["personal", "work", "personal"] as const) {
    s = relaunch(s, next);
    if (next === "personal") {
      assert.equal("OCTOP_HOME" in s.env, false); // removed → the shell's ~/.octop
      assert.equal(s.env.MINDPOOL_ROLE, "personal");
    } else {
      assert.equal(s.env.OCTOP_HOME, join(HOME, ".octop-work"));
      assert.equal(s.env.MINDPOOL_ROLE, "work");
    }
  }
});

test("a work home leaking through OCTOP_HOME is never reused as the personal home", () => {
  // Old launches inherited OCTOP_HOME equal to the work home; personal mode
  // must not land on it (requirement: the legacy leak cannot become the home).
  let s = launch({ OCTOP_HOME: W, MINDPOOL_WORK_HOME: W }, []);
  assert.equal(s.env.OCTOP_HOME, W);
  assert.equal(s.env.MINDPOOL_PERSONAL_HOME, undefined);
  for (const next of ["personal", "work", "personal"] as const) {
    s = relaunch(s, next);
    if (next === "personal") assert.equal("OCTOP_HOME" in s.env, false);
    else assert.equal(s.env.OCTOP_HOME, W);
  }
  // Same when the leak arrives through the default work home name.
  const stale = launch({ OCTOP_HOME: join(HOME, ".octop-work") }, []);
  const personal = relaunch(stale, "personal");
  assert.equal("OCTOP_HOME" in personal.env, false);
});

test("the failure-page retry (app.relaunch with no args) re-applies the same environment", () => {
  // The retry inherits env + argv unchanged; applying setup again must be a
  // fixed point, both in work mode and in personal mode.
  const work = launch({ OCTOP_HOME: P, MINDPOOL_WORK_HOME: W }, []);
  const workRetry = launch(work.env, []);
  assert.deepEqual(modeVars(workRetry.env), modeVars(work.env));
  const personal = relaunch(work, "personal");
  // No mode flag either when the app was opened normally: mode.json decides.
  assert.deepEqual(launch(personal.env, [], { saved: "personal" }), personal);
  const personalRetry = launch(personal.env, ["--mindpool-mode=personal"]);
  assert.deepEqual(modeVars(personalRetry.env), modeVars(personal.env));
  assert.equal(personalRetry.env.OCTOP_HOME, P);
});

test("personal and work resolving to the same directory is refused", () => {
  // Explicitly the same home (even up to a trailing slash).
  assert.throws(
    () => modeEnv("personal", { home: HOME, env: { MINDPOOL_WORK_HOME: "/x" }, preset: {}, personalHome: "/x/" }),
    /同一个数据目录/,
  );
  // The default work home must not be pointed at the default personal home.
  assert.throws(
    () => modeEnv("work", { home: HOME, env: { MINDPOOL_WORK_HOME: join(HOME, ".octop") }, preset: {}, personalHome: "" }),
    /同一个数据目录/,
  );
  // And a launch that derives the collision from its inherited env.
  assert.throws(() => launch({ OCTOP_HOME: "/same", MINDPOOL_WORK_HOME: "/same", MINDPOOL_PERSONAL_HOME: "/same" }, []), /同一个数据目录/);
});

test("expandHome expands a leading tilde against the home directory", () => {
  assert.equal(expandHome("~", HOME), HOME);
  assert.equal(expandHome("~/d", HOME), join(HOME, "d"));
  assert.equal(expandHome("/abs/path", HOME), "/abs/path");
});

test("rememberPersonalHome only trusts an OCTOP_HOME that is not the work home", () => {
  assert.equal(rememberPersonalHome({ OCTOP_HOME: P, MINDPOOL_WORK_HOME: W }, HOME), P);
  assert.equal(rememberPersonalHome({ OCTOP_HOME: P }, HOME), P);
  assert.equal(rememberPersonalHome({ MINDPOOL_WORK_HOME: W }, HOME), "");
  assert.equal(rememberPersonalHome({ OCTOP_HOME: W, MINDPOOL_WORK_HOME: W }, HOME), "");
  assert.equal(rememberPersonalHome({ OCTOP_HOME: join(HOME, ".octop-work") }, HOME), "");
  // Already remembered (inherited from the previous launch): keep it.
  assert.equal(rememberPersonalHome({ OCTOP_HOME: W, MINDPOOL_PERSONAL_HOME: P, MINDPOOL_WORK_HOME: W }, HOME), P);
  assert.equal(rememberPersonalHome({ MINDPOOL_PERSONAL_HOME: "~/p", MINDPOOL_WORK_HOME: W }, HOME), "~/p");
});

test("a symlink or a different spelling does not hide a shared directory", () => {
  const root = mkdtempSync(join(tmpdir(), "mindpool-mode-"));
  try {
    const real = join(root, "real");
    mkdirSync(real);
    symlinkSync(real, join(root, "link"), "junction");
    const clash = (personalHome: string, work: string) =>
      modeEnv("personal", { home: HOME, env: { MINDPOOL_WORK_HOME: work }, preset: {}, personalHome });
    assert.throws(() => clash(join(root, "link"), real), /同一个数据目录/);
    assert.throws(() => clash(join(root, "link", "new"), join(real, "new")), /同一个数据目录/);
    assert.throws(() => clash(`${root}/x/../real`, real), /同一个数据目录/);
    if (process.platform === "darwin") assert.throws(() => clash(join(root, "REAL"), real), /同一个数据目录/);
    assert.doesNotThrow(() => clash(join(root, "other"), real));
    // The legacy leak is recognised through a symlink too.
    assert.equal(rememberPersonalHome({ OCTOP_HOME: join(root, "link"), MINDPOOL_WORK_HOME: real }, HOME), "");
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("a server address given at launch survives a plain personal mode", () => {
  const preset: Preset = { server_url: "https://preset.example.com", personal_connect: false };
  const url = "https://launch.example.com";
  let s = launch({ MINDPOOL_SERVER_URL: url }, [], { preset });
  for (const next of ["personal", "work", "personal", "work"] as const) {
    s = launch(s.env, [`--mindpool-mode=${next}`], { preset });
    assert.equal(s.env.MINDPOOL_SERVER_URL, next === "work" ? url : undefined);
    assert.equal(s.env.MINDPOOL_ROLE, next === "work" ? "work" : undefined);
  }
});
