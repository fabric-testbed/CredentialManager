/**
 * Base URL of the Ceph Manager this deployment proxies Storage requests to,
 * or `null` when Storage is not enabled here.
 *
 * Read from the environment on every call, never at module load: one
 * `cm-app` image serves every tier, so the value must come from the container's
 * runtime environment and not be frozen in at build time.
 */
export function getStorageApiBase(): string | null {
  const raw = process.env.STORAGE_API_URL?.trim();
  if (!raw) return null;
  return raw.replace(/\/+$/, "") || null;
}

/**
 * UUID of the "Service - FABRIC Ceph" project. Alpha and beta have their own
 * Core API databases, so this is runtime configuration; the default is the
 * production project, so production needs no extra variable.
 */
export const DEFAULT_STORAGE_SERVICE_PROJECT_UUID =
  "6b8dd6eb-4b2b-4656-b3ee-ce61f91a12b4";

export interface StorageStatus {
  enabled: boolean;
  serviceProjectUuid: string;
}

/** What the browser may know: never the upstream URL itself. */
export function getStorageStatus(): StorageStatus {
  return {
    enabled: getStorageApiBase() !== null,
    serviceProjectUuid:
      process.env.STORAGE_SERVICE_PROJECT_UUID?.trim() ||
      DEFAULT_STORAGE_SERVICE_PROJECT_UUID,
  };
}
