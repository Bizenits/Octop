/**
 * Personal ⇄ work mode in the Mindpool desktop client.
 *
 * Each mode is its own Octop instance with its own data folder. The desktop
 * shell (mindpool/desktop) watches for a navigation to
 * `/__mindpool/mode/<mode>` and restarts itself into that mode; in a plain
 * browser there is nothing to restart, so switching is desktop-only.
 */
import { isDesktopShell } from "@/utils/desktopBridge";
import { cachedRole } from "../mindpool/role";

export type Mode = "personal" | "work";

export const SWITCH_PREFIX = "/__mindpool/mode/";

export function currentMode(): Mode {
  return cachedRole() === "work" ? "work" : "personal";
}

export function canSwitchMode(): boolean {
  return isDesktopShell() && cachedRole() !== "server";
}

export function switchMode(target: Mode, assign: (url: string) => void = (u) => window.location.assign(u)): void {
  assign(`${SWITCH_PREFIX}${target}`);
}
