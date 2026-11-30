"use client";

import { useSyncExternalStore } from "react";
import Image from "next/image";
import { getEnvironment, type Environment } from "@/lib/config";
import { portalLinkMap } from "@/lib/external-links";

const subscribeNever = () => () => {};
const serverEnvironment = (): Environment => "production";

const footerLinkClass =
  "text-fabric-muted no-underline hover:text-fabric-ink-body hover:underline";

// Mirrors the portal's 2.0 footer: one quiet line under a hairline. The
// policy pages live on the portal, so the links go there.
export default function Footer() {
  const environment = useSyncExternalStore(
    subscribeNever,
    getEnvironment,
    serverEnvironment
  );
  const portalLink = portalLinkMap[environment];

  return (
    <footer className="mt-auto flex min-h-[34px] flex-wrap items-center justify-between gap-2 border-t border-fabric-border bg-fabric-surface px-[18px] py-2 text-[11px] text-fabric-muted">
      <div className="flex items-center gap-[7px]">
        <Image src="/nsf-seal.png" width={18} height={18} alt="NSF" />
        <span>
          Funded by NSF grants CNS-1935966, CNS-2029176, CNS-2029200,
          CNS-2029235, CNS-2029260, CNS-2029261, CNS-2330891
        </span>
      </div>
      <div className="ml-auto flex flex-wrap items-center gap-x-3.5 gap-y-1">
        <a
          href={`${portalLink}useful-links/aup`}
          target="_blank"
          rel="noopener noreferrer"
          className={footerLinkClass}
        >
          Acceptable Use Policy
        </a>
        <a
          href={`${portalLink}useful-links/cookie-policy`}
          target="_blank"
          rel="noopener noreferrer"
          className={footerLinkClass}
        >
          Cookie Policy
        </a>
        <a
          href="https://trustedci.org/"
          target="_blank"
          rel="noopener noreferrer"
          className={footerLinkClass}
        >
          Trusted CI
        </a>
        <span>&copy; FABRIC {new Date().getFullYear()}</span>
      </div>
    </footer>
  );
}
