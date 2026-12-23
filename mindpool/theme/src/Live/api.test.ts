import { describe, expect, it } from "vitest";
import { lastStep, staleness, type LiveSession } from "./api";

const session = (steps: LiveSession["turns"][number]["steps"]): LiveSession => ({
  thread_id: "t",
  title: "",
  project: "",
  running: true,
  stopping: false,
  device_id: "d",
  device_name: "pc",
  updated_at: 0,
  turns: [{ question: "q", answer: "", steps, started_at: 1, ended_at: 2 }],
});

describe("live view helpers", () => {
  it("picks the newest step of the last turn", () => {
    expect(lastStep(session([]))).toBeNull();
    const s = session([
      { tool: "read", args: "a", status: "done", at: 1 },
      { tool: "write", args: "b", status: "running", at: 2 },
    ]);
    expect(lastStep(s)?.tool).toBe("write");
  });

  it("tells how long ago a computer pushed", () => {
    expect(staleness({ device_id: "d", name: "", sharing: false, last_push_at: 0 }, 100)).toBeNull();
    expect(staleness({ device_id: "d", name: "", sharing: true, last_push_at: 90 }, 100)).toBe(10);
  });
});
