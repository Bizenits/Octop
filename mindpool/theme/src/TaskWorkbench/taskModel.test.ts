import { describe, expect, it } from "vitest";
import type { OctopThread } from "@/api/modules/octopThreads";
import {
  collectDeliverables,
  fileName,
  groupByStatus,
  taskStatus,
  toMillis,
  toTaskCards,
} from "./taskModel";

function thread(partial: Partial<OctopThread>): OctopThread {
  return {
    thread_id: "t",
    title: null,
    channel_type: "dashboard",
    session_key: "sk",
    last_active: 100,
    created_at: 50,
    has_messages: true,
    ...partial,
  };
}

describe("taskStatus", () => {
  it("prefers waiting over running", () => {
    expect(taskStatus(thread({ turn_active: true, awaiting_user: true }))).toBe(
      "waiting",
    );
  });
  it("maps active turns to running and the rest to done", () => {
    expect(taskStatus(thread({ turn_active: true }))).toBe("running");
    expect(taskStatus(thread({}))).toBe("done");
  });
});

describe("toTaskCards", () => {
  it("skips empty threads, keeps running ones, newest first", () => {
    const cards = toTaskCards("a1", [
      thread({ thread_id: "empty", has_messages: false, last_active: 300 }),
      thread({
        thread_id: "starting",
        has_messages: false,
        turn_active: true,
        last_active: 200,
      }),
      thread({ thread_id: "old", last_active: 10, title: "  Report  " }),
    ]);
    expect(cards.map((c) => c.threadId)).toEqual(["starting", "old"]);
    expect(cards[1].title).toBe("Report");
    expect(cards[0].status).toBe("running");
  });

  it("lists artifact paths", () => {
    const [card] = toTaskCards("a1", [
      thread({ artifact_refs: [{ path: "out/r.docx" }], artifacts: ["x"] }),
    ]);
    expect(card.files).toEqual(["out/r.docx"]);
  });
});

describe("groupByStatus", () => {
  it("buckets cards", () => {
    const cards = toTaskCards("a", [
      thread({ thread_id: "1", turn_active: true }),
      thread({ thread_id: "2", awaiting_user: true }),
      thread({ thread_id: "3" }),
    ]);
    const g = groupByStatus(cards);
    expect(g.running.map((c) => c.threadId)).toEqual(["1"]);
    expect(g.waiting.map((c) => c.threadId)).toEqual(["2"]);
    expect(g.done.map((c) => c.threadId)).toEqual(["3"]);
  });
});

describe("collectDeliverables", () => {
  it("dedupes per producer and keeps the newest task", () => {
    const items = collectDeliverables("host", [
      thread({
        thread_id: "old",
        last_active: 1,
        title: "Old",
        artifacts: ["a.md"],
      }),
      thread({
        thread_id: "new",
        last_active: 9,
        title: "New",
        artifact_refs: [
          { path: "a.md" },
          { path: "b.xlsx", agent_id: "member" },
        ],
      }),
    ]);
    expect(items.map((d) => [d.agentId, d.path, d.threadId])).toEqual([
      ["host", "a.md", "new"],
      ["member", "b.xlsx", "new"],
    ]);
  });
});

describe("helpers", () => {
  it("fileName handles both separators", () => {
    expect(fileName("out/sub/r.docx")).toBe("r.docx");
    expect(fileName("C:\\x\\y.pdf")).toBe("y.pdf");
    expect(fileName("plain.txt")).toBe("plain.txt");
  });
  it("toMillis accepts seconds or ms", () => {
    expect(toMillis(1_700_000_000)).toBe(1_700_000_000_000);
    expect(toMillis(1_700_000_000_000)).toBe(1_700_000_000_000);
  });
});
