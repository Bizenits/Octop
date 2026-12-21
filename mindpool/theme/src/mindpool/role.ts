/**
 * Which Mindpool role this Octop instance runs ("server", "work" or none).
 *
 * The sidebar is built synchronously, so the role is cached in localStorage
 * and refreshed from `GET /api/mindpool/info` on every load. When it changes
 * (first visit after installing the extension) the page reloads once.
 */
import { getApiUrl } from "@/api/config";

export type MindpoolRole = "server" | "work" | null;

const KEY = "mindpool:role";

export function cachedRole(): MindpoolRole {
  try {
    const v = window.localStorage.getItem(KEY);
    return v === "server" || v === "work" ? v : null;
  } catch {
    return null;
  }
}

export function parseRole(raw: unknown): MindpoolRole {
  if (!raw || typeof raw !== "object") return null;
  const role = (raw as { role?: unknown }).role;
  return role === "server" || role === "work" ? role : null;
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
