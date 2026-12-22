import { describe, expect, it } from "vitest";
import { parseRole } from "./role";
import { parentDir } from "../Projects/FolderPicker";

describe("parseRole", () => {
  it("accepts the three roles only", () => {
    expect(parseRole({ role: "work" })).toBe("work");
    expect(parseRole({ role: "personal" })).toBe("personal");
    expect(parseRole({ role: "server" })).toBe("server");
    expect(parseRole({ role: null })).toBeNull();
    expect(parseRole({ role: "admin" })).toBeNull();
    expect(parseRole(null)).toBeNull();
  });
});

describe("parentDir", () => {
  it("walks up POSIX and Windows paths", () => {
    expect(parentDir("/Users/me/Docs")).toBe("/Users/me");
    expect(parentDir("/Users")).toBe("/");
    expect(parentDir("C:\\Users\\me")).toBe("C:\\Users");
    expect(parentDir("C:\\Users")).toBe("C:\\");
  });
});
