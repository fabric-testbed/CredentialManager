"use client";

/**
 * Whether Storage is enabled in this deployment, from `/api/storage-status`.
 *
 * Fetched once per page load and shared: the icon rail and the pages all ask,
 * and a single in-flight promise keeps that to one request. A failed fetch is
 * retried once, then reported as `unavailable` (not `disabled`: we do not know
 * the answer). It is treated like disabled for gating, but not cached, so a
 * later mount may retry.
 */
import { useEffect, useState } from "react";

export interface StorageStatusState {
  state: "loading" | "enabled" | "disabled" | "unavailable";
  serviceProjectUuid: string;
}

const LOADING: StorageStatusState = { state: "loading", serviceProjectUuid: "" };
const DISABLED: StorageStatusState = { state: "disabled", serviceProjectUuid: "" };
const UNAVAILABLE: StorageStatusState = { state: "unavailable", serviceProjectUuid: "" };

const RETRY_DELAY_MS = 1500;

let resolved: StorageStatusState | null = null;
let inflight: Promise<StorageStatusState> | null = null;

async function fetchStatus(): Promise<StorageStatusState> {
  const res = await fetch("/api/storage-status", { cache: "no-store" });
  if (!res.ok) throw new Error(`status ${res.status}`);
  const body = await res.json();
  resolved = body?.enabled
    ? {
        state: "enabled",
        serviceProjectUuid: String(body.serviceProjectUuid ?? ""),
      }
    : DISABLED;
  return resolved;
}

function load(): Promise<StorageStatusState> {
  if (resolved) return Promise.resolve(resolved);
  if (!inflight) {
    inflight = fetchStatus()
      .catch(async () => {
        await new Promise((r) => setTimeout(r, RETRY_DELAY_MS));
        return fetchStatus();
      })
      .catch(() => UNAVAILABLE)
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
