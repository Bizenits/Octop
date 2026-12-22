import { describe, expect, it } from "vitest";
import { parseRules, workRulesFromForm, workRulesToForm } from "./WorkRules";
import type { WorkPolicy } from "../mindpool/api";

describe("work rules form", () => {
  it("reads one command rule per line with an optional note", () => {
    expect(parseRules("\\bnpm publish\\b # no publishing\n\n^#x\n")).toEqual([
      { pattern: "\\bnpm publish\\b", description: "no publishing" },
      { pattern: "^#x", description: "" },
    ]);
  });
  it("keeps every setting through the form", () => {
    const rules = {
      auto_model: { enabled: true, text_model: "a", vision_model: "", long_model: "b", long_chars: 5000 },
      connector_access: "listed" as const,
      connectors: ["github"],
      command_guard: "block" as const,
      command_rules: [{ pattern: "x", description: "y" }],
    };
    expect(workRulesFromForm(workRulesToForm(rules as unknown as WorkPolicy))).toEqual(rules);
  });
});
