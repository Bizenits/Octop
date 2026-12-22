import { describe, expect, it } from "vitest";
import { linkUrl, scheduleText } from "./api";

const t = (k: string, o?: Record<string, unknown>) => (o ? `${k}:${JSON.stringify(o)}` : k);

describe("scheduleText", () => {
  it("names each kind of schedule", () => {
    expect(scheduleText({ kind: "weekdays", time: "09:00", weekday: 0, every_hours: 24 }, t)).toBe(
      "mindpool.collab.kind.weekdays 09:00",
    );
    expect(scheduleText({ kind: "weekly", time: "08:30", weekday: 4, every_hours: 24 }, t)).toBe(
      "mindpool.collab.weekday.4 08:30",
    );
    expect(scheduleText({ kind: "hours", time: "00:00", weekday: 0, every_hours: 6 }, t)).toBe(
      'mindpool.collab.every:{"n":6}',
    );
  });
});

describe("linkUrl", () => {
  it("puts the server's own origin in front of the path", () => {
    expect(linkUrl("/mindpool/shared/mpa_x", "https://ai.corp")).toBe("https://ai.corp/mindpool/shared/mpa_x");
  });
});
