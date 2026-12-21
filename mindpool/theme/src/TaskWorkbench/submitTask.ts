/**
 * Hand a task to an expert without opening the chat page.
 *
 * Uses only upstream APIs: create a thread, send one `user_turn` over the
 * dashboard chat WebSocket, then disconnect. The server keeps running the
 * turn after the socket closes (see `chat/ws.py`), and the task board picks
 * up its progress from `GET /agents/{id}/threads`.
 */
import { octopThreadsApi } from "@/api/modules/octopThreads";
import { buildDashboardChatWsUrl } from "@/api/modules/wsChat";

export interface SubmittedTask {
  threadId: string;
}

const ACK_TIMEOUT_MS = 10_000;

/** First frame from the server for this turn: ack on anything but an error. */
export function frameOutcome(
  raw: string,
): { kind: "ack" } | { kind: "error"; message: string } | { kind: "ignore" } {
  let frame: unknown;
  try {
    frame = JSON.parse(raw);
  } catch {
    return { kind: "ignore" };
  }
  if (!frame || typeof frame !== "object") return { kind: "ignore" };
  const type = String((frame as { type?: unknown }).type ?? "");
  if (type === "pong") return { kind: "ignore" };
  if (type === "error") {
    const message = String(
      (frame as { message?: unknown }).message ?? "unknown error",
    );
    return { kind: "error", message };
  }
  return { kind: "ack" };
}

export async function submitTask(
  agentId: string,
  text: string,
): Promise<SubmittedTask> {
  const body = text.trim();
  if (!body) throw new Error("empty task");
  const { thread_id: threadId, session_key: sessionKey } =
    await octopThreadsApi.create(agentId);

  await new Promise<void>((resolve, reject) => {
    const ws = new WebSocket(buildDashboardChatWsUrl(agentId));
    let settled = false;
    const finish = (err?: Error) => {
      if (settled) return;
      settled = true;
      window.clearTimeout(timer);
      try {
        ws.close();
      } catch {
        // already closed
      }
      if (err) reject(err);
      else resolve();
    };
    // The turn is queued server-side once sent; a slow first frame is not
    // a failure, the board will show it.
    const timer = window.setTimeout(() => finish(), ACK_TIMEOUT_MS);
    let sent = false;

    ws.onopen = () => {
      ws.send(
        JSON.stringify({
          type: "user_turn",
          text: body,
          thread_id: threadId,
          session_key: sessionKey,
          messages: [{ role: "user", content: body }],
        }),
      );
      sent = true;
    };
    ws.onmessage = (event) => {
      const outcome = frameOutcome(String(event.data));
      if (outcome.kind === "ignore") return;
      if (outcome.kind === "error") finish(new Error(outcome.message));
      else finish();
    };
    ws.onerror = () => {
      if (!sent) finish(new Error("WebSocket connection failed"));
    };
    ws.onclose = (event) => {
      if (!sent) {
        finish(new Error(event.reason || `WebSocket closed (${event.code})`));
      } else {
        finish();
      }
    };
  });

  return { threadId };
}
