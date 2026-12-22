/**
 * Overlay of dashboard/src/layouts/sidebarNav.tsx.
 * Puts the Mindpool entries at the top of the sidebar, by role.
 */
import { ArrowLeftRight, FolderKanban, LayoutDashboard, MonitorSmartphone, ShieldCheck, NotebookText, UserRoundSearch } from "lucide-react";
import "../src/i18n";
import type { OctopUser } from "../../../dashboard/src/api/modules/auth";
import {
  buildNavSections as upstreamBuildNavSections,
  type NavItem,
  type NavSection,
} from "../../../dashboard/src/layouts/sidebarNav.tsx";
import { cachedRole, type MindpoolRole } from "../src/mindpool/role";
import { canSwitchMode, currentMode } from "../src/ModeSwitch/mode";
import ModeToggle from "../src/ModeSwitch/ModeToggle";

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

const recordsNavItem: NavItem = {
  key: "mindpool-records",
  path: "/mindpool/records",
  icon: <NotebookText size={16} strokeWidth={1.8} />,
  labelKey: "mindpool.nav.records",
};

const profileNavItem: NavItem = {
  key: "mindpool-profile",
  path: "/mindpool/profile",
  icon: <UserRoundSearch size={16} strokeWidth={1.8} />,
  labelKey: "mindpool.nav.profile",
};

const modeNavItem: NavItem = {
  key: "mindpool-mode",
  path: "/mindpool/mode",
  icon: <ArrowLeftRight size={16} strokeWidth={1.8} />,
  labelKey: "mindpool.nav.mode",
};

/** Desktop client: the mode switch itself, first in the sidebar, labelled with the current mode. */
function modeToggleItem(): NavItem {
  return {
    ...modeNavItem,
    icon: <ModeToggle />,
    labelKey: `mindpool.mode.navLabel.${currentMode()}`,
  };
}

/** Personal mode connected with a company account: the same page, named for what it is there. */
const connectNavItem: NavItem = { ...workNavItem, labelKey: "mindpool.nav.connect" };

/** The keys the sidebar customizer must never see (the server rejects them). */
export const MINDPOOL_NAV_KEYS = new Set([
  WORKBENCH_NAV_KEY,
  projectsNavItem.key,
  workNavItem.key,
  adminNavItem.key,
  recordsNavItem.key,
  profileNavItem.key,
  modeNavItem.key,
]);

export function mindpoolNavItems(
  role: MindpoolRole,
  user: OctopUser | null,
  desktop: boolean = canSwitchMode(),
): NavItem[] {
  const mode = desktop ? [modeToggleItem()] : [];
  if (role === "work") return [...mode, projectsNavItem, workbenchNavItem, workNavItem];
  if (role === "personal") return [...mode, workbenchNavItem, connectNavItem];
  if (role === "server")
    return user?.role === "admin"
      ? [workbenchNavItem, recordsNavItem, profileNavItem, adminNavItem]
      : [workbenchNavItem, recordsNavItem, profileNavItem];
  return [...mode, workbenchNavItem];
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
