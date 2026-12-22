/** Organization sync, leavers, system health and client versions (batch 12). */
import { request } from "@/api/request";

const ADMIN = "/mindpool/admin";
const send = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export type OrgSource = "file" | "ldap" | "dingtalk" | "feishu" | "wecom";
export const SOURCES: OrgSource[] = ["file", "ldap", "dingtalk", "feishu", "wecom"];

export interface OrgSettings {
  enabled: boolean;
  source: OrgSource;
  interval_hours: number;
  group_prefix: string;
  leavers: "list" | "handle";
  max_leaver_percent: number;
  ldap: { user_base_dn: string; user_filter: string; department_attribute: string };
  app: { app_id: string; app_secret?: string; has_secret?: boolean };
}

export interface OrgSummary {
  departments?: number;
  people?: number;
  matched?: number;
  unmatched?: number;
  unmatched_sample?: string[];
  create_groups?: string[];
  create_count?: number;
  rename_groups?: string[];
  leavers?: number;
  leaver_names?: string[];
  held?: string;
  membership_changes?: number;
  new_leavers?: number;
  handled?: number;
}

export interface OrgRun {
  id: string;
  started_at: number;
  finished_at: number;
  source: OrgSource;
  dry_run: number;
  status: "running" | "ok" | "held" | "failed";
  summary: OrgSummary;
  error: string;
}

export interface OrgView {
  settings: OrgSettings;
  runs: OrgRun[];
  uploaded: { departments: number; people: number } | null;
  synced_groups: number;
}

export interface Leaver {
  user_id: number;
  user_label: string;
  reason: string;
  found_at: number;
  status: "pending" | "done" | "kept";
  handled_at: number;
  successor_id: number;
  successor_label: string;
  summary: { account?: string; devices?: number; twin?: string };
}

export interface OrgFile {
  departments: { id: string; name: string; parent?: string }[];
  people: {
    id: string;
    name?: string;
    email?: string;
    username?: string;
    departments?: string[];
    active?: boolean;
    manager?: string;
  }[];
}

export interface HealthCheck {
  key: string;
  level: "ok" | "warn" | "error";
  text: string;
}

export interface Versions {
  latest: string;
  server_version: string;
  active: number;
  seen: number;
  not_seen: number;
  older_than_latest: number;
  rows: { version: string; mode: "work" | "personal"; count: number; latest: boolean; below_min: boolean }[];
}

export interface Health {
  level: "ok" | "warn" | "error";
  checks: HealthCheck[];
  database: { dialect: string; ok: boolean; size_mb?: number; disk_free_gb?: number; disk_free_percent?: number };
  gateway: {
    calls: number;
    failed: number;
    failure_rate: number;
    p50_ms: number;
    p95_ms: number;
    failovers?: number;
    channels_open?: string[];
  };
  instances?: number;
  storage?: string;
  versions: Versions;
  checked_at: number;
}

export const orgApi = {
  view: () => request<OrgView>(`${ADMIN}/org`),
  save: (s: OrgSettings) => request<OrgSettings>(`${ADMIN}/org`, send("PUT", s)),
  upload: (f: OrgFile) => request<{ departments: number; people: number }>(`${ADMIN}/org/file`, send("POST", f)),
  run: (dry_run: boolean) => request<OrgRun>(`${ADMIN}/org/run`, send("POST", { dry_run })),
  leavers: () => request<{ leavers: Leaver[]; people: { id: number; label: string }[] }>(`${ADMIN}/leavers`),
  offboard: (userId: number, successor_id: number) =>
    request<Leaver["summary"]>(`${ADMIN}/leavers/${userId}/offboard`, send("POST", { successor_id })),
  keep: (userId: number) => request<{ ok: boolean }>(`${ADMIN}/leavers/${userId}/keep`, send("POST", {})),
  health: () => request<Health>(`${ADMIN}/health`),
};

/** A CSV with columns id,name,email,username,departments,active,manager — departments
 * separated by "|" — plus department rows starting with "#dept,id,name,parent". */
export function parseOrgCsv(text: string): OrgFile {
  const out: OrgFile = { departments: [], people: [] };
  const lines = text.replace(/^\uFEFF/, "").split(/\r?\n/).filter((l) => l.trim());
  let header: string[] | null = null;
  for (const line of lines) {
    const cells = line.split(",").map((c) => c.trim());
    if (cells[0] === "#dept") {
      if (cells[1] && cells[2]) out.departments.push({ id: cells[1], name: cells[2], parent: cells[3] || "" });
      continue;
    }
    if (!header) {
      header = cells.map((c) => c.toLowerCase());
      continue;
    }
    const row = Object.fromEntries(header.map((h, i) => [h, cells[i] ?? ""]));
    if (!row.id) continue;
    out.people.push({
      id: row.id,
      name: row.name || "",
      email: row.email || "",
      username: row.username || "",
      departments: (row.departments || "").split("|").filter(Boolean),
      active: !["0", "false", "no", "离职", "停用"].includes((row.active || "").toLowerCase()),
      manager: row.manager || "",
    });
  }
  return out;
}

export function parseOrgFile(name: string, text: string): OrgFile {
  if (name.toLowerCase().endsWith(".json")) {
    const data = JSON.parse(text) as OrgFile;
    if (!Array.isArray(data.departments) || !Array.isArray(data.people)) {
      throw new Error("JSON 里要有 departments 和 people 两个列表");
    }
    return data;
  }
  return parseOrgCsv(text);
}
