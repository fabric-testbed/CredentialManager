"use client";

/**
 * Whether Storage is enabled in this deployment, from `/api/storage-status`.
 *
 * Fetched once per page load and shared: the icon rail and the pages all ask,
 * and a single in-flight promise keeps that to one request. A failed fetch
 * counts as disabled and is not cached, so a later mount may retry.
 */
import { useEffect, useState } from "react";

export interface StorageStatusState {
  state: "loading" | "enabled" | "disabled";
  serviceProjectUuid: string;
}

const LOADING: StorageStatusState = { state: "loading", serviceProjectUuid: "" };
const DISABLED: StorageStatusState = { state: "disabled", serviceProjectUuid: "" };

let resolved: StorageStatusState | null = null;
let inflight: Promise<StorageStatusState> | null = null;

function load(): Promise<StorageStatusState> {
  if (resolved) return Promise.resolve(resolved);
  if (!inflight) {
    inflight = fetch("/api/storage-status", { cache: "no-store" })
      .then(async (res) => {
        if (!res.ok) throw new Error(`status ${res.status}`);
        const body = await res.json();
        resolved = body?.enabled
          ? {
              state: "enabled",
              serviceProjectUuid: String(body.serviceProjectUuid ?? ""),
            }
          : DISABLED;
        return resolved;
      })
      .catch(() => DISABLED)
      .finally(() => {
        inflight = null;
      });
  }
  return inflight;
}

export function useStorageStatus(): StorageStatusState {
  const [status, setStatus] = useState<StorageStatusState>(resolved ?? LOADING);

  useEffect(() => {
    let cancelled = false;
    load().then((s) => {
      if (!cancelled) setStatus(s);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  return status;
}
