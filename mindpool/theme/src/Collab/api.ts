/** Collaboration (batch 15): archives, team space, read-only links, server jobs, document sources. */
import { request, requestBlob } from "@/api/request";

const enc = encodeURIComponent;
const ADMIN = "/mindpool/admin";
const send = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export interface ArchiveLink {
  id: string;
  created_at: number;
  expires_at: number;
  revoked_at: number;
  views: number;
  active: boolean;
}

export interface Archive {
  id: string;
  ts: number;
  user_id: number;
  user_label: string;
  project_name: string;
  title: string;
  note: string;
  files: { path: string; size: number; sha256: string }[];
  size: number;
  team: boolean;
  groups: string[];
  source: "employee" | "job";
  links?: ArchiveLink[];
  owner?: boolean;
}

export interface JobSchedule {
  kind: "daily" | "weekdays" | "weekly" | "hours";
  time: string;
  weekday: number;
  every_hours: number;
}

export interface JobBody {
  name: string;
  prompt: string;
  schedule: JobSchedule;
  use_knowledge: boolean;
  knowledge_query: string;
  group_ids: string[];
  robots: boolean;
  enabled: boolean;
}

export interface Job extends JobBody {
  id: string;
  next_at: number;
  running: boolean;
  last: { status: string; started_at: number; error: string } | null;
}

export interface JobRun {
  id: string;
  started_at: number;
  finished_at: number;
  status: "running" | "ok" | "error";
  trigger: string;
  output: string;
  archive_id: string;
  error: string;
}

export type SourceKind = "feishu_folder" | "feishu_wiki" | "feishu_tasks" | "webdav";
export const SOURCE_KINDS: SourceKind[] = ["feishu_folder", "feishu_wiki", "feishu_tasks", "webdav"];

export interface SourceBody {
  name: string;
  kind: SourceKind;
  kb_id: string;
  enabled: boolean;
  interval_hours: number;
  folder_token: string;
  space_id: string;
  tasklist_guid: string;
  app_id: string;
  app_secret?: string;
  url: string;
  username: string;
  password?: string;
  prefix: string;
}

export interface DocSource extends SourceBody {
  id: string;
  kb_name: string;
  documents: number;
  running: boolean;
  has_secret: boolean;
  has_password: boolean;
  last_run_at: number;
  last_status: "" | "ok" | "partial" | "failed";
  last_error: string;
  last_counts: { found?: number; added?: number; updated?: number; removed?: number; failed?: number };
}

export const collabApi = {
  // employee, on a work instance
  archive: (projectId: string, body: { paths: string[]; title: string; note: string; team: boolean }) =>
    request<{ id: string; files: number; team: boolean }>(`/mindpool/projects/${enc(projectId)}/archive`, send("POST", body)),
  // employee, on the company server
  mine: () => request<{ items: Archive[] }>(`/mindpool/me/archives`),
  space: () => request<{ items: Archive[] }>(`/mindpool/space/archives`),
  setTeam: (id: string, team: boolean) => request<Archive>(`/mindpool/me/archives/${enc(id)}/team`, send("PUT", { team })),
  link: (id: string, days: number) =>
    request<{ token: string; path: string; days: number }>(`/mindpool/me/archives/${enc(id)}/links`, send("POST", { days })),
  revoke: (id: string) => request<{ revoked: number }>(`/mindpool/me/archives/${enc(id)}/links`, { method: "DELETE" }),
  remove: (id: string) => request<{ ok: boolean }>(`/mindpool/me/archives/${enc(id)}`, { method: "DELETE" }),
  file: (id: string, n: number) => requestBlob(`/mindpool/archives/${enc(id)}/files/${n}`),
  shared: (token: string) => request<Archive>(`/mindpool/shared/${enc(token)}`),
  sharedFile: (token: string, n: number) => requestBlob(`/mindpool/shared/${enc(token)}/files/${n}`),
  // admin
  allArchives: () => request<{ items: Archive[] }>(`${ADMIN}/archives`),
  adminFile: (id: string, n: number) => requestBlob(`${ADMIN}/archives/${enc(id)}/files/${n}`),
  jobs: () =>
    request<{ items: Job[]; groups: { id: string; name: string }[]; robots: number; model_ready: boolean }>(`${ADMIN}/jobs`),
  addJob: (b: JobBody) => request<Job>(`${ADMIN}/jobs`, send("POST", b)),
  saveJob: (id: string, b: JobBody) => request<Job>(`${ADMIN}/jobs/${enc(id)}`, send("PUT", b)),
  deleteJob: (id: string) => request<{ ok: boolean }>(`${ADMIN}/jobs/${enc(id)}`, { method: "DELETE" }),
  runJob: (id: string) => request<{ started: boolean }>(`${ADMIN}/jobs/${enc(id)}/run`, send("POST", {})),
  jobRuns: (id: string) => request<{ items: JobRun[] }>(`${ADMIN}/jobs/${enc(id)}/runs`),
  sources: () => request<{ items: DocSource[]; bases: { id: string; name: string }[] }>(`${ADMIN}/doc-sources`),
  addSource: (b: SourceBody) => request<DocSource>(`${ADMIN}/doc-sources`, send("POST", b)),
  saveSource: (id: string, b: SourceBody) => request<DocSource>(`${ADMIN}/doc-sources/${enc(id)}`, send("PUT", b)),
  deleteSource: (id: string, remove_documents: boolean) =>
    request<{ removed: number }>(`${ADMIN}/doc-sources/${enc(id)}/delete`, send("POST", { remove_documents })),
  syncSource: (id: string) => request<{ started: boolean }>(`${ADMIN}/doc-sources/${enc(id)}/sync`, send("POST", {})),
};

/** "工作日 09:00", "每 6 小时" … for a schedule; t is i18next's. */
export function scheduleText(s: JobSchedule, t: (k: string, o?: Record<string, unknown>) => string): string {
  if (s.kind === "hours") return t("mindpool.collab.every", { n: s.every_hours });
  if (s.kind === "weekly") return `${t(`mindpool.collab.weekday.${s.weekday}`)} ${s.time}`;
  return `${t(`mindpool.collab.kind.${s.kind}`)} ${s.time}`;
}

/** The full address of a read-only link on this server. */
export function linkUrl(path: string, origin: string = window.location.origin): string {
  return `${origin}${path}`;
}
