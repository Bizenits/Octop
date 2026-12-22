/**
 * Mindpool desktop updates come from the company server, never from Octop.
 *
 * The upstream shell keeps its update flow (check, download, verify, hand off
 * to the installer). The build (../brand-plugin.ts) points three of its hooks
 * here: the manifest address, the download host check and the file check.
 * Every installer in the company manifest carries a SHA-256, and the shell
 * refuses a download that does not match it.
 */
import { createHash } from "node:crypto";
import { createReadStream } from "node:fs";

export interface UpdateSources {
  /** MINDPOOL_SERVER_URL as this launch set it (work mode). */
  env?: string;
  /** Address baked into the installer by IT. */
  preset?: string;
  /** Address saved in the work home (work mode settings page). */
  saved?: string;
}

export function serverUrl(src: UpdateSources): string {
  for (const v of [src.env, src.preset, src.saved]) {
    const s = (v ?? "").trim().replace(/\/+$/, "");
    if (/^https?:\/\/[^\s/]+/.test(s)) return s;
  }
  return "";
}

export function manifestUrl(server: string): string {
  if (!server) throw new Error("还没有设置公司服务器地址，无法检查更新");
  return `${server}/api/mindpool/desktop/downloads`;
}

/** Installers come over https, or from the company server itself. */
export function allowDownload(url: string, server: string): boolean {
  let u: URL;
  try {
    u = new URL(url);
  } catch {
    return false;
  }
  if (u.username || u.password) return false;
  if (u.protocol === "https:") return true;
  if (!server) return false;
  try {
    return u.origin === new URL(server).origin;
  } catch {
    return false;
  }
}

export function sha256Of(path: string): Promise<string> {
  return new Promise((resolve, reject) => {
    const h = createHash("sha256");
    createReadStream(path)
      .on("data", (c) => h.update(c))
      .on("error", reject)
      .on("end", () => resolve(h.digest("hex")));
  });
}

export async function verifyDownload(path: string, expected: unknown): Promise<boolean> {
  const want = typeof expected === "string" ? expected.trim().toLowerCase() : "";
  if (!/^[0-9a-f]{64}$/.test(want)) return false;
  return (await sha256Of(path)) === want;
}

/** Same ordering as the shell: a release beats its own pre-releases. */
export function versionKey(v: string): [number, number, number, number, string] | null {
  const m = /^v?(\d+)\.(\d+)\.(\d+)(.*)$/.exec(v.trim());
  if (!m) return null;
  const pre = m[4].replace(/^[-._]/, "");
  return [Number(m[1]), Number(m[2]), Number(m[3]), pre ? 0 : 1, pre];
}

export function isBelow(current: string, minimum: string): boolean {
  const a = versionKey(current);
  const b = versionKey(minimum);
  if (!a || !b) return false;
  for (let i = 0; i < 5; i++) {
    if (a[i] !== b[i]) return a[i] < b[i];
  }
  return false;
}

export interface RequiredUpgrade {
  minimum: string;
  latest: string;
}

/** What the company manifest requires of `current`, if anything. */
export function requiredUpgrade(body: unknown, current: string): RequiredUpgrade | null {
  const data = (body as { data?: { min_version?: unknown; client?: { stable?: { tag?: unknown } } } })
    ?.data;
  const minimum = typeof data?.min_version === "string" ? data.min_version : "";
  const latest = typeof data?.client?.stable?.tag === "string" ? data.client.stable.tag : "";
  if (!minimum || !isBelow(current, minimum)) return null;
  return { minimum, latest: latest || minimum };
}
