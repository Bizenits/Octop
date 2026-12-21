/**
 * Overlay of dashboard/src/layouts/sidebarNavLayout.ts.
 *
 * The server only accepts upstream nav keys in the saved sidebar layout, so
 * the Mindpool entries stay out of the customizer and are always shown first.
 */
import {
  editorFromCatalog as upstreamEditorFromCatalog,
  sectionsFromLayout as upstreamSectionsFromLayout,
  type SidebarNavEditorState,
  type SidebarNavLayout,
} from "../../../dashboard/src/layouts/sidebarNavLayout.ts";
import {
  MINDPOOL_NAV_KEYS,
  withMindpoolItems,
  type NavItem,
  type NavSection,
} from "./sidebarNav";

export * from "../../../dashboard/src/layouts/sidebarNavLayout.ts";

function withoutWorkbench(sections: NavSection[]): NavSection[] {
  return sections
    .map((section) => ({
      ...section,
      items: section.items.filter((item) => !MINDPOOL_NAV_KEYS.has(item.key)),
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
  const ours: NavItem[] = sections.flatMap((s) =>
    s.items.filter((item) => MINDPOOL_NAV_KEYS.has(item.key)),
  );
  return ours.length ? withMindpoolItems(upstream, ours) : upstream;
}

export function editorFromCatalog(
  sections: NavSection[],
  layout: SidebarNavLayout | null,
): SidebarNavEditorState {
  return upstreamEditorFromCatalog(withoutWorkbench(sections), layout);
}
