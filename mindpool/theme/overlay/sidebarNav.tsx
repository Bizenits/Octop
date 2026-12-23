/**
 * Overlay of dashboard/src/layouts/sidebarNav.tsx.
 * Puts the Mindpool entries at the top of the sidebar, by role.
 */
import { Archive, ArrowLeftRight, Copy, FolderKanban, Laptop, LayoutDashboard, MonitorSmartphone, Radio, ShieldCheck, NotebookText, UserRoundSearch, UsersRound } from "lucide-react";
import "../src/i18n";
import type { OctopUser } from "../../../dashboard/src/api/modules/auth";
import {
  buildNavSections as upstreamBuildNavSections,
  type NavItem,
  type NavSection,
} from "../../../dashboard/src/layouts/sidebarNav.tsx";
import { cachedRole, type MindpoolRole } from "../src/mindpool/role";
import { optionalPages } from "../src/mindpool/pages";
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

const teamNavItem: NavItem = {
  key: "mindpool-team",
  path: "/mindpool/team",
  icon: <UsersRound size={16} strokeWidth={1.8} />,
  labelKey: "mindpool.dept.nav",
};

const twinNavItem: NavItem = {
  key: "mindpool-twin",
  path: "/mindpool/twin",
  icon: <Copy size={16} strokeWidth={1.8} />,
  labelKey: "mindpool.twin.nav",
};

const archivesNavItem: NavItem = {
  key: "mindpool-archives",
  path: "/mindpool/archives",
  icon: <Archive size={16} strokeWidth={1.8} />,
  labelKey: "mindpool.collab.nav",
};

const liveNavItem: NavItem = {
  key: "mindpool-live",
  path: "/mindpool/live",
  icon: <Radio size={16} strokeWidth={1.8} />,
  labelKey: "mindpool.live.nav",
};

const devicesNavItem: NavItem = {
  key: "mindpool-devices",
  path: "/mindpool/devices",
  icon: <Laptop size={16} strokeWidth={1.8} />,
  labelKey: "mindpool.devices.nav",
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
  teamNavItem.key,
  twinNavItem.key,
  devicesNavItem.key,
  liveNavItem.key,
  archivesNavItem.key,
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
  if (role === "server") {
    const pages = optionalPages(user);
    return [
      workbenchNavItem,
      liveNavItem,
      recordsNavItem,
      profileNavItem,
      ...(pages.twin ? [twinNavItem] : []),
      ...(pages.team ? [teamNavItem] : []),
      archivesNavItem,
      devicesNavItem,
      ...(user?.role === "admin" || pages.admin ? [adminNavItem] : []),
    ];
  }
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
  opts?: Parameters<typeof upstreamBuildNavSections>[1],
): NavSection[] {
  return withMindpoolItems(
    upstreamBuildNavSections(user, opts),
    mindpoolNavItems(cachedRole(), user),
  );
}
