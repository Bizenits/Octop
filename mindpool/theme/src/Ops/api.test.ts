import { describe, expect, it } from "vitest";
import { passRate, splitWords } from "./api";

describe("splitWords", () => {
  it("splits on Chinese and English separators and drops blanks", () => {
    expect(splitWords("本周，下周, 计划；总结\n 风险 ,,")).toEqual(["本周", "下周", "计划", "总结", "风险"]);
    expect(splitWords("")).toEqual([]);
  });
  it("keeps at most 20 words", () => {
    expect(splitWords(Array.from({ length: 30 }, (_, i) => `w${i}`).join(","))).toHaveLength(20);
  });
});

describe("passRate", () => {
  it("is a whole percent, 0 with no cases", () => {
    expect(passRate({ passed: 4, total: 5 })).toBe(80);
    expect(passRate({ passed: 2, total: 3 })).toBe(67);
    expect(passRate({ passed: 0, total: 0 })).toBe(0);
  });
});
