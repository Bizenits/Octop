/**
 * Overlay of dashboard/src/layouts/sidebarNav.tsx.
 * Puts the Mindpool entries at the top of the sidebar, by role.
 */
import { FolderKanban, LayoutDashboard, MonitorSmartphone, ShieldCheck } from "lucide-react";
import "../src/i18n";
import type { OctopUser } from "../../../dashboard/src/api/modules/auth";
import {
  buildNavSections as upstreamBuildNavSections,
  type NavItem,
  type NavSection,
} from "../../../dashboard/src/layouts/sidebarNav.tsx";
import { cachedRole, type MindpoolRole } from "../src/mindpool/role";

export * from "../../../dashboard/src/layouts/sidebarNav.tsx";

export const WORKBENCH_NAV_KEY = "mindpool-home";

export const workbenchNavItem: NavItem = {
  key: WORKBENCH_NAV_KEY,
  path: "/home",
  icon: <LayoutDashboard size={16} strokeWidth={1.8} />,
  labelKey: "mindpool.nav.home",
};

const projectsNavItem: NavItem = {
  key: "mindpool-projects",
  path: "/projects",
  icon: <FolderKanban size={16} strokeWidth={1.8} />,
  labelKey: "mindpool.nav.projects",
};

const workNavItem: NavItem = {
  key: "mindpool-work",
  path: "/mindpool/work",
  icon: <MonitorSmartphone size={16} strokeWidth={1.8} />,
  labelKey: "mindpool.nav.work",
};

const adminNavItem: NavItem = {
  key: "mindpool-admin",
  path: "/mindpool/admin",
  icon: <ShieldCheck size={16} strokeWidth={1.8} />,
  labelKey: "mindpool.nav.admin",
};

/** The keys the sidebar customizer must never see (the server rejects them). */
export const MINDPOOL_NAV_KEYS = new Set([
  WORKBENCH_NAV_KEY,
  projectsNavItem.key,
  workNavItem.key,
  adminNavItem.key,
]);

export function mindpoolNavItems(
  role: MindpoolRole,
  user: OctopUser | null,
): NavItem[] {
  if (role === "work") return [projectsNavItem, workbenchNavItem, workNavItem];
  if (role === "server" && user?.role === "admin")
    return [workbenchNavItem, adminNavItem];
  return [workbenchNavItem];
}

/** Prepend Mindpool items to the first (ungrouped) block. */
export function withMindpoolItems(
  sections: NavSection[],
  items: NavItem[] = [workbenchNavItem],
): NavSection[] {
  const rest = sections.map((section) => ({
    ...section,
    items: section.items.filter((item) => !MINDPOOL_NAV_KEYS.has(item.key)),
  }));
  const first = rest[0];
  if (first && !first.id && !first.groupKey && !first.title) {
    return [{ ...first, items: [...items, ...first.items] }, ...rest.slice(1)];
  }
  return [{ items }, ...rest];
}

/** Kept for compatibility with the first theme version. */
export const withWorkbenchItem = (sections: NavSection[]) =>
  withMindpoolItems(sections);

export function buildNavSections(
  user: OctopUser | null,
  opts?: { mobileEnabled?: boolean },
): NavSection[] {
  return withMindpoolItems(
    upstreamBuildNavSections(user, opts),
    mindpoolNavItems(cachedRole(), user),
  );
}
