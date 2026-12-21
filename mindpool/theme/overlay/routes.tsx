/**
 * Overlay of dashboard/src/routes/index.tsx.
 * Adds the task workbench at /home and makes it the landing page.
 */
import { lazy } from "react";
import { Navigate } from "react-router-dom";
import {
  pathToKey as upstreamPathToKey,
  routeConfigs as upstreamRouteConfigs,
  resolveSelectedKey as upstreamResolveSelectedKey,
  type RouteConfig,
} from "../../../dashboard/src/routes/index.tsx";

export * from "../../../dashboard/src/routes/index.tsx";

export const WORKBENCH_HOME_PATH = "/home";
export const WORKBENCH_NAV_KEY = "mindpool-home";

const TaskWorkbenchPage = lazy(() => import("../src/TaskWorkbench"));

export const pathToKey: Record<string, string> = {
  ...upstreamPathToKey,
  [WORKBENCH_HOME_PATH]: WORKBENCH_NAV_KEY,
};

export function resolveSelectedKey(pathname: string): string {
  if (pathname === WORKBENCH_HOME_PATH) return WORKBENCH_NAV_KEY;
  return upstreamResolveSelectedKey(pathname);
}

export const routeConfigs: RouteConfig[] = [
  { path: WORKBENCH_HOME_PATH, element: <TaskWorkbenchPage /> },
  ...upstreamRouteConfigs.map((rc) =>
    rc.path === "/"
      ? { ...rc, element: <Navigate to={WORKBENCH_HOME_PATH} replace /> }
      : rc,
  ),
];
