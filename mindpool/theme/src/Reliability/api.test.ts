import { describe, expect, it } from "vitest";
import { storageBody, type StorageSettings } from "./api";

const base: StorageSettings = {
  kind: "s3",
  directory: "",
  endpoint: " https://s3.example.com ",
  bucket: "b",
  region: "",
  access_key: "AK",
  prefix: "mp/",
};

describe("storageBody", () => {
  it("leaves out a blank secret so the saved one stays", () => {
    const body = storageBody({ ...base, secret_key: "  " });
    expect("secret_key" in body).toBe(false);
    expect(body.endpoint).toBe("https://s3.example.com");
  });
  it("sends a new secret", () => {
    expect(storageBody({ ...base, secret_key: "s" }).secret_key).toBe("s");
  });
  it("drops what the server never takes", () => {
    expect("has_secret" in storageBody({ ...base, has_secret: true })).toBe(false);
  });
});
