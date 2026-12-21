/**
 * Overlay of dashboard/src/layouts/sidebarNav.tsx.
 * Puts "任务工作台" at the top of the sidebar.
 */
import { LayoutDashboard } from "lucide-react";
import "../src/i18n";
import type { OctopUser } from "../../../dashboard/src/api/modules/auth";
import {
  buildNavSections as upstreamBuildNavSections,
  type NavItem,
  type NavSection,
} from "../../../dashboard/src/layouts/sidebarNav.tsx";

export * from "../../../dashboard/src/layouts/sidebarNav.tsx";

export const WORKBENCH_NAV_KEY = "mindpool-home";

export const workbenchNavItem: NavItem = {
  key: WORKBENCH_NAV_KEY,
  path: "/home",
  icon: <LayoutDashboard size={16} strokeWidth={1.8} />,
  labelKey: "mindpool.nav.home",
};

/** Prepend the workbench to the first (ungrouped) block. */
export function withWorkbenchItem(sections: NavSection[]): NavSection[] {
  const rest = sections.map((section) => ({
    ...section,
    items: section.items.filter((item) => item.key !== WORKBENCH_NAV_KEY),
  }));
  const first = rest[0];
  if (first && !first.id && !first.groupKey && !first.title) {
    return [
      { ...first, items: [workbenchNavItem, ...first.items] },
      ...rest.slice(1),
    ];
  }
  return [{ items: [workbenchNavItem] }, ...rest];
}

export function buildNavSections(
  user: OctopUser | null,
  opts?: { mobileEnabled?: boolean },
): NavSection[] {
  return withWorkbenchItem(upstreamBuildNavSections(user, opts));
}
