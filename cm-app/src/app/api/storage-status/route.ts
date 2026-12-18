import { NextResponse } from "next/server";

import { getStorageStatus } from "@/lib/storage-config";

// Answers from this container's runtime environment; it must never be
// prerendered at build time, since one image serves every tier.
export const dynamic = "force-dynamic";

export async function GET() {
  return NextResponse.json(getStorageStatus(), {
    headers: { "Cache-Control": "no-store" },
  });
}
