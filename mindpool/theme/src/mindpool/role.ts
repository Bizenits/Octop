/**
 * Which Mindpool role this Octop instance runs: "server", "work", "personal"
 * (personal mode connected with a company account) or none (plain personal mode).
 *
 * The sidebar is built synchronously, so the role is cached in localStorage
 * and refreshed from `GET /api/mindpool/info` on every load. When it changes
 * (first visit after installing the extension) the page reloads once.
 */
import { getApiUrl } from "@/api/config";

export type MindpoolRole = "server" | "work" | "personal" | null;

function isRole(v: unknown): v is Exclude<MindpoolRole, null> {
  return v === "server" || v === "work" || v === "personal";
}

const KEY = "mindpool:role";

export function cachedRole(): MindpoolRole {
  try {
    const v = window.localStorage.getItem(KEY);
    return isRole(v) ? v : null;
  } catch {
    return null;
  }
}

export function parseRole(raw: unknown): MindpoolRole {
  if (!raw || typeof raw !== "object") return null;
  const role = (raw as { role?: unknown }).role;
  return isRole(role) ? role : null;
}

let started = false;

export function refreshRole(fetcher: typeof fetch = fetch): void {
  if (started || typeof window === "undefined") return;
  started = true;
  fetcher(getApiUrl("/mindpool/info"))
    .then((r) => (r.ok ? r.json() : null))
    .catch(() => null)
    .then((data) => {
      const role = parseRole(data);
      const before = cachedRole();
      try {
        if (role) window.localStorage.setItem(KEY, role);
        else window.localStorage.removeItem(KEY);
      } catch {
        return;
      }
      if (role !== before) window.location.reload();
    });
}

/** Ask the server now (pages outside the main layout, e.g. setup, need it before rendering). */
export async function fetchRole(fetcher: typeof fetch = fetch): Promise<MindpoolRole> {
  try {
    const r = await fetcher(getApiUrl("/mindpool/info"));
    const role = parseRole(r.ok ? await r.json() : null);
    if (role) window.localStorage.setItem(KEY, role);
    else window.localStorage.removeItem(KEY);
    return role;
  } catch {
    return cachedRole();
  }
}
