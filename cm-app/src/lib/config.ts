export const apiConfig = {
  fabricCoreApiUrl: {
    alpha: "https://alpha-6.fabric-testbed.net",
    beta: "https://beta-3.fabric-testbed.net",
    production: "https://uis.fabric-testbed.net",
  },
  credentialManagerApiUrl: {
    alpha: "https://alpha-2.fabric-testbed.net/credmgr/tokens",
    beta: "https://beta-2.fabric-testbed.net/credmgr/tokens",
    production: "https://cm.fabric-testbed.net/credmgr/tokens",
  },
  authCookieName: {
    alpha: "fabric-service-alpha",
    beta: "fabric-service-beta",
    production: "fabric-service",
  },
  llmProjectName: {
    alpha: "FABRIC-LLM",
    beta: "FABRIC-LLM",
    production: "FABRIC-LLM",
  },
  storageProject: {
    alpha: "FABRIC-Storage",
    beta: "FABRIC-Storage",
    production: "FABRIC-Storage",
  },
} as const;

export type Environment = "alpha" | "beta" | "production";

export function getEnvironment(): Environment {
  if (typeof window === "undefined") return "production";
  const href = window.location.href;
  if (href.includes("alpha")) return "alpha";
  if (href.includes("beta")) return "beta";
  return "production";
}

export function getCoreApiUrl(): string {
  return apiConfig.fabricCoreApiUrl[getEnvironment()];
}

export function getCredentialManagerApiUrl(): string {
  return apiConfig.credentialManagerApiUrl[getEnvironment()];
}

export function getLlmProjectName(): string {
  return apiConfig.llmProjectName[getEnvironment()];
}

export function getStorageProject(): string {
  return apiConfig.storageProject[getEnvironment()];
}

/**
 * True when `roleName` denotes ownership of the FABRIC Ceph service project.
 *
 * The Core API expresses project roles as `<project-uuid>-po` (owner) and
 * `<project-uuid>-pm` (member); only the owner suffix grants operator rights,
 * matching the Ceph Manager's `is_owner` check. The service project's UUID comes
 * from `/api/storage-status` (it differs per deployment), so it is passed in.
 */
export function isStorageProjectOwnerRole(
  roleName: string,
  serviceProjectUuid: string
): boolean {
  if (!roleName || !serviceProjectUuid) return false;
  return roleName.toLowerCase() === `${serviceProjectUuid.toLowerCase()}-po`;
}

// Feature flags — set to true to enable
export const featureFlags = {
  llmTokens: false,
} as const;
