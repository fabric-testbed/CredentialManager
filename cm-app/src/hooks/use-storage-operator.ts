"use client";

/**
 * Whether the signed-in person may administer storage.
 *
 * Deliberately the same rule the Ceph Manager enforces in `authorize()` - a
 * facility administrator, or an owner of the storage service project - so the
 * navigation cannot offer a page the server will refuse.
 *
 * Kept separate from `useStorageSession`, which also mints a token and loads
 * clusters. The header needs the answer and none of that work, and it renders
 * on every page.
 */
import { useEffect, useState } from "react";

import { isStorageProjectOwnerRole } from "@/lib/config";
import { useStorageStatus } from "@/hooks/use-storage-status";
import { getPerson } from "@/services/core-api-service";

/**
 * Keyed by user, not a bare flag.
 *
 * Logging out clears `cmUserID` and `cmUserStatus` but not this, so a shared
 * cache would let an administrator log out, a non-administrator log in to the
 * same tab, and the Storage Admin link stay visible. The server still refuses
 * them, but offering a link that 401s is the exact thing this hook exists to
 * avoid. Including the uuid means a different user simply cannot read the
 * previous user's answer, whatever logout forgets to clear.
 */
function cacheKey(userId: string, serviceProjectUuid: string): string {
  return `cmStorageOperator:${userId}:${serviceProjectUuid}`;
}

const FACILITY_ROLES = [
  "facility-operators",
  "facility-operator",
  "Facility Operators",
];

export function useStorageOperator(): boolean {
  // Nothing to ask until Storage is known to be on here, and the service
  // project UUID the role check needs comes with that answer.
  const { state, serviceProjectUuid } = useStorageStatus();
  const enabled = state === "enabled";
  // The cache key includes the service project UUID, which is only known once
  // the status arrives, so the cached answer is read here rather than in the
  // initial state. `enabled` is true only on the client, after that fetch.
  const userKey = enabled ? sessionStorage.getItem("cmUserID") : null;
  const key = userKey ? cacheKey(userKey, serviceProjectUuid) : "";
  const cached = key ? sessionStorage.getItem(key) : null;
  const [fresh, setFresh] = useState<{ key: string; value: boolean } | null>(null);
  const isOperator = fresh && fresh.key === key ? fresh.value : cached === "true";

  useEffect(() => {
    if (!enabled) return;
    // Cached for the session: the roles do not change mid-session, and the
    // header would otherwise re-ask on every navigation. The cached answer is
    // read during render (see above), so there is nothing to set here.
    const cachedFor = sessionStorage.getItem("cmUserID");
    if (
      cachedFor &&
      sessionStorage.getItem(cacheKey(cachedFor, serviceProjectUuid)) !== null
    )
      return;
    let cancelled = false;
    (async () => {
      try {
        const userId = sessionStorage.getItem("cmUserID");
        if (!userId) return;
        const { data } = await getPerson(userId);
        const roles: Array<{ name: string }> = data.results?.[0]?.roles ?? [];
        const operator =
          roles.some((r) => FACILITY_ROLES.includes(r.name)) ||
          roles.some((r) => isStorageProjectOwnerRole(r.name, serviceProjectUuid));
        if (cancelled) return;
        const k = cacheKey(userId, serviceProjectUuid);
        sessionStorage.setItem(k, String(operator));
        setFresh({ key: k, value: operator });
      } catch {
        // A failed lookup hides the link rather than showing one that 401s.
        if (!cancelled) {
          const userId = sessionStorage.getItem("cmUserID");
          if (userId)
            setFresh({ key: cacheKey(userId, serviceProjectUuid), value: false });
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [enabled, serviceProjectUuid]);

  return isOperator;
}
