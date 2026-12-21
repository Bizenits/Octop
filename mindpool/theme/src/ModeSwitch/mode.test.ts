import { afterEach, describe, expect, it, vi } from "vitest";
import { canSwitchMode, currentMode, switchMode } from "./mode";

describe("mode switch", () => {
  afterEach(() => {
    window.localStorage.clear();
    delete (window as { octopDesktop?: unknown }).octopDesktop;
  });

  it("reads the mode from the instance role", () => {
    expect(currentMode()).toBe("personal");
    window.localStorage.setItem("mindpool:role", "work");
    expect(currentMode()).toBe("work");
  });

  it("is only offered inside the desktop client", () => {
    expect(canSwitchMode()).toBe(false);
    (window as { octopDesktop?: unknown }).octopDesktop = {};
    expect(canSwitchMode()).toBe(true);
    window.localStorage.setItem("mindpool:role", "server");
    expect(canSwitchMode()).toBe(false);
  });

  it("asks the shell by navigating to the switch address", () => {
    const assign = vi.fn();
    switchMode("work", assign);
    expect(assign).toHaveBeenCalledWith("/__mindpool/mode/work");
  });
});
