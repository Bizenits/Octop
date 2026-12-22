import { describe, expect, it } from "vitest";
import { fallbackKey, fallbacksFromForm, fallbacksToForm } from "./FallbackFields";

const a = { provider: "openai", model: "gpt" };
const b = { provider: "azure", model: "gpt" };
const c = { provider: "deepseek", model: "chat" };
const d = { provider: "qwen", model: "max" };
const e = { provider: "glm", model: "4" };

describe("fallbacks", () => {
  it("round-trips through the form", () => {
    const form = fallbacksToForm([{ ...a, fallbacks: [b, c] }]);
    expect(fallbacksFromForm(fallbackKey(a), form, [a, b, c])).toEqual([b, c]);
  });
  it("drops itself, unknown models and repeats, and keeps 3", () => {
    const k = fallbackKey(a);
    const form = { [k]: [k, fallbackKey(b), fallbackKey(b), "x\u0000y", fallbackKey(c), fallbackKey(d), fallbackKey(e)] };
    expect(fallbacksFromForm(k, form, [a, b, c, d, e])).toEqual([b, c, d]);
  });
  it("is empty when nothing is set", () => {
    expect(fallbacksFromForm(fallbackKey(a), undefined, [a])).toEqual([]);
  });
});
