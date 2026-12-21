import { describe, expect, it } from "vitest";
import i18n from "i18next";
import { installMindpoolStrings } from "./i18n";

describe("mindpool strings", () => {
  it("merge into the upstream bundle only after upstream adds it", async () => {
    await i18n.init({ lng: "zh", resources: {} });
    installMindpoolStrings();
    expect(i18n.exists("mindpool.nav.home")).toBe(false);
    // Upstream lazily adds its own bundle; ours follows without replacing it.
    i18n.addResourceBundle(
      "zh",
      "translation",
      { nav: { chat: "对话" } },
      true,
      true,
    );
    expect(i18n.t("mindpool.nav.home")).toBe("任务工作台");
    expect(i18n.t("nav.chat")).toBe("对话");
  });
});
