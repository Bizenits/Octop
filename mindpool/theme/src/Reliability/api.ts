/** Record-body storage, server instances and model channels (batch 16). */
import { request } from "@/api/request";

const ADMIN = "/mindpool/admin";
const send = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export type StorageKind = "db" | "files" | "s3";
export const STORAGE_KINDS: StorageKind[] = ["db", "files", "s3"];

export interface StorageSettings {
  kind: StorageKind;
  directory: string;
  endpoint: string;
  bucket: string;
  region: string;
  access_key: string;
  /** Sent only when changed; the server never sends it back. */
  secret_key?: string;
  has_secret?: boolean;
  prefix: string;
}

export interface StorageCounts {
  records: number;
  outside: number;
  inside: number;
}

export interface Migration {
  running: boolean;
  to?: "store" | "db";
  moved?: number;
  failed?: number;
  error?: string;
}

export interface StorageView {
  settings: StorageSettings;
  counts: StorageCounts;
  migration: Migration;
}

export interface Instance {
  id: string;
  host: string;
  version: string;
  started_at: number;
  seen_at: number;
  alive: boolean;
  me: boolean;
}

export interface Lease {
  name: string;
  holder: string;
  expires_at: number;
  active: boolean;
  mine: boolean;
}

export interface Channel {
  provider: string;
  open: boolean;
  seconds_left: number;
  failures: number;
  tripped: number;
  last_error: string;
}

export interface ClusterView {
  me: string;
  instances: Instance[];
  leases: Lease[];
  channels: Channel[];
}

/** The form's values become the body: a blank secret keeps the saved one. */
export function storageBody(v: StorageSettings): StorageSettings {
  const body: StorageSettings = {
    kind: v.kind,
    directory: (v.directory ?? "").trim(),
    endpoint: (v.endpoint ?? "").trim(),
    bucket: (v.bucket ?? "").trim(),
    region: (v.region ?? "").trim(),
    access_key: (v.access_key ?? "").trim(),
    prefix: (v.prefix ?? "").trim(),
  };
  const secret = (v.secret_key ?? "").trim();
  if (secret) body.secret_key = secret;
  return body;
}

export const reliabilityApi = {
  storage: () => request<StorageView>(`${ADMIN}/storage`),
  saveStorage: (s: StorageSettings) =>
    request<{ settings: StorageSettings; counts: StorageCounts }>(`${ADMIN}/storage`, send("PUT", storageBody(s))),
  migrate: (to: "store" | "db") => request<{ migration: Migration }>(`${ADMIN}/storage/migrate`, send("POST", { to })),
  cluster: () => request<ClusterView>(`${ADMIN}/cluster`),
};
