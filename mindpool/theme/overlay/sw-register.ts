/**
 * Overlay of dashboard/src/sw-register.ts.
 *
 * A custom theme must not register a site-wide service worker
 * (docs/themes.md): a cached index.html would hide theme switches.
 * registerSW() only removes workers left by the default dashboard.
 */
export * from "../../../dashboard/src/sw-register.ts";

export async function registerSW(): Promise<void> {
  if (typeof navigator === "undefined" || !("serviceWorker" in navigator)) {
    return;
  }
  try {
    const regs = await navigator.serviceWorker.getRegistrations();
    await Promise.all(regs.map((r) => r.unregister()));
  } catch {
    // Not fatal: the page still works without a worker.
  }
}
