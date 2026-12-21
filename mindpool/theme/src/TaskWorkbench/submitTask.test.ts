import { describe, expect, it } from "vitest";
import { frameOutcome } from "./submitTask";

describe("frameOutcome", () => {
  it("ignores pongs and junk", () => {
    expect(frameOutcome('{"type":"pong"}').kind).toBe("ignore");
    expect(frameOutcome("not json").kind).toBe("ignore");
    expect(frameOutcome("42").kind).toBe("ignore");
  });
  it("reports server errors", () => {
    expect(frameOutcome('{"type":"error","message":"no model"}')).toEqual({
      kind: "error",
      message: "no model",
    });
  });
  it("treats any other frame as an ack", () => {
    expect(frameOutcome('{"type":"thread","thread_id":"x"}').kind).toBe("ack");
  });
});
