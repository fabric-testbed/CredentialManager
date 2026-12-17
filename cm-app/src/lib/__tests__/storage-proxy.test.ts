import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

import { GET, POST } from "@/app/api/storage/[...path]/route";
import { getStorageApiBase } from "../storage-config";

const ctx = (path: string[]) => ({ params: Promise.resolve({ path }) });

describe("storage proxy", () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    vi.stubGlobal("fetch", fetchMock);
    fetchMock.mockReset();
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.unstubAllEnvs();
  });

  it.each([undefined, "", "   "])("answers 503 and sends nothing when STORAGE_API_URL is %j", async (v) => {
    vi.stubEnv("STORAGE_API_URL", v as string);
    if (v === undefined) delete process.env.STORAGE_API_URL;
    const req = new NextRequest("http://cm.local/api/storage/cluster/info", {
      headers: { Authorization: "Bearer secret" },
    });
    for (const handler of [GET, POST]) {
      const res = await handler(req, ctx(["cluster", "info"]));
      expect(res.status).toBe(503);
      expect(await res.json()).toEqual({
        detail: "Storage is not enabled in this environment",
      });
    }
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("forwards path, query and Authorization to the configured base", async () => {
    vi.stubEnv("STORAGE_API_URL", "http://ceph.test:9000/");
    fetchMock.mockResolvedValue(
      new Response('{"ok":true}', {
        status: 200,
        headers: { "Content-Type": "application/json" },
      })
    );
    const req = new NextRequest("http://cm.local/api/storage/cluster/info?a=1&b=2", {
      headers: { Authorization: "Bearer tok" },
    });
    const res = await GET(req, ctx(["cluster", "info"]));
    expect(res.status).toBe(200);
    expect(await res.text()).toBe('{"ok":true}');
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("http://ceph.test:9000/cluster/info?a=1&b=2");
    expect(init.headers.Authorization).toBe("Bearer tok");
  });
});

describe("getStorageApiBase", () => {
  afterEach(() => vi.unstubAllEnvs());

  it("is null when unset or blank", () => {
    vi.stubEnv("STORAGE_API_URL", "");
    expect(getStorageApiBase()).toBeNull();
  });
  it("strips trailing slashes and reads the env on each call", () => {
    vi.stubEnv("STORAGE_API_URL", "https://x.test//");
    expect(getStorageApiBase()).toBe("https://x.test");
    vi.stubEnv("STORAGE_API_URL", "https://y.test");
    expect(getStorageApiBase()).toBe("https://y.test");
  });
});
