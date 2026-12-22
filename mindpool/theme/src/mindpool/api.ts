/** Typed wrappers for the Mindpool extension's HTTP API. */
import { request, requestBlob, requestUpload } from "@/api/request";

const json = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

// ── Work instance ───────────────────────────────────────────────────────────

export type WorkStatus =
  | "unconfigured"
  | "not_enrolled"
  | "pending"
  | "enrolled"
  | "offline"
  | "locked"
  | "upgrade_required";

export interface ClientStatus {
  role: "work" | "personal";
  server_url: string;
  /** The address came from the installer or environment and cannot be changed here. */
  server_locked?: boolean;
  status: WorkStatus;
  user: { id?: number; label?: string };
  device: { device_id?: string; name?: string };
  pending: {
    user_code: string;
    verification_url: string;
    expires_at: number;
    /** Sign in with the company account in a browser on this computer. */
    sso: boolean;
  } | null;
  policy: {
    version: number;
    models: string[];
    default_model: string;
    daily_token_quota: number;
    record_level: string;
    lock_model_settings: boolean;
    /** Personal mode: work records go to the company only when this is on. */
    upload_records?: boolean;
    /** Personal mode: this person may add their own model keys. */
    own_keys?: boolean;
  } | null;
  /** What the company records in work mode; AI stays off until it is confirmed. */
  notice?: { version: number; text: string; confirmed: number; pending: boolean } | null;
  records_sent?: number;
  catalog?: ClientCatalogItem[];
  catalog_error?: string;
  last_sync_at: number;
  last_error: string;
  events_sent: number;
}

export type CatalogKind = "skill_package" | "expert";

export interface ClientCatalogItem {
  kind: CatalogKind;
  ref_id: string;
  name: string;
  description: string;
  required: boolean;
  note: string;
  size: number;
  installed: boolean;
  up_to_date: boolean;
}

export interface Overview {
  scanned_at: number;
  entries: { path: string; type: "dir" | "file" | "link"; size?: number; kind?: string; depth?: number }[];
  file_count: number;
  dir_count: number;
  total_size: number;
  kinds: Record<string, number>;
  key_files: string[];
  truncated: boolean;
}

export interface Project {
  project_id: string;
  name: string;
  path: string;
  agent_id: string;
  alias: string;
  created_at: number;
  folder_exists: boolean;
  agent_state: string;
  overview?: Overview | null;
  duplicate?: boolean;
}

export type FileOp = "added" | "modified" | "deleted";

export interface Turn {
  thread_id: string;
  message_id: string;
  at: number;
  reverted: boolean;
  title: string;
  agent_id: string;
  files: { path: string; rel: string; op: FileOp }[];
}

export interface ResultFile {
  path: string;
  name: string;
  size: number;
  mtime: number;
  op: FileOp;
  thread_id: string;
  message_id: string;
  thread_title: string;
}

export interface RewindResult {
  safe: { path: string; op: FileOp }[];
  changed_outside: { path: string; op: FileOp }[];
  can_apply: boolean;
  applied: string[];
  message?: string;
}

const enc = encodeURIComponent;

export const workApi = {
  status: () => request<ClientStatus>("/mindpool/client/status"),
  /** Start enrolling: `sso` signs in with the company account in this computer's browser. */
  enroll: (opts: { sso?: boolean; open_browser?: boolean } = {}) =>
    request<ClientStatus>(
      "/mindpool/client/enroll",
      json({ sso: opts.sso ?? true, open_browser: opts.open_browser ?? false }),
    ),
  sync: () => request<ClientStatus>("/mindpool/client/sync", { method: "POST" }),
  syncCatalog: () => request<ClientStatus>("/mindpool/client/catalog/sync", { method: "POST" }),
  installCatalogItem: (kind: CatalogKind, refId: string) =>
    request<ClientStatus>(`/mindpool/client/catalog/${kind}/${enc(refId)}/install`, { method: "POST" }),
  consent: (version: number) =>
    request<ClientStatus>("/mindpool/client/consent", json({ version })),
  setServer: (server_url: string) =>
    request<ClientStatus>("/mindpool/client/server", {
      ...json({ server_url }),
      method: "PUT",
    }),
  projects: () => request<Project[]>("/mindpool/projects"),
  createProject: (path: string, name?: string) =>
    request<Project>("/mindpool/projects", json({ path, name: name || undefined })),
  project: (id: string, refresh = false) =>
    request<Project>(`/mindpool/projects/${enc(id)}${refresh ? "?refresh=true" : ""}`),
  removeProject: (id: string) =>
    request<{ removed: boolean }>(`/mindpool/projects/${enc(id)}`, { method: "DELETE" }),
  turns: (id: string) => request<Turn[]>(`/mindpool/projects/${enc(id)}/turns`),
  results: (id: string) => request<ResultFile[]>(`/mindpool/projects/${enc(id)}/results`),
  open: (id: string, path: string, reveal: boolean) =>
    request<{ opened: boolean }>(`/mindpool/projects/${enc(id)}/open`, json({ path, reveal })),
  rewind: (id: string, turn: Turn, apply: boolean, overwrite: string[] = []) =>
    request<RewindResult>(
      `/mindpool/projects/${enc(id)}/turns/${enc(turn.thread_id)}/${enc(turn.message_id)}/rewind`,
      json({ apply, overwrite }),
    ),
  diff: (agentId: string, turn: Turn, hostPath: string) =>
    request<{ path: string; diff: string }>(
      `/agents/${enc(agentId)}/threads/${enc(turn.thread_id)}/messages/${enc(
        turn.message_id,
      )}/files/diff?path=${enc(hostPath)}`,
    ),
  dirs: (path: string) =>
    request<{ path: string; entries: { path: string; name: string }[] }>(
      `/filesystem/dirs?path=${enc(path)}`,
    ),
  roots: () => request<{ roots: string[] }>("/filesystem/roots"),
};

// ── Company server ──────────────────────────────────────────────────────────

export interface EnrollLookup {
  user_code: string;
  status: "pending" | "approved" | "denied" | "expired" | "consumed";
  device: { name?: string; os?: string; client_version?: string };
  expires_at: number;
  you: { id: number; label: string };
  /** Started from the computer's "sign in with company account" button. */
  sso?: boolean;
}

export interface Device {
  device_id: string;
  user_id: number;
  user_label?: string;
  name: string;
  os: string;
  client_version: string;
  status: string;
  created_at: number;
  last_seen_at: number;
  revoked_at: number;
  /** Which mode on that computer connected. */
  mode?: "work" | "personal";
}

export interface WorkPolicy {
  models: { id: string; provider: string; model: string; name?: string | null }[];
  default_model: string;
  daily_token_quota: number;
  record_level: RecordLevel;
  retention_days: number;
  redact_patterns: string[];
  notice_version: number;
  notice_text: string;
  refresh_seconds: number;
  min_client_version: string;
  lock_model_settings: boolean;
  approval_tools: string[];
}

export interface PersonalPolicy extends WorkPolicy {
  upload_records: boolean;
  allow_own_keys: boolean;
  own_key_users: number[];
}

export interface PersonalPolicyView {
  version: number;
  policy: PersonalPolicy;
  resolved_models: { id: string; provider: string; model: string; name?: string }[];
  available_models: { provider: string; model: string; name?: string }[];
  users: { id: number; label: string }[];
}

export interface PolicyView {
  version: number;
  policy: WorkPolicy;
  resolved_models: { id: string; provider: string; model: string; name?: string }[];
  available_models: { provider: string; model: string; name?: string }[];
}

export interface UsageRow {
  user_id: number;
  user_label: string;
  project_alias: string;
  model: string;
  mode?: "work" | "personal";
  /** Reported by the device: a model the employee brought the key for, outside the gateway and quota. */
  own_key?: boolean;
  calls: number;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  errors: number;
}

export interface SessionRow {
  device_id: string;
  user_id: number;
  user_label: string;
  session_id: string;
  project_alias: string;
  created_at: number;
  expires_at: number;
  calls: number;
  total_tokens: number;
}

export type RecordLevel = "metadata" | "summary" | "full";

export interface WorkRecordRow {
  id: string;
  ts: number;
  user_id: number;
  user_label?: string;
  device_id: string;
  level: RecordLevel;
  project_alias: string;
  project_name: string;
  title: string;
  question: string;
  model: string;
  outcome: string;
  tokens: number;
  file_count: number;
  tool_count: number;
}

export interface WorkRecordFile {
  path: string;
  op: FileOp;
  size?: number;
  kind?: string;
  content?: string;
  diff?: string;
}

export interface WorkRecord {
  id: string;
  record_id: string;
  ts: number;
  user_id: number;
  user_label?: string;
  level: RecordLevel;
  thread_id?: string;
  title?: string;
  project: { alias: string; name?: string };
  question?: string;
  answer?: string;
  reasoning?: string;
  tools?: { name: string; status: string; args?: string; result?: string }[];
  files?: WorkRecordFile[];
  model?: string;
  input_tokens?: number;
  output_tokens?: number;
  duration_ms?: number;
  outcome?: string;
  redactions?: number;
  tool_count: number;
  file_count: number;
}

export interface RecordQuery {
  user_id?: number;
  project?: string;
  q?: string;
  limit?: number;
  offset?: number;
}

export interface RecordView {
  id: string;
  ts: number;
  viewer_id: number;
  viewer_label: string;
  owner_id: number;
  owner_label: string;
  record_id: string;
  action: "list" | "open";
}

export interface ConsentRow {
  id: string;
  ts: number;
  user_id: number;
  user_label: string;
  device_id: string;
  version: number;
}

function query(q: RecordQuery): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(q)) {
    if (v !== undefined && v !== "" && v !== null) p.set(k, String(v));
  }
  const s = p.toString();
  return s ? `?${s}` : "";
}

export type ReleasePlatform = "mac_arm" | "mac_intel" | "win_x64" | "win_arm" | "linux_x64";

export interface ReleaseAsset {
  name: string;
  ext: string;
  sha256: string;
  size?: number;
  url?: string;
}

export interface Release {
  version: string;
  notes: string;
  required: boolean;
  published: boolean;
  assets: Partial<Record<ReleasePlatform, ReleaseAsset>>;
  created_at: number;
}

export interface ReleaseList {
  releases: Release[];
  latest: { tag: string } | null;
  min_version: string;
}

export interface AnalysisSettings {
  enabled: boolean;
  provider: string;
  model: string;
  interval_hours: number;
  max_records_per_run: number;
}

export interface AnalysisRun {
  id: string;
  started_at: number;
  finished_at: number;
  source: string;
  records: number;
  items: number;
  tokens: number;
  status: "running" | "ok" | "error";
  error: string;
}

export interface AnalysisView {
  settings: AnalysisSettings;
  models: { provider: string; model: string; name?: string | null }[];
  running: boolean;
  pending: number;
  runs: AnalysisRun[];
}

export type KnowledgeKind = "knowledge" | "practice" | "prompt" | "template";
export type KnowledgeStatus = "pending" | "approved" | "rejected";

export interface KnowledgeItem {
  id: string;
  kind: KnowledgeKind;
  title: string;
  content: string;
  tags: string[];
  sources: string[];
  user_id: number;
  user_label: string;
  project: string;
  status: KnowledgeStatus;
  created_at: number;
}

export interface WorkProfile {
  user_id: number;
  user_label: string;
  days: number;
  records: number;
  active_days: number;
  tokens: number;
  reverted: number;
  files: Partial<Record<FileOp, number>>;
  file_kinds: Record<string, number>;
  tools: Record<string, number>;
  projects: Record<string, number>;
  task_types: Record<string, number>;
  scored: number;
  avg_score: number | null;
  weekly_scores: { week: string; avg: number; count: number }[];
  recent: { record_id: string; ts: number; task_type: string; score: number; reason: string }[];
  knowledge_approved: number;
}

export interface PeopleRow {
  user_id: number;
  user_label: string;
  records: number;
  active_days: number;
  projects: number;
  tokens: number;
  files: number;
  reverted: number;
  scored: number;
  avg_score: number | null;
  knowledge_approved: number;
}

export interface PeopleOverview {
  days: number;
  people: PeopleRow[];
  daily: { day: string; records: number; tokens: number; people: number }[];
}

export interface CatalogItem {
  kind: CatalogKind;
  ref_id: string;
  required: boolean;
  note: string;
  name: string;
  description: string;
  files: number;
  size: number;
  updated_at: number;
}

export interface CatalogView {
  items: CatalogItem[];
  available: Record<CatalogKind, { ref_id: string; name: string; description: string }[]>;
}

export const serverApi = {
  catalog: () => request<CatalogView>("/mindpool/admin/catalog"),
  putCatalog: (kind: CatalogKind, refId: string, required: boolean, note = "") =>
    request<{ items: CatalogItem[] }>(`/mindpool/admin/catalog/${kind}/${enc(refId)}`, {
      ...json({ required, note }),
      method: "PUT",
    }),
  deleteCatalog: (kind: CatalogKind, refId: string) =>
    request<{ items: CatalogItem[] }>(`/mindpool/admin/catalog/${kind}/${enc(refId)}`, { method: "DELETE" }),
  analysis: () => request<AnalysisView>("/mindpool/admin/analysis"),
  saveAnalysis: (s: AnalysisSettings) =>
    request<AnalysisSettings>("/mindpool/admin/analysis", { ...json(s), method: "PUT" }),
  runAnalysis: () => request<{ started: boolean }>("/mindpool/admin/analysis/run", { method: "POST" }),
  knowledge: (status: KnowledgeStatus | "" = "") =>
    request<KnowledgeItem[]>(`/mindpool/admin/knowledge${status ? `?status=${status}` : ""}`),
  patchKnowledge: (
    id: string,
    patch: Partial<Pick<KnowledgeItem, "title" | "content" | "tags" | "kind" | "status">>,
  ) => request<{ updated: boolean }>(`/mindpool/admin/knowledge/${enc(id)}`, { ...json(patch), method: "PATCH" }),
  exportKnowledge: () => requestBlob("/mindpool/admin/knowledge/export"),
  myProfile: (days: number) => request<WorkProfile>(`/mindpool/me/profile?days=${days}`),
  profiles: (days: number) => request<PeopleOverview>(`/mindpool/admin/profiles?days=${days}`),
  profile: (userId: number, days: number) =>
    request<WorkProfile>(`/mindpool/admin/profiles/${userId}?days=${days}`),
  releases: () => request<ReleaseList>("/mindpool/admin/releases"),
  createRelease: (version: string, notes: string, required: boolean) =>
    request<Release>("/mindpool/admin/releases", json({ version, notes, required })),
  patchRelease: (version: string, patch: Partial<Pick<Release, "notes" | "required" | "published">>) =>
    request<Release>(`/mindpool/admin/releases/${enc(version)}`, { ...json(patch), method: "PATCH" }),
  deleteRelease: (version: string) =>
    request<{ deleted: boolean }>(`/mindpool/admin/releases/${enc(version)}`, { method: "DELETE" }),
  uploadAsset: (
    version: string,
    platform: ReleasePlatform,
    file: File,
    onProgress?: (percent: number) => void,
  ) => {
    const body = new FormData();
    body.append("file", file);
    return requestUpload<Release>(
      `/mindpool/admin/releases/${enc(version)}/assets/${platform}/upload`,
      body,
      {},
      onProgress,
    );
  },
  linkAsset: (version: string, platform: ReleasePlatform, url: string, sha256: string) =>
    request<Release>(`/mindpool/admin/releases/${enc(version)}/assets/${platform}/link`, {
      ...json({ url, sha256 }),
      method: "PUT",
    }),
  removeAsset: (version: string, platform: ReleasePlatform) =>
    request<Release>(`/mindpool/admin/releases/${enc(version)}/assets/${platform}`, {
      method: "DELETE",
    }),
  myRecords: (q: RecordQuery = {}) => request<WorkRecordRow[]>(`/mindpool/me/records${query(q)}`),
  myRecord: (id: string) => request<WorkRecord>(`/mindpool/me/records/${enc(id)}`),
  records: (q: RecordQuery = {}) => request<WorkRecordRow[]>(`/mindpool/admin/records${query(q)}`),
  record: (id: string) => request<WorkRecord>(`/mindpool/admin/records/${enc(id)}`),
  recordViews: () => request<RecordView[]>("/mindpool/admin/record-views"),
  consents: () => request<ConsentRow[]>("/mindpool/admin/consents"),
  lookup: (code: string) => request<EnrollLookup>(`/mindpool/enroll/lookup?code=${enc(code)}`),
  decide: (user_code: string, approve: boolean) =>
    request<{ status: string; redirect?: string }>(
      "/mindpool/enroll/decide",
      json({ user_code, approve }),
    ),
  myDevices: () => request<Device[]>("/mindpool/me/devices"),
  revokeMine: (id: string) =>
    request<{ revoked: boolean }>(`/mindpool/me/devices/${enc(id)}/revoke`, { method: "POST" }),
  devices: () => request<Device[]>("/mindpool/admin/devices"),
  revoke: (id: string) =>
    request<{ revoked: boolean }>(`/mindpool/admin/devices/${enc(id)}/revoke`, { method: "POST" }),
  policy: () => request<PolicyView>("/mindpool/admin/policy"),
  savePolicy: (p: WorkPolicy) =>
    request<{ version: number }>("/mindpool/admin/policy", { ...json(p), method: "PUT" }),
  personalPolicy: () => request<PersonalPolicyView>("/mindpool/admin/policy/personal"),
  savePersonalPolicy: (p: PersonalPolicy) =>
    request<{ version: number }>("/mindpool/admin/policy/personal", { ...json(p), method: "PUT" }),
  usage: (days: number) =>
    request<{ days: number; rows: UsageRow[] }>(`/mindpool/admin/usage?days=${days}`),
  sessions: () => request<SessionRow[]>("/mindpool/admin/sessions"),
};
