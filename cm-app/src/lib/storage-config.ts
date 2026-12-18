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
