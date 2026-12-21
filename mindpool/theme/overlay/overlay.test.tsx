import { describe, expect, it } from "vitest";
import { isValidElement } from "react";
// Imported through the overlay plugin, exactly as the dashboard sees them.
import {
  routeConfigs,
  resolveSelectedKey,
  pathToKey,
} from "../../../dashboard/src/routes/index.tsx";
import { buildNavSections } from "../../../dashboard/src/layouts/sidebarNav.tsx";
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

describe("sidebar overlay", () => {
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
