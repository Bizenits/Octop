/**
 * Bring a signed-out visitor back to a Mindpool page after login.
 *
 * Upstream login always lands on /chat. A computer asking to join work mode
 * opens /mindpool/enroll on the server, an AI app asking for company
 * knowledge opens /mindpool/authorize; if the employee still has to sign in
 * (company SSO), the page they came for is kept here for this tab and taken
 * back once, when the dashboard lands on /chat.
 */
const KEY = "mindpool:returnTo";
const MAX_AGE_MS = 15 * 60 * 1000;

/** Only our own pages are remembered, never an arbitrary address. */
export function isReturnPath(path: string): boolean {
  // The query may hold another address (an app's callback); the path may not.
  return /^\/mindpool\/(enroll|authorize)(\?|$)/.test(path);
}

export function rememberReturnTo(path: string): void {
  if (!isReturnPath(path)) return;
  try {
    window.sessionStorage.setItem(KEY, JSON.stringify({ path, at: Date.now() }));
  } catch {
    /* storage off: the employee opens the link again */
  }
}

export function clearReturnTo(): void {
  try {
    window.sessionStorage.removeItem(KEY);
  } catch {
    /* ignore */
  }
}

export function consumeReturnTo(now: number = Date.now()): string | null {
  let raw: string | null = null;
  try {
    raw = window.sessionStorage.getItem(KEY);
    window.sessionStorage.removeItem(KEY);
  } catch {
    return null;
  }
  if (!raw) return null;
  try {
    const { path, at } = JSON.parse(raw) as { path?: unknown; at?: unknown };
    if (typeof path !== "string" || typeof at !== "number") return null;
    if (now - at > MAX_AGE_MS || !isReturnPath(path)) return null;
    return path;
  } catch {
    return null;
  }
}
