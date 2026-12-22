import assert from "node:assert/strict";
import { join } from "node:path";
import { test } from "node:test";
import {
  modeEnv,
  modeFromArgv,
  parsePreset,
  parseSavedMode,
  pickMode,
  relaunchArgs,
  switchTarget,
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

test("work mode gets its own home and role; personal mode drops them", () => {
  const work = modeEnv("work", { home: "/home/a", env: {}, preset: { server_url: "https://ai.example.com" } });
  assert.equal(work.OCTOP_HOME, join("/home/a", ".octop-work"));
  assert.equal(work.MINDPOOL_ROLE, "work");
  assert.equal(work.MINDPOOL_SERVER_URL, "https://ai.example.com");
  assert.equal(work.OCTOP_THEME, "mindpool-workbench");
  const personal = modeEnv("personal", { home: "/home/a", env: { MINDPOOL_ROLE: "work" }, preset: {} });
  assert.equal("OCTOP_HOME" in personal, false);
  assert.equal(personal.MINDPOOL_ROLE, undefined);
  assert.equal("MINDPOOL_ROLE" in personal, true);
});

test("personal mode connects with the company account when a server is set", () => {
  const preset = { server_url: "https://ai.example.com" };
  const personal = modeEnv("personal", { home: "/home/a", env: {}, preset });
  assert.equal("OCTOP_HOME" in personal, false);
  assert.equal(personal.MINDPOOL_ROLE, "personal");
  assert.equal(personal.MINDPOOL_SERVER_URL, "https://ai.example.com");
  const off = modeEnv("personal", { home: "/home/a", env: {}, preset: { ...preset, personal_connect: false } });
  assert.equal(off.MINDPOOL_ROLE, undefined);
  assert.equal(off.MINDPOOL_SERVER_URL, undefined);
  assert.equal(parsePreset('{"personal_connect":false}').personal_connect, false);
});
