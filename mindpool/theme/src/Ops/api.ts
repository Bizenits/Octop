/** Operations and quality (batch 14): overview, feedback, catalog stages, evaluations, sharing. */
import { request } from "@/api/request";
import type { CatalogKind } from "../mindpool/api";

const ADMIN = "/mindpool/admin";
const enc = encodeURIComponent;
const send = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export interface OpsSettings {
  require_eval: boolean;
  pass_percent: number;
  feedback_enabled: boolean;
  submissions_enabled: boolean;
}

export interface OverviewDay {
  day: string;
  people: number;
  calls: number;
  tokens: number;
  turns: number;
  cited: number;
}

export interface OpsOverview {
  days: OverviewDay[];
  enrolled_people: number;
  active_today: number;
  active_week: number;
  turns: number;
  tokens: number;
  cited_turns: number;
  top_cited: { title: string; count: number }[];
  feedback: { up: number; down: number; open: number };
  departments: { group_id: string; name: string; people: number; calls: number; tokens: number }[];
  knowledge_adopted: number;
  catalog: { items: number; pilot: number };
  submissions_pending: number;
}

export interface Feedback {
  id: string;
  ts: number;
  user_id: number;
  user_label: string;
  project_name: string;
  thread_id: string;
  turn_at: number;
  question: string;
  answer: string;
  rating: "up" | "down";
  comment: string;
  status: "open" | "handled";
  note: string;
  handled_at: number;
}

export interface EvalCase {
  id?: string;
  question: string;
  must_include: string[];
  must_not: string[];
}

export interface EvalResult {
  case_id: string;
  question: string;
  passed: boolean;
  missing: string[];
  forbidden: string[];
  answer: string;
  error?: string;
}

export interface EvalRun {
  id: string;
  started_at: number;
  finished_at: number;
  status: "running" | "ok" | "error";
  passed: number;
  total: number;
  model: string;
  error: string;
  results: EvalResult[];
}

export interface ItemQuality {
  stage: { stage: "pilot" | "official"; pilot_group_ids: string[] };
  cases: EvalCase[];
  runs: EvalRun[];
  running: boolean;
  settings: OpsSettings;
}

export interface Submission {
  id: string;
  ts: number;
  user_id: number;
  user_label: string;
  name: string;
  description: string;
  note: string;
  size: number;
  status: "pending" | "approved" | "rejected";
  review_note: string;
  reviewed_at: number;
  package_id: string;
  files?: { path: string; size: number; text: string }[];
}

export const opsApi = {
  overview: (days: number) => request<OpsOverview>(`${ADMIN}/overview?days=${days}`),
  settings: () => request<OpsSettings>(`${ADMIN}/ops`),
  saveSettings: (s: OpsSettings) => request<OpsSettings>(`${ADMIN}/ops`, send("PUT", s)),
  feedback: (status: string, rating: string) =>
    request<{ items: Feedback[] }>(`${ADMIN}/feedback?status=${enc(status)}&rating=${enc(rating)}`),
  handle: (id: string, status: "open" | "handled", note: string) =>
    request<{ ok: boolean }>(`${ADMIN}/feedback/${enc(id)}`, send("POST", { status, note })),
  quality: (kind: CatalogKind, ref: string) => request<ItemQuality>(`${ADMIN}/catalog/${kind}/${enc(ref)}/quality`),
  setStage: (kind: CatalogKind, ref: string, stage: "pilot" | "official", pilot_group_ids: string[]) =>
    request<ItemQuality["stage"]>(`${ADMIN}/catalog/${kind}/${enc(ref)}/stage`, send("PUT", { stage, pilot_group_ids })),
  saveCases: (kind: CatalogKind, ref: string, cases: EvalCase[]) =>
    request<{ cases: EvalCase[] }>(`${ADMIN}/catalog/${kind}/${enc(ref)}/cases`, send("PUT", { cases })),
  runEval: (kind: CatalogKind, ref: string) =>
    request<{ run_id: string }>(`${ADMIN}/catalog/${kind}/${enc(ref)}/eval`, send("POST", {})),
  submissions: (status: string) => request<{ items: Submission[] }>(`${ADMIN}/skill-submissions?status=${enc(status)}`),
  submission: (id: string) => request<Submission>(`${ADMIN}/skill-submissions/${enc(id)}`),
  approve: (id: string, body: { group_ids: string[]; required: boolean; note: string; stage: "pilot" | "official" }) =>
    request<{ package_id: string }>(`${ADMIN}/skill-submissions/${enc(id)}/approve`, send("POST", body)),
  reject: (id: string, note: string) =>
    request<{ status: string }>(`${ADMIN}/skill-submissions/${enc(id)}/reject`, send("POST", { note })),
  // on a work instance
  localSkills: () =>
    request<{
      can_share: boolean;
      packages: { id: string; name: string; description: string }[];
      shared: Submission[];
    }>(`/mindpool/client/skills/local`),
  share: (packageId: string, note: string) =>
    request<{ id: string }>(`/mindpool/client/skills/${enc(packageId)}/share`, send("POST", { note })),
  rate: (projectId: string, body: { thread_id: string; turn_at: number; rating: "up" | "down" | "none"; comment: string }) =>
    request<{ id: string }>(`/mindpool/projects/${enc(projectId)}/feedback`, send("POST", body)),
};

/** "本周, 下周" or "a,b，c" → ["本周", "下周"] */
export function splitWords(text: string): string[] {
  return text
    .split(/[,，、;；\n]/)
    .map((w) => w.trim())
    .filter(Boolean)
    .slice(0, 20);
}

export function passRate(run: { passed: number; total: number }): number {
  return run.total ? Math.round((run.passed * 100) / run.total) : 0;
}
