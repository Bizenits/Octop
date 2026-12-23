/** Live view (batch 19): follow my work computer's running conversations on the company web page. */
import { request } from "@/api/request";

const send = (method: string, body?: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: body === undefined ? undefined : JSON.stringify(body),
});

export interface LiveStep {
  tool: string;
  args: string;
  status: string;
  at: number;
}

export interface LiveTurn {
  question: string;
  answer: string;
  steps: LiveStep[];
  started_at: number;
  ended_at: number;
}

export interface LiveSession {
  thread_id: string;
  title: string;
  project: string;
  running: boolean;
  stopping: boolean;
  device_id: string;
  device_name: string;
  updated_at: number;
  turns: LiveTurn[];
}

export interface LiveComputer {
  device_id: string;
  name: string;
  sharing: boolean;
  last_push_at: number;
}

export interface LiveView {
  enabled: boolean;
  computers: LiveComputer[];
  sessions: LiveSession[];
  now: number;
}

export interface ClientLive {
  allowed: boolean;
  enabled: boolean;
  last_push_at: number;
  last_error: string;
}

export const liveApi = {
  mine: () => request<LiveView>("/mindpool/me/live"),
  stop: (device_id: string, thread_id: string) =>
    request<{ requested: boolean }>("/mindpool/me/live/stop", send("POST", { device_id, thread_id })),
  /** On the work computer: share or stop sharing. */
  setSharing: (enabled: boolean) => request<unknown>("/mindpool/client/live", send("PUT", { enabled })),
};

/** The newest step of a session, for the one-line summary. */
export function lastStep(s: LiveSession): LiveStep | null {
  const turn = s.turns[s.turns.length - 1];
  if (!turn || !turn.steps.length) return null;
  return turn.steps[turn.steps.length - 1];
}

/** Seconds since the computer last pushed, or null when it never did. */
export function staleness(c: LiveComputer, now: number): number | null {
  return c.last_push_at ? Math.max(0, now - c.last_push_at) : null;
}
