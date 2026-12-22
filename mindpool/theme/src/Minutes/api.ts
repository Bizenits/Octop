/** Feishu Minutes (batch 17): the employee's own Feishu connection, and importing into a project. */
import { request } from "@/api/request";

const send = (method: string, body?: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: body === undefined ? undefined : JSON.stringify(body),
});

export interface FeishuStatus {
  app_ready: boolean;
  connected: boolean;
  name: string;
  connected_at: number;
  expired: boolean;
}

/** An import: the file written, or where to connect Feishu first. */
export type MinuteImport =
  | { connected: true; path: string; title: string }
  | { connected: false; message: string; connect_url: string };

export const minutesApi = {
  status: () => request<FeishuStatus>("/mindpool/me/feishu"),
  authorize: () => request<{ url: string }>("/mindpool/me/feishu/authorize", send("POST", {})),
  disconnect: () => request<{ removed: boolean }>("/mindpool/me/feishu", send("DELETE")),
  importMinute: (projectId: string, link: string) =>
    request<MinuteImport>(`/mindpool/projects/${encodeURIComponent(projectId)}/minutes`, send("POST", { link })),
};
