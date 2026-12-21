/**
 * Overlay of dashboard/src/layouts/sidebarNavLayout.ts.
 *
 * The server only accepts upstream nav keys in the saved sidebar layout, so
 * the workbench entry stays out of the customizer and is always shown first.
 */
import {
  editorFromCatalog as upstreamEditorFromCatalog,
  sectionsFromLayout as upstreamSectionsFromLayout,
  type SidebarNavEditorState,
  type SidebarNavLayout,
} from "../../../dashboard/src/layouts/sidebarNavLayout.ts";
import {
  WORKBENCH_NAV_KEY,
  withWorkbenchItem,
  type NavSection,
} from "./sidebarNav";

export * from "../../../dashboard/src/layouts/sidebarNavLayout.ts";

function withoutWorkbench(sections: NavSection[]): NavSection[] {
  return sections
    .map((section) => ({
      ...section,
      items: section.items.filter((item) => item.key !== WORKBENCH_NAV_KEY),
    }))
    .filter((section) => section.items.length > 0);
}

export function sectionsFromLayout(
  sections: NavSection[],
  layout: SidebarNavLayout | null,
): NavSection[] {
  const upstream = upstreamSectionsFromLayout(
    withoutWorkbench(sections),
    layout,
  );
  const hasWorkbench = sections.some((s) =>
    s.items.some((item) => item.key === WORKBENCH_NAV_KEY),
  );
  return hasWorkbench ? withWorkbenchItem(upstream) : upstream;
}

export function editorFromCatalog(
  sections: NavSection[],
  layout: SidebarNavLayout | null,
): SidebarNavEditorState {
  return upstreamEditorFromCatalog(withoutWorkbench(sections), layout);
}
