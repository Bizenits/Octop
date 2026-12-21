/**
 * Pure helpers for the task workbench: turn upstream threads into task
 * cards and collect their output files as deliverables.
 */
import type { OctopThread } from "@/api/modules/octopThreads";
import { normalizeThreadArtifacts } from "@/api/modules/octopThreads";

export type TaskStatus = "running" | "waiting" | "done";

export interface TaskCard {
  threadId: string;
  agentId: string;
  title: string | null;
  status: TaskStatus;
  lastActive: number;
  createdAt: number;
  unread: number;
  files: string[];
}

export interface Deliverable {
  path: string;
  name: string;
  agentId: string;
  threadId: string;
  taskTitle: string | null;
  lastActive: number;
}

/** Threads with nothing sent yet are not tasks. */
export function isTask(thread: OctopThread): boolean {
  if (thread.turn_active || thread.awaiting_user) return true;
  return thread.has_messages !== false;
}

export function taskStatus(thread: OctopThread): TaskStatus {
  if (thread.awaiting_user) return "waiting";
  if (thread.turn_active) return "running";
  return "done";
}

export function toTaskCards(
  agentId: string,
  threads: OctopThread[],
): TaskCard[] {
  return threads
    .filter(isTask)
    .map((thread) => ({
      threadId: thread.thread_id,
      agentId,
      title: thread.title?.trim() || null,
      status: taskStatus(thread),
      lastActive: thread.last_active,
      createdAt: thread.created_at,
      unread: thread.unread_count ?? 0,
      files: normalizeThreadArtifacts(
        thread.artifacts,
        agentId,
        thread.artifact_refs,
      ).map((a) => a.path),
    }))
    .sort((a, b) => b.lastActive - a.lastActive);
}

export function groupByStatus(
  cards: TaskCard[],
): Record<TaskStatus, TaskCard[]> {
  const groups: Record<TaskStatus, TaskCard[]> = {
    running: [],
    waiting: [],
    done: [],
  };
  for (const card of cards) groups[card.status].push(card);
  return groups;
}

export function fileName(path: string): string {
  const clean = path.replace(/[\\/]+$/, "");
  const idx = Math.max(clean.lastIndexOf("/"), clean.lastIndexOf("\\"));
  return idx >= 0 ? clean.slice(idx + 1) : clean;
}

/**
 * Newest first, one entry per (agent, path). Artifacts produced by another
 * expert in a team thread keep that expert's id so the download goes to the
 * right workspace.
 */
export function collectDeliverables(
  agentId: string,
  threads: OctopThread[],
): Deliverable[] {
  const seen = new Set<string>();
  const out: Deliverable[] = [];
  const ordered = [...threads].sort((a, b) => b.last_active - a.last_active);
  for (const thread of ordered) {
    const refs = normalizeThreadArtifacts(
      thread.artifacts,
      agentId,
      thread.artifact_refs,
    );
    for (const ref of refs) {
      const owner = ref.agent_id || agentId;
      const key = `${owner}\0${ref.path}`;
      if (seen.has(key)) continue;
      seen.add(key);
      out.push({
        path: ref.path,
        name: fileName(ref.path),
        agentId: owner,
        threadId: thread.thread_id,
        taskTitle: thread.title?.trim() || null,
        lastActive: thread.last_active,
      });
    }
  }
  return out;
}

/** `last_active` / `created_at` are epoch seconds or milliseconds. */
export function toMillis(ts: number): number {
  return ts < 1e12 ? ts * 1000 : ts;
}
