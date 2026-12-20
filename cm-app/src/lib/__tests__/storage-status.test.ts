import { afterEach, describe, expect, it, vi } from "vitest";

import { GET } from "@/app/api/storage-status/route";
import { isStorageProjectOwnerRole } from "../config";
import { DEFAULT_STORAGE_SERVICE_PROJECT_UUID } from "../storage-config";

afterEach(() => vi.unstubAllEnvs());

async function status() {
  const res = await GET();
  return { res, body: await res.json() };
}

describe("GET /api/storage-status", () => {
  it("is disabled with the default project UUID when nothing is set", async () => {
    vi.stubEnv("STORAGE_API_URL", "");
    vi.stubEnv("STORAGE_SERVICE_PROJECT_UUID", "");
    const { res, body } = await status();
    expect(body).toEqual({
      enabled: false,
      serviceProjectUuid: DEFAULT_STORAGE_SERVICE_PROJECT_UUID,
    });
    expect(res.headers.get("Cache-Control")).toBe("no-store");
  });

  it.each(["/", "///", " / "])("is disabled for slash-only STORAGE_API_URL %j", async (v) => {
    vi.stubEnv("STORAGE_API_URL", v);
    const { body } = await status();
    expect(body.enabled).toBe(false);
  });

  it("is enabled when STORAGE_API_URL is set, without revealing it", async () => {
    vi.stubEnv("STORAGE_API_URL", "https://ceph.example.test");
    vi.stubEnv("STORAGE_SERVICE_PROJECT_UUID", "");
    const { body } = await status();
    expect(body.enabled).toBe(true);
    expect(JSON.stringify(body)).not.toContain("ceph.example.test");
  });

  it("uses STORAGE_SERVICE_PROJECT_UUID when provided", async () => {
    vi.stubEnv("STORAGE_API_URL", "https://ceph.example.test");
    vi.stubEnv("STORAGE_SERVICE_PROJECT_UUID", " 11111111-2222-3333-4444-555555555555 ");
    const { body } = await status();
    expect(body.serviceProjectUuid).toBe("11111111-2222-3333-4444-555555555555");
  });

  it("can set a project UUID while disabled", async () => {
    vi.stubEnv("STORAGE_API_URL", "");
    vi.stubEnv("STORAGE_SERVICE_PROJECT_UUID", "abc");
    const { body } = await status();
    expect(body).toEqual({ enabled: false, serviceProjectUuid: "abc" });
  });
});

describe("isStorageProjectOwnerRole", () => {
  const uuid = "6B8DD6EB-4b2b-4656-b3ee-ce61f91a12b4";
  it("accepts only <uuid>-po, case-insensitively", () => {
    expect(isStorageProjectOwnerRole(`${uuid.toLowerCase()}-po`, uuid)).toBe(true);
    expect(isStorageProjectOwnerRole(`${uuid.toLowerCase()}-pm`, uuid)).toBe(false);
    expect(isStorageProjectOwnerRole("other-po", uuid)).toBe(false);
  });
  it("follows the UUID supplied, not a built-in one", () => {
    expect(isStorageProjectOwnerRole("abc-po", "abc")).toBe(true);
    expect(isStorageProjectOwnerRole(`${uuid}-po`, "abc")).toBe(false);
  });
  it("is false for empty inputs", () => {
    expect(isStorageProjectOwnerRole("", uuid)).toBe(false);
    expect(isStorageProjectOwnerRole("-po", "")).toBe(false);
  });
});
