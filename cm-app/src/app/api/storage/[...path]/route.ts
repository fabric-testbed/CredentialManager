import { NextRequest, NextResponse } from "next/server";

import { getStorageApiBase } from "@/lib/storage-config";

async function proxyRequest(
  req: NextRequest,
  { params }: { params: Promise<{ path: string[] }> }
) {
  // Fail closed: with no Ceph Manager configured, never forward a user's token
  // anywhere. Read per request so the container's runtime env is what counts.
  const base = getStorageApiBase();
  if (!base) {
    return NextResponse.json(
      { detail: "Storage is not enabled in this environment" },
      { status: 503 }
    );
  }

  const { path } = await params;
  // Sanitize path segments to prevent path traversal attacks
  const sanitizedPath = path
    .map((segment: string) => segment.replace(/\.\./g, ""))
    .filter((segment: string) => segment.length > 0);
  if (sanitizedPath.length === 0) {
    return NextResponse.json({ detail: "Invalid path" }, { status: 400 });
  }
  const targetPath = sanitizedPath.join("/");
  const searchParams = req.nextUrl.searchParams.toString();
  const url = `${base}/${targetPath}${searchParams ? "?" + searchParams : ""}`;

  const headers: Record<string, string> = {
    "Content-Type": "application/json",
  };

  const authHeader = req.headers.get("Authorization");
  if (authHeader) {
    headers["Authorization"] = authHeader;
  }

  const fetchInit: RequestInit = {
    method: req.method,
    headers,
  };

  if (req.method !== "GET" && req.method !== "HEAD") {
    try {
      const body = await req.text();
      if (body) {
        fetchInit.body = body;
      }
    } catch {
      // no body
    }
  }

  try {
    const response = await fetch(url, fetchInit);
    const data = await response.text();

    return new NextResponse(data, {
      status: response.status,
      headers: {
        "Content-Type": response.headers.get("Content-Type") || "application/json",
      },
    });
  } catch (error) {
    console.error("Storage API proxy error:", error);
    return NextResponse.json(
      { detail: "Failed to connect to Storage API" },
      { status: 502 }
    );
  }
}

export const GET = proxyRequest;
export const POST = proxyRequest;
export const PUT = proxyRequest;
export const DELETE = proxyRequest;
export const PATCH = proxyRequest;
