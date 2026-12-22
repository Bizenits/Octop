import assert from "node:assert/strict";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import {
  allowDownload,
  isBelow,
  manifestUrl,
  requiredUpgrade,
  serverUrl,
  verifyDownload,
} from "./update.ts";

test("server address comes from the launch, then the installer preset, then the saved setting", () => {
  assert.equal(serverUrl({ env: "", preset: "https://ai.example.com/", saved: "http://x" }), "https://ai.example.com");
  assert.equal(serverUrl({ saved: "http://10.0.0.5:8088" }), "http://10.0.0.5:8088");
  assert.equal(serverUrl({ env: "not a url" }), "");
  assert.throws(() => manifestUrl(""));
  assert.equal(manifestUrl("https://a.b"), "https://a.b/api/mindpool/desktop/downloads");
});

test("downloads: any https, or the company server itself; never Octop's http or credentials", () => {
  assert.ok(allowDownload("https://files.example.com/Mindpool.exe", ""));
  assert.ok(allowDownload("http://10.0.0.5:8088/api/mindpool/desktop/files/0.3.0/a.exe", "http://10.0.0.5:8088"));
  assert.ok(!allowDownload("http://10.0.0.6:8088/a.exe", "http://10.0.0.5:8088"));
  assert.ok(!allowDownload("https://u:p@files.example.com/a.exe", ""));
  assert.ok(!allowDownload("file:///etc/passwd", "http://10.0.0.5:8088"));
});

test("a download must match its SHA-256", async () => {
  const dir = mkdtempSync(join(tmpdir(), "mp-"));
  const f = join(dir, "a.bin");
  writeFileSync(f, "hello");
  const good = "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824";
  assert.equal(await verifyDownload(f, good), true);
  assert.equal(await verifyDownload(f, good.replace("2", "3")), false);
  assert.equal(await verifyDownload(f, undefined), false);
});

test("a required release blocks older clients only", () => {
  assert.ok(isBelow("0.3.0", "0.3.1"));
  assert.ok(isBelow("0.3.0b2", "0.3.0"));
  assert.ok(!isBelow("0.4.0", "0.3.1"));
  const body = { data: { min_version: "0.3.1", client: { stable: { tag: "0.4.0" } } } };
  assert.deepEqual(requiredUpgrade(body, "0.3.0"), { minimum: "0.3.1", latest: "0.4.0" });
  assert.equal(requiredUpgrade(body, "0.3.1"), null);
  assert.equal(requiredUpgrade({ data: { min_version: "" } }, "0.1.0"), null);
});
