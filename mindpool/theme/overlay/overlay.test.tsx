import { describe, expect, it } from "vitest";
import { isValidElement } from "react";
// Imported through the overlay plugin, exactly as the dashboard sees them.
import {
  routeConfigs,
  resolveSelectedKey,
  pathToKey,
} from "../../../dashboard/src/routes/index.tsx";
import { buildNavSections } from "../../../dashboard/src/layouts/sidebarNav.tsx";
import { useGitHubStarInvite } from "../../../dashboard/src/hooks/useGitHubStarInvite.tsx";
import {
  editorFromCatalog,
  sectionsFromLayout,
} from "../../../dashboard/src/layouts/sidebarNavLayout.ts";

const user = null;

describe("routes overlay", () => {
  it("adds /home and lands there from /", () => {
    expect(routeConfigs[0].path).toBe("/home");
    const root = routeConfigs.find((rc) => rc.path === "/");
    expect(isValidElement(root?.element)).toBe(true);
    const props = (root!.element as { props: { to: string } }).props;
    expect(props.to).toBe("/home");
    expect(resolveSelectedKey("/home")).toBe("mindpool-home");
    expect(pathToKey["/chat"]).toBe("chat");
  });
  it("keeps upstream routes", () => {
    expect(routeConfigs.some((rc) => rc.path === "/experts")).toBe(true);
  });
});

describe("upstream invitation", () => {
  it("never asks for a GitHub star", () => {
    // Outside React the upstream hook would throw.
    expect(useGitHubStarInvite("/chat", 1, true)).toBeUndefined();
  });
});

describe("sidebar overlay", () => {
  it("keeps plugin pages in their own group", () => {
    const app = { key: "app:demo:main", plugin_id: "demo", app_id: "main", name: "Demo" };
    const sections = buildNavSections(user, { pluginApps: [app as never] });
    expect(sections.find((s) => s.id === "apps")?.items[0].label).toBe("Demo");
  });
  it("puts the workbench first", () => {
    const sections = buildNavSections(user);
    expect(sections[0].items[0].key).toBe("mindpool-home");
    expect(sections[0].items[1].key).toBe("chat");
  });
  it("keeps the workbench first under a saved layout", () => {
    const sections = buildNavSections(user);
    const shown = sectionsFromLayout(sections, {
      groups: [],
      items: [{ key: "chat" }],
    });
    expect(shown[0].items.map((i) => i.key)).toEqual(["mindpool-home", "chat"]);
  });
  it("leaves the workbench out of the customizer", () => {
    const editor = editorFromCatalog(buildNavSections(user), null);
    const all = [
      ...editor.ungrouped,
      ...editor.hidden,
      ...Object.values(editor.itemsByGroup).flat(),
    ];
    expect(all).not.toContain("mindpool-home");
    expect(all).toContain("chat");
  });
});

describe("mindpool items by role", () => {
  it("shows projects first on a work instance", async () => {
    const { mindpoolNavItems, withMindpoolItems } = await import("./sidebarNav");
    const sections = withMindpoolItems(buildNavSections(user), mindpoolNavItems("work", null));
    expect(sections[0].items.map((i) => i.key).filter((k) => k !== "mindpool-mode").slice(0, 3)).toEqual([
      "mindpool-projects",
      "mindpool-home",
      "mindpool-work",
    ]);
  });
  it("shows enrollment admin only to server admins", async () => {
    const { mindpoolNavItems } = await import("./sidebarNav");
    expect(mindpoolNavItems("server", null).map((i) => i.key)).toEqual([
      "mindpool-home",
      "mindpool-live",
      "mindpool-records",
      "mindpool-profile",
      "mindpool-archives",
      "mindpool-devices",
    ]);
    const admin = { role: "admin" } as never;
    expect(mindpoolNavItems("server", admin).map((i) => i.key)).toContain("mindpool-admin");
  });
  it("offers the mode switch only in the desktop client", async () => {
    const { mindpoolNavItems } = await import("./sidebarNav");
    expect(mindpoolNavItems(null, null, false).map((i) => i.key)).toEqual(["mindpool-home"]);
    expect(mindpoolNavItems(null, null, true).map((i) => i.key)).toContain("mindpool-mode");
    expect(mindpoolNavItems("work", null, true).map((i) => i.key)).toContain("mindpool-mode");
    expect(mindpoolNavItems("server", null, true).map((i) => i.key)).not.toContain("mindpool-mode");
  });
  it("gives connected personal mode the company connection page, not projects", async () => {
    const { mindpoolNavItems } = await import("./sidebarNav");
    const items = mindpoolNavItems("personal", null, true);
    expect(items.map((i) => i.key)).toEqual(["mindpool-mode", "mindpool-home", "mindpool-work"]);
    expect(items[2].labelKey).toBe("mindpool.nav.connect");
  });
  it("selects the projects key for project pages", () => {
    expect(resolveSelectedKey("/projects/abc")).toBe("mindpool-projects");
    expect(resolveSelectedKey("/mindpool/enroll")).toBe("mindpool-admin");
  });
});
