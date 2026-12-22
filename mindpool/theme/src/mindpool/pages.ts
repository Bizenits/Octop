/**
 * Optional sidebar pages of the signed-in user (company server only): the
 * department page for managers, the digital twin page when the company opened it.
 *
 * The sidebar is built synchronously, so the answer is cached per user in
 * localStorage and checked once per page load; a changed answer reloads.
 */
import { request } from "@/api/request";
import { cachedRole } from "./role";

export interface OptionalPages {
  team: boolean;
  twin: boolean;
}

const NONE: OptionalPages = { team: false, twin: false };
const KEY = "mindpool:pages";
const asked = new Set<number>();

function read(userId: number): OptionalPages {
  try {
    const v = JSON.parse(window.localStorage.getItem(KEY) ?? "{}") as Partial<OptionalPages> & { user?: number };
    return v.user === userId ? { team: !!v.team, twin: !!v.twin } : NONE;
  } catch {
    return NONE;
  }
}

export function optionalPages(user: { id: number } | null): OptionalPages {
  if (!user || cachedRole() !== "server") return NONE;
  const known = read(user.id);
  if (!asked.has(user.id)) {
    asked.add(user.id);
    request<OptionalPages>("/mindpool/team/pages")
      .then((now) => {
        if (now.team === known.team && now.twin === known.twin) return;
        window.localStorage.setItem(KEY, JSON.stringify({ user: user.id, team: now.team, twin: now.twin }));
        // Reload only if the answer was really kept, or this would never end.
        if (read(user.id).team === now.team && read(user.id).twin === now.twin) window.location.reload();
      })
      .catch(() => undefined);
  }
  return known;
}
