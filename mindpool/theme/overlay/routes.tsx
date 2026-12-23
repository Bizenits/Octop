/**
 * Overlay of dashboard/src/routes/index.tsx.
 * Adds the Mindpool pages and picks the landing page by role: folder
 * projects on a work instance, the task workbench elsewhere.
 */
import { lazy } from "react";
import { Navigate } from "react-router-dom";
import {
  pathToKey as upstreamPathToKey,
  routeConfigs as upstreamRouteConfigs,
  resolveSelectedKey as upstreamResolveSelectedKey,
  type RouteConfig,
} from "../../../dashboard/src/routes/index.tsx";
import { cachedRole, refreshRole } from "../src/mindpool/role";

export * from "../../../dashboard/src/routes/index.tsx";

export const WORKBENCH_HOME_PATH = "/home";
export const WORKBENCH_NAV_KEY = "mindpool-home";

/** Mindpool pages: path prefix → sidebar key. */
export const MINDPOOL_PAGES: { path: string; key: string }[] = [
  { path: "/projects", key: "mindpool-projects" },
  { path: "/mindpool/work", key: "mindpool-work" },
  { path: "/mindpool/admin", key: "mindpool-admin" },
  { path: "/mindpool/enroll", key: "mindpool-admin" },
  { path: "/mindpool/records", key: "mindpool-records" },
  { path: "/mindpool/profile", key: "mindpool-profile" },
  { path: "/mindpool/twin", key: "mindpool-twin" },
  { path: "/mindpool/team", key: "mindpool-team" },
  { path: "/mindpool/devices", key: "mindpool-devices" },
  { path: "/mindpool/feishu", key: "mindpool-devices" },
  { path: "/mindpool/live", key: "mindpool-live" },
  { path: "/mindpool/archives", key: "mindpool-archives" },
  { path: "/mindpool/shared", key: "mindpool-archives" },
  { path: "/mindpool/mode", key: "mindpool-mode" },
  { path: WORKBENCH_HOME_PATH, key: WORKBENCH_NAV_KEY },
];

const TaskWorkbenchPage = lazy(() => import("../src/TaskWorkbench"));
const ProjectsPage = lazy(() => import("../src/Projects"));
const WorkModePage = lazy(() => import("../src/WorkMode"));
const AdminPage = lazy(() => import("../src/ServerAdmin/AdminPage"));
const EnrollPage = lazy(() => import("../src/ServerAdmin/EnrollPage"));
const MyRecordsPage = lazy(() => import("../src/WorkRecords/MyRecordsPage"));
const MyProfilePage = lazy(() => import("../src/Insights/MyProfilePage"));
const AuthorizePage = lazy(() => import("../src/Knowledge/AuthorizePage"));
const MyTwinPage = lazy(() => import("../src/Twin/MyTwinPage"));
const TeamPage = lazy(() => import("../src/Departments/TeamPage"));
const MyDevicesPage = lazy(() => import("../src/ServerAdmin/MyDevicesPage"));
const ArchivesPage = lazy(() => import("../src/Collab/ArchivesPage"));
const FeishuPage = lazy(() => import("../src/Minutes/FeishuPage"));
const LivePage = lazy(() => import("../src/Live/LivePage"));
const SharedPage = lazy(() => import("../src/Collab/SharedPage"));
const ModeSwitchPage = lazy(() => import("../src/ModeSwitch"));

refreshRole();

export function landingPath(): string {
  return cachedRole() === "work" ? "/projects" : WORKBENCH_HOME_PATH;
}

export const pathToKey: Record<string, string> = {
  ...upstreamPathToKey,
  ...Object.fromEntries(MINDPOOL_PAGES.map((p) => [p.path, p.key])),
};

export function resolveSelectedKey(pathname: string): string {
  const hit = MINDPOOL_PAGES.find(
    (p) => pathname === p.path || pathname.startsWith(`${p.path}/`),
  );
  if (hit) return hit.key;
  return upstreamResolveSelectedKey(pathname);
}

export const routeConfigs: RouteConfig[] = [
  { path: WORKBENCH_HOME_PATH, element: <TaskWorkbenchPage /> },
  { path: "/projects", element: <ProjectsPage /> },
  { path: "/projects/:projectId", element: <ProjectsPage /> },
  { path: "/mindpool/work", element: <WorkModePage /> },
  { path: "/mindpool/admin", element: <AdminPage /> },
  { path: "/mindpool/enroll", element: <EnrollPage /> },
  { path: "/mindpool/records", element: <MyRecordsPage /> },
  { path: "/mindpool/profile", element: <MyProfilePage /> },
  { path: "/mindpool/authorize", element: <AuthorizePage /> },
  { path: "/mindpool/twin", element: <MyTwinPage /> },
  { path: "/mindpool/team", element: <TeamPage /> },
  { path: "/mindpool/devices", element: <MyDevicesPage /> },
  { path: "/mindpool/archives", element: <ArchivesPage /> },
  { path: "/mindpool/feishu", element: <FeishuPage /> },
  { path: "/mindpool/live", element: <LivePage /> },
  { path: "/mindpool/shared/:token", element: <SharedPage /> },
  { path: "/mindpool/mode", element: <ModeSwitchPage /> },
  ...upstreamRouteConfigs.map((rc) =>
    rc.path === "/"
      ? { ...rc, element: <Navigate to={landingPath()} replace /> }
      : rc,
  ),
];
