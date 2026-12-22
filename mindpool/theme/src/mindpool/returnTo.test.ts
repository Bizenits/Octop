import { beforeEach, describe, expect, it } from "vitest";
import { clearReturnTo, consumeReturnTo, isReturnPath, rememberReturnTo } from "./returnTo";

describe("return after login", () => {
  beforeEach(() => window.sessionStorage.clear());

  it("only remembers the enrollment page", () => {
    expect(isReturnPath("/mindpool/enroll?code=AB12-CD34&sso=1")).toBe(true);
    expect(isReturnPath("/mindpool/authorize?redirect_uri=http://127.0.0.1:5000/cb")).toBe(true);
    expect(isReturnPath("/mindpool/enroll//evil.example")).toBe(false);
    expect(isReturnPath("/mindpool/admin")).toBe(false);
    expect(isReturnPath("//evil.example/mindpool/enroll")).toBe(false);
    rememberReturnTo("/chat");
    expect(consumeReturnTo()).toBeNull();
  });

  it("gives the page back once", () => {
    rememberReturnTo("/mindpool/enroll?code=AB12-CD34&sso=1");
    expect(consumeReturnTo()).toBe("/mindpool/enroll?code=AB12-CD34&sso=1");
    expect(consumeReturnTo()).toBeNull();
  });

  it("forgets after 15 minutes or when cleared", () => {
    rememberReturnTo("/mindpool/enroll?code=X");
    expect(consumeReturnTo(Date.now() + 16 * 60 * 1000)).toBeNull();
    rememberReturnTo("/mindpool/enroll?code=X");
    clearReturnTo();
    expect(consumeReturnTo()).toBeNull();
  });
});
