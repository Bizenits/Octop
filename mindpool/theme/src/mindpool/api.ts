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
    /** The department whose settings apply; empty: the company's. */
    department?: string;
    calls_per_minute?: number;
    /** Where department-level settings come from; empty from older servers. */
    sources?: Record<string, SettingSource>;
    /** Work mode: faint name and date across pages, and a top strip. */
    watermark?: boolean;
    banner?: boolean;
    banner_text?: string;
    /** Work mode, servers from 1.13.0: the employee may share running conversations to the web. */
    live_view?: boolean;
    /** Connector kinds allowed in work mode; null: all. */
    connectors?: string[] | null;
    command_guard?: CommandGuard;
  } | null;
  /** What the company records in work mode; AI stays off until it is confirmed. */
  notice?: { version: number; text: string; confirmed: number; pending: boolean } | null;
  records_sent?: number;
  catalog?: ClientCatalogItem[];
  catalog_error?: string;
  last_sync_at: number;
  last_error: string;
  events_sent: number;
  /** Live view on the web (clients from 1.13.0). */
  live?: import("../Live/api").ClientLive;
}

export type CatalogKind = "skill_package" | "expert";

export interface ClientCatalogItem {
  kind: CatalogKind;
  ref_id: string;
  name: string;
  /** "pilot" while the company tries it with a few departments. */
  stage?: "pilot" | "official";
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
  /** Company model for this project; empty follows the default (batch 17). */
  model?: string;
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
  op: FileOp | "office";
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
  setProjectModel: (id: string, model: string) =>
    request<Project>(`/mindpool/projects/${enc(id)}/model`, { ...json({ model }), method: "PUT" }),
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
  models: {
    id: string;
    provider: string;
    model: string;
    name?: string | null;
    /** Tried in order when this channel fails (batch 16). */
    fallbacks?: { provider: string; model: string }[];
  }[];
  default_model: string;
  daily_token_quota: number;
  /** Calls per person per minute; 0 means no limit (batch 16). */
  calls_per_minute?: number;
  /** Work mode marks (batch 17). */
  watermark?: boolean;
  banner?: boolean;
  banner_text?: string;
  live_view?: boolean;
  record_level: RecordLevel;
  retention_days: number;
  redact_patterns: string[];
  notice_version: number;
  notice_text: string;
  refresh_seconds: number;
  min_client_version: string;
  lock_model_settings: boolean;
  approval_tools: string[];
  auto_model?: AutoModel;
  connector_access?: "all" | "listed";
  connectors?: string[];
  command_guard?: CommandGuard;
  command_rules?: { pattern: string; description: string }[];
}

export type CommandGuard = "warn" | "require_approval" | "block";

/** The "auto" model: which real model each kind of call goes to. */
export interface AutoModel {
  enabled: boolean;
  text_model: string;
  vision_model: string;
  long_model: string;
  long_chars: number;
}

export interface ConnectorKind {
  kind: string;
  label: string;
}

/** A department's own settings; a missing field keeps the company's. */
export interface PolicyOverride {
  models?: WorkPolicy["models"] | null;
  default_model?: string | null;
  daily_token_quota?: number | null;
  calls_per_minute?: number | null;
  approval_tools?: string[] | null;
  connector_access?: "all" | "listed" | null;
  connectors?: string[] | null;
}

/** One person's own settings, over their departments (batch 17). */
export interface PersonException {
  note: string;
  /** Last day it applies, YYYY-MM-DD; empty for no end. */
  until: string;
  work: PolicyOverride;
  personal: PolicyOverride;
}

export interface PersonExceptionRow extends PersonException {
  user_id: number;
  label: string;
  active: boolean;
}

/** Where a setting came from. */
export type SettingSource =
  | { kind: "company" }
  | { kind: "department"; name: string }
  | { kind: "person"; note?: string; until?: string };

export interface EffectiveView {
  user_id: number;
  label: string;
  mode: "work" | "personal";
  department: string;
  values: {
    models: string[];
    default_model: string;
    daily_token_quota: number;
    calls_per_minute: number;
    approval_tools: string[];
    connector_access: "all" | "listed";
    connectors: string[];
  };
  sources: Record<string, SettingSource>;
}

export interface DepartmentConfig {
  managers: number[];
  monthly_token_quota: number;
  work: PolicyOverride;
  personal: PolicyOverride;
}

export interface Department {
  group_id: string;
  name: string;
  members: number;
  used_this_month: number;
  config: DepartmentConfig;
}

export interface DepartmentsView {
  departments: Department[];
  users: { id: number; label: string }[];
  available_models: { provider: string; model: string; name?: string }[];
  connector_kinds: ConnectorKind[];
  company: { monthly_token_quota: number; used_this_month: number };
}

export interface Paged<T> {
  total: number;
  rows: T[];
}

export interface KnowledgeUse {
  id: string;
  ts: number;
  user_label: string;
  via: string;
  action: "search" | "read";
  found: boolean;
  items: string[];
  docs: string[];
}

export type RobotKind = "feishu" | "wecom" | "dingtalk";

export interface AlertSettings {
  send_personal: boolean;
  /** Alert when this share of the last hour's model calls failed; 0 = off (batch 17). */
  failure_percent?: number;
  failure_min_calls?: number;
  robots: { id: string; kind: RobotKind; name: string; url_hint: string; has_secret: boolean }[];
}

export interface QuotaAlert {
  id: string;
  ts: number;
  scope: "user" | "department" | "company" | "system" | "catalog";
  label: string;
  period: string;
  threshold: number;
  used: number;
  quota: number;
  delivery: string;
}

export interface Team {
  departments: {
    group_id: string;
    name: string;
    monthly_token_quota: number;
    used_this_month: number;
    members: { id: number; label: string }[];
  }[];
}

export interface PrivacyView {
  users: { id: number; label: string; username: string; active: boolean }[];
  erasures: {
    id: string;
    ts: number;
    user_label: string;
    done_by_label: string;
    counts: Record<string, number>;
  }[];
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
  connector_kinds: ConnectorKind[];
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
  /** User groups that may find it; empty: everyone. */
  group_ids: string[];
}

export type TwinKind = "habit" | "practice" | "prompt" | "template";

export interface TwinItem {
  id: string;
  kind: TwinKind;
  title: string;
  content: string;
  enabled: boolean;
}

export interface MyTwin {
  enabled: boolean;
  running: boolean;
  /** Work records not read into the twin yet. */
  unread: number;
  twin: {
    name: string;
    status: "active" | "frozen";
    on_my_computer: boolean;
    share: "private" | "requested" | "shared" | "declined";
    shared_count: number;
    refreshed_at: number;
    error: string;
  } | null;
  items: TwinItem[];
}

export interface TwinRow {
  user_id: number;
  user_label: string;
  user_active: boolean;
  name: string;
  status: "active" | "frozen";
  share: string;
  requested: boolean;
  shared_groups: string[];
  items: number;
  successor_id: number;
  successor_label: string;
  tokens: number;
  refreshed_at: number;
}

/** Turns the next twin refresh would read (batch 17). */
export interface TwinCandidates {
  min_score: number;
  limit: number;
  candidates: {
    record_id: string;
    ts: number;
    project: string;
    question: string;
    score: number;
    task_type: string;
    skipped: boolean;
    eligible: boolean;
  }[];
}

export interface TwinsView {
  settings: { enabled: boolean; min_score?: number };
  model_ready: boolean;
  groups: { id: string; name: string }[];
  users: { id: number; label: string }[];
  twins: TwinRow[];
}

/** Where employees can search company knowledge from. */
export interface KnowledgeAccess {
  settings: { work_tools: boolean; mcp: boolean; semantic?: boolean; semantic_min?: number };
  /** Matching adopted knowledge by meaning (batch 18). */
  semantic?: { ready: boolean; items: number; indexed: number };
  mcp_url: string;
  groups: { id: string; name: string }[];
}

/** An AI app's request on the /mindpool/authorize page, as in its address. */
export interface AuthorizeRequest {
  client_id: string;
  redirect_uri: string;
  response_type: string;
  code_challenge: string;
  code_challenge_method: string;
  state: string;
  resource: string;
}

export interface ConnectedApps {
  apps: { id: string; name: string; created_at: number; last_used_at: number }[];
  /** Address to give an AI app; empty: the company has not opened this. */
  mcp_url: string;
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
  /** Batch 17: answers that drew on company knowledge, and how colleagues used theirs. */
  cited_turns?: number;
  cited_titles?: { title: string; count: number }[];
  reused?: number;
  reused_by?: number;
  reused_items?: { title: string; count: number }[];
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
  /** User groups it is for; empty: everyone. */
  group_ids: string[];
  name: string;
  description: string;
  files: number;
  size: number;
  updated_at: number;
  stage?: "pilot" | "official";
  pilot_group_ids?: string[];
  last_eval?: { status: string; passed: number; total: number; started_at: number } | null;
}

export interface CatalogView {
  items: CatalogItem[];
  groups: { id: string; name: string }[];
  available: Record<CatalogKind, { ref_id: string; name: string; description: string }[]>;
}

const put = (body: unknown): RequestInit => ({ ...json(body), method: "PUT" });

export const serverApi = {
  departments: () => request<DepartmentsView>("/mindpool/admin/departments"),
  saveDepartment: (id: string, config: DepartmentConfig) =>
    request<DepartmentsView>(`/mindpool/admin/departments/${enc(id)}`, put(config)),
  orderDepartments: (group_ids: string[]) =>
    request<DepartmentsView>("/mindpool/admin/departments/order", put({ group_ids })),
  exceptions: () => request<{ exceptions: PersonExceptionRow[] }>("/mindpool/admin/exceptions"),
  saveException: (userId: number, body: PersonException) =>
    request<{ exceptions: PersonExceptionRow[] }>(`/mindpool/admin/exceptions/${userId}`, put(body)),
  dropException: (userId: number) =>
    request<{ exceptions: PersonExceptionRow[] }>(`/mindpool/admin/exceptions/${userId}`, { method: "DELETE" }),
  effective: (userId: number, mode: "work" | "personal") =>
    request<EffectiveView>(`/mindpool/admin/people/${userId}/effective?mode=${mode}`),
  saveCompanyQuota: (monthly_token_quota: number) =>
    request<DepartmentsView>("/mindpool/admin/company-quota", put({ monthly_token_quota })),
  knowledgeLog: (scope: "admin" | "me", limit: number, offset: number) =>
    request<Paged<KnowledgeUse>>(
      `/mindpool/${scope === "admin" ? "admin/knowledge-access/log" : "me/knowledge-access"}?limit=${limit}&offset=${offset}`,
    ),
  alerts: () => request<{ settings: AlertSettings; alerts: QuotaAlert[] }>("/mindpool/admin/alerts"),
  saveAlerts: (body: {
    send_personal: boolean;
    failure_percent?: number;
    failure_min_calls?: number;
    robots: { id?: string; kind: RobotKind; name: string; url?: string; secret?: string }[];
  }) => request<AlertSettings>("/mindpool/admin/alerts", put(body)),
  testRobot: (id: string) =>
    request<{ ok: boolean; error: string }>(`/mindpool/admin/alerts/robots/${enc(id)}/test`, { method: "POST" }),
  privacy: () => request<PrivacyView>("/mindpool/admin/privacy"),
  privacyCounts: (userId: number) => request<Record<string, number>>(`/mindpool/admin/privacy/${userId}`),
  erase: (userId: number, confirm: string, drop_adopted: boolean) =>
    request<{ counts: Record<string, number> }>(
      `/mindpool/admin/privacy/${userId}/erase`,
      json({ confirm, drop_adopted }),
    ),
  myTwin: () => request<MyTwin>("/mindpool/me/twin"),
  refreshTwin: () => request<MyTwin>("/mindpool/me/twin/refresh", { method: "POST" }),
  patchTwin: (body: { name?: string; on_my_computer?: boolean }) =>
    request<MyTwin>("/mindpool/me/twin", { ...json(body), method: "PATCH" }),
  deleteTwin: () => request<MyTwin>("/mindpool/me/twin", { method: "DELETE" }),
  addTwinItem: (body: Pick<TwinItem, "kind" | "title" | "content">) =>
    request<MyTwin>("/mindpool/me/twin/items", json(body)),
  patchTwinItem: (id: string, body: Partial<TwinItem>) =>
    request<MyTwin>(`/mindpool/me/twin/items/${enc(id)}`, { ...json(body), method: "PATCH" }),
  deleteTwinItem: (id: string) =>
    request<MyTwin>(`/mindpool/me/twin/items/${enc(id)}`, { method: "DELETE" }),
  shareTwin: (on: boolean) =>
    request<MyTwin>("/mindpool/me/twin/share", { method: on ? "POST" : "DELETE" }),
  twins: () => request<TwinsView>("/mindpool/admin/twins"),
  saveTwinSettings: (settings: { enabled: boolean; min_score: number }) =>
    request<TwinsView>("/mindpool/admin/twins/settings", put(settings)),
  twinCandidates: () => request<TwinCandidates>("/mindpool/me/twin/candidates"),
  chooseTwinCandidate: (recordId: string, use: boolean) =>
    request<{ use: boolean }>(`/mindpool/me/twin/candidates/${recordId.split("/").map(enc).join("/")}`, put({ use })),
  twinContent: (userId: number) =>
    request<{ name: string; items: Omit<TwinItem, "id" | "enabled">[] }>(`/mindpool/admin/twins/${userId}`),
  decideTwinShare: (userId: number, approve: boolean, group_ids: string[]) =>
    request<TwinsView>(`/mindpool/admin/twins/${userId}/share`, json({ approve, group_ids })),
  handOverTwin: (userId: number, frozen: boolean, successor_id: number) =>
    request<TwinsView>(`/mindpool/admin/twins/${userId}/handover`, json({ frozen, successor_id })),
  knowledgeAccess: () => request<KnowledgeAccess>("/mindpool/admin/knowledge-access"),
  saveKnowledgeAccess: (body: KnowledgeAccess["settings"]) =>
    request<KnowledgeAccess>("/mindpool/admin/knowledge-access", put(body)),
  authorizeRequest: (body: AuthorizeRequest) =>
    request<{ app: string; goes_to: string; user: string }>("/mindpool/oauth/request", json(body)),
  authorizeDecide: (body: AuthorizeRequest, approve: boolean) =>
    request<{ redirect: string }>("/mindpool/oauth/decide", json({ ...body, approve })),
  myApps: () => request<ConnectedApps>("/mindpool/me/apps"),
  revokeApp: (id: string) =>
    request<{ revoked: boolean }>(`/mindpool/me/apps/${enc(id)}/revoke`, { method: "POST" }),
  team: () => request<Team>("/mindpool/team"),
  teamRecords: (q: RecordQuery = {}) => request<WorkRecordRow[]>(`/mindpool/team/records${query(q)}`),
  teamRecord: (id: string) => request<WorkRecord>(`/mindpool/team/records/${enc(id)}`),
  teamProfiles: (days: number) => request<PeopleOverview>(`/mindpool/team/profiles?days=${days}`),
  teamProfile: (userId: number, days: number) =>
    request<WorkProfile>(`/mindpool/team/profiles/${userId}?days=${days}`),
  catalog: () => request<CatalogView>("/mindpool/admin/catalog"),
  putCatalog: (kind: CatalogKind, refId: string, required: boolean, note: string, group_ids: string[]) =>
    request<{ items: CatalogItem[] }>(`/mindpool/admin/catalog/${kind}/${enc(refId)}`, {
      ...json({ required, note, group_ids }),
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
