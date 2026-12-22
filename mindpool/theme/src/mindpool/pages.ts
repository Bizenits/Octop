/**
 * Optional sidebar pages of the signed-in user (company server only): the
 * department page for managers, the digital twin page when the company opened it,
 * the admin page for auditors and business admins, who are not Octop admins.
 *
 * The sidebar is built synchronously, so the answer is cached per user in
 * localStorage and checked once per page load; a changed answer reloads.
 */
import { request } from "@/api/request";
import { cachedRole } from "./role";

export interface OptionalPages {
  team: boolean;
  twin: boolean;
  admin: boolean;
}

const NAMES = ["team", "twin", "admin"] as const;
const NONE: OptionalPages = { team: false, twin: false, admin: false };
const KEY = "mindpool:pages";
const asked = new Set<number>();

const same = (a: OptionalPages, b: OptionalPages) => NAMES.every((n) => a[n] === b[n]);

function pick(v: Partial<OptionalPages>): OptionalPages {
  return { team: !!v.team, twin: !!v.twin, admin: !!v.admin };
}

function read(userId: number): OptionalPages {
  try {
    const v = JSON.parse(window.localStorage.getItem(KEY) ?? "{}") as Partial<OptionalPages> & { user?: number };
    return v.user === userId ? pick(v) : NONE;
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
      .then((answer) => {
        const now = pick(answer);
        if (same(now, known)) return;
        window.localStorage.setItem(KEY, JSON.stringify({ user: user.id, ...now }));
        // Reload only if the answer was really kept, or this would never end.
        if (same(read(user.id), now)) window.location.reload();
      })
      .catch(() => undefined);
  }
  return known;
}
