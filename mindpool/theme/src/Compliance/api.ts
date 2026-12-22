/** Content check, audit search, spot checks, duties and two-step verification. */
import { request, requestBlob } from "@/api/request";

const ADMIN = "/mindpool/admin";
const send = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});
const query = (q: object) => {
  const entries = Object.entries(q).filter(([, v]) => v !== undefined && v !== "" && v !== 0);
  return entries.length ? `?${new URLSearchParams(entries.map(([k, v]) => [k, String(v)]))}` : "";
};

export type Duty = "system" | "audit" | "business";
export const DUTIES: Duty[] = ["system", "audit", "business"];

export interface MyAccess {
  duties: Duty[];
  separated: boolean;
  needs_mfa: boolean;
}

export interface DutySettings {
  enabled: boolean;
  system: number[];
  audit: number[];
  business: number[];
}

export interface AccessView {
  mine: Duty[];
  duties: DutySettings;
  proposal: { duties: DutySettings; by: number; by_label: string; ts: number } | null;
  mfa: { require: boolean };
  people: { id: number; label: string; admin: boolean; mfa: boolean | null; local: boolean }[];
}

export type DlpLevel = "block" | "mask" | "remind";
export const LEVELS: DlpLevel[] = ["block", "mask", "remind"];
export const BUILTINS = ["private_key", "secret", "password", "cn_id", "card", "mobile"] as const;

export interface DlpRule {
  id?: string;
  name: string;
  level: DlpLevel;
  kind: "words" | "regex" | "builtin";
  words: string[];
  pattern: string;
  builtin: (typeof BUILTINS)[number] | null;
  enabled: boolean;
}

export interface DlpSettings {
  enabled: boolean;
  rules: DlpRule[];
}

export interface DlpView {
  ready: boolean;
  error: string;
  example: boolean;
  settings: DlpSettings | null;
  example_rules: DlpRule[];
}

export interface DlpHit {
  rule: string;
  level: DlpLevel;
  hits: number;
}

export type DlpStatus = "open" | "appealed" | "allowed" | "upheld";

export interface DlpEvent {
  id: string;
  ts: number;
  last_ts: number;
  user_id: number;
  user_label: string;
  mode: string;
  rule_name: string;
  level: DlpLevel;
  source: string;
  hits: number;
  context: string;
  /** A title or memory note made from a conversation; it cannot be appealed. */
  background: boolean;
  status: DlpStatus;
  appeal: string;
  note: string;
  decided_by_label?: string;
}

export interface AuditRow {
  id: string;
  kind: string;
  ts: number;
  actor: string;
  subject: string;
  action: string;
  target: string;
  detail: string;
  changes: { field: string; before: unknown; after: unknown }[];
}

export interface AuditQuery {
  kind?: string;
  actor?: number;
  subject?: number;
  action?: string;
  since?: number;
  until?: number;
  limit?: number;
  offset?: number;
}

export interface SpotCheckSettings {
  enabled: boolean;
  sample: number;
  per_person: number;
}

export interface SpotCheck {
  id: string;
  month: string;
  created_at: number;
  automatic: boolean;
  totals: { records: number; people: number; partial: boolean; dlp: Record<string, number> };
  sampled: number;
  reviewed: number;
  issues: number;
}

export interface SpotCheckItem {
  id: string;
  record_id: string;
  ts: number;
  user_label: string;
  project: string;
  gone: boolean;
  result: "" | "ok" | "issue";
  note: string;
  reviewed_by: string;
}

export type SpotCheckDetail = SpotCheck & { items: SpotCheckItem[] };

export const complianceApi = {
  me: () => request<MyAccess>("/mindpool/me/access"),
  access: () => request<AccessView>(`${ADMIN}/access`),
  saveMfa: (require: boolean) => request<AccessView>(`${ADMIN}/access/mfa`, send("PUT", { require })),
  saveDuties: (body: DutySettings) =>
    request<AccessView & { applied: boolean }>(`${ADMIN}/access/duties`, send("PUT", body)),
  confirmDuties: (ts: number) => request<AccessView>(`${ADMIN}/access/duties/confirm`, send("POST", { ts })),
  dropProposal: () => request<AccessView>(`${ADMIN}/access/duties/proposal`, { method: "DELETE" }),

  dlp: () => request<DlpView>(`${ADMIN}/dlp`),
  saveDlp: (body: DlpSettings) => request<unknown>(`${ADMIN}/dlp`, send("PUT", body)),
  testDlp: (text: string, rules: DlpSettings) =>
    request<{ blocked: boolean; text: string; hits: DlpHit[] }>(`${ADMIN}/dlp/test`, send("POST", { text, rules })),
  events: (q: { user_id?: number; level?: string; status?: string; limit: number; offset: number }) =>
    request<{ total: number; waiting: number; rows: DlpEvent[] }>(`${ADMIN}/dlp/events${query(q)}`),
  decide: (id: string, allow: boolean, note: string) =>
    request<DlpEvent>(`${ADMIN}/dlp/events/${id}/decide`, send("POST", { allow, note })),
  myEvents: (limit: number, offset: number) =>
    request<{ total: number; rows: DlpEvent[] }>(`/mindpool/me/dlp${query({ limit, offset })}`),
  appeal: (id: string, reason: string) => request<unknown>(`/mindpool/me/dlp/${id}/appeal`, send("POST", { reason })),
  /** On the employee's computer: what the check did since the last look. */
  notices: (after: number) =>
    request<{ last: number; items: (DlpHit & { seq: number })[] }>(`/mindpool/client/dlp?after=${after}`),

  audit: (q: AuditQuery) =>
    request<{
      total: number;
      rows: AuditRow[];
      actions: { kind: string; action: string }[];
      people: { id: number; label: string }[];
    }>(`${ADMIN}/audit${query(q)}`),

  spotChecks: () => request<{ settings: SpotCheckSettings; checks: SpotCheck[] }>(`${ADMIN}/spot-checks`),
  saveSpotChecks: (body: SpotCheckSettings) =>
    request<SpotCheckSettings>(`${ADMIN}/spot-checks/settings`, send("PUT", body)),
  drawSpotCheck: (month: string) => request<SpotCheckDetail>(`${ADMIN}/spot-checks`, send("POST", { month })),
  spotCheck: (id: string) => request<SpotCheckDetail>(`${ADMIN}/spot-checks/${id}`),
  markSpotCheck: (id: string, item: string, result: string, note: string) =>
    request<SpotCheckDetail>(`${ADMIN}/spot-checks/${id}/items/${item}`, send("PUT", { result, note })),
  spotReport: (id: string) => requestBlob(`${ADMIN}/spot-checks/${id}/report`),
};

export const errorText = (err: unknown) => (err instanceof Error ? err.message : String(err));
