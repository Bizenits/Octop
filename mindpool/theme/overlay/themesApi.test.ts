import { describe, expect, it, vi } from "vitest";

const upload = vi.fn();
vi.mock("../../../dashboard/src/api/request.ts", async (orig) => ({
  ...(await orig<typeof import("../../../dashboard/src/api/request.ts")>()),
  requestUpload: (...args: unknown[]) => upload(...args),
}));

import { themesApi } from "../../../dashboard/src/api/modules/themes.ts";

describe("themes api overlay", () => {
  it("uploads the ZIP as multipart", async () => {
    upload.mockResolvedValue({ id: "x" });
    const file = new File(["zip"], "t.zip");
    await themesApi.upload(file);
    const [path, body] = upload.mock.calls[0];
    expect(path).toBe("/admin/themes/upload");
    expect((body as FormData).get("file")).toBeInstanceOf(File);
  });
  it("keeps the other upstream calls", () => {
    expect(typeof themesApi.list).toBe("function");
  });
});
