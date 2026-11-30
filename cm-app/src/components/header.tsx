"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import Image from "next/image";
import { cn } from "@/lib/utils";
import { useSyncExternalStore } from "react";
import { ExternalLink } from "lucide-react";
import { featureFlags, getEnvironment, type Environment } from "@/lib/config";
import { externalLinks, portalLinkMap } from "@/lib/external-links";
import { useStorageOperator } from "@/hooks/use-storage-operator";

// Portal 2.0 top bar link: small white text on the navy bar, with a faint
// fill on hover. The portal has no "current page" state because its page
// navigation lives in a side rail; here the bar is the navigation, so the
// current page keeps the fill and gains the brand yellow rule.
const navLinkClass = (active: boolean) =>
  cn(
    "px-2 py-1.5 text-xs whitespace-nowrap text-white no-underline hover:text-white hover:no-underline hover:bg-white/[0.08]",
    active && "bg-white/[0.12] shadow-[inset_0_-2px_0_var(--color-fabric-yellow)]"
  );

// The environment comes from the address bar, which the server render cannot
// see. Reading it this way gives the prerendered page the production links
// and swaps in the right ones after hydration, without a mismatch.
const subscribeNever = () => () => {};
const serverEnvironment = (): Environment => "production";

const topbarButtonClass =
  "px-3 py-1 text-xs whitespace-nowrap text-white/90 border border-white/30 cursor-pointer transition-colors hover:bg-white/10";

interface HeaderProps {
  cmUserStatus: string;
}

export default function Header({ cmUserStatus }: HeaderProps) {
  const pathname = usePathname();
  const isStorageOperator = useStorageOperator(cmUserStatus === "active");
  const environment = useSyncExternalStore(
    subscribeNever,
    getEnvironment,
    serverEnvironment
  );
  const portalLink = portalLinkMap[environment];
  // The rest of FABRIC, as in the portal's own top bar. Shown whether or not
  // the user is logged in: these are where someone who cannot log in goes.
  const fabricLinks = [
    { name: "FABRIC Portal", href: portalLink },
    { name: "Knowledge Base", href: externalLinks.knowledgeBase },
    { name: "Contact Us", href: `${portalLink}help` },
  ];

  const handleLogin = () => {
    sessionStorage.removeItem("cmUserStatus");
    window.location.href = "/login";
  };

  const handleLogout = () => {
    sessionStorage.removeItem("cmUserStatus");
    sessionStorage.removeItem("cmUserID");
    window.location.href = "/logout";
  };

  return (
    <nav className="sticky top-0 z-50 flex items-center gap-1 h-[52px] min-h-[52px] shrink-0 px-3.5 bg-fabric-navy">
      <Link
        href="/"
        className="flex items-center gap-2 mr-2 shrink-0 no-underline hover:no-underline"
      >
        <Image
          src="/fabric-logo-light-horizontal.png"
          width={168}
          height={24}
          alt="FABRIC"
          priority
        />
        <span className="hidden lg:inline text-[10px] font-semibold tracking-[0.08em] whitespace-nowrap text-fabric-sky border border-fabric-sky/45 px-1.5 py-px">
          CREDENTIAL MANAGER
        </span>
      </Link>

      {cmUserStatus === "active" && (
        <div className="flex flex-row items-center gap-1">
          <Link
            href="/"
            className={navLinkClass(pathname === "/")}
          >
            FABRIC Tokens
          </Link>
          {featureFlags.llmTokens && (
            <Link
              href="/llm"
              className={navLinkClass(pathname === "/llm")}
            >
              LLM Tokens
            </Link>
          )}
          {featureFlags.storage && (
            <Link
              href="/storage"
              // Exact match: /storage/admin must not light up both links.
              className={navLinkClass(pathname === "/storage")}
            >
              Storage
            </Link>
          )}
          {featureFlags.storage && isStorageOperator && (
            <Link
              href="/storage/admin"
              className={navLinkClass(pathname === "/storage/admin")}
            >
              Storage Admin
            </Link>
          )}
        </div>
      )}

      {/* With all four of this app's pages showing, the bar needs about
          1130px to fit these as well, so they appear from xl (1280px) up.
          Narrower than that the bar keeps only this app's own pages. */}
      <div className="hidden xl:flex flex-row items-center gap-1">
        {cmUserStatus === "active" && (
          <span
            aria-hidden="true"
            className="mx-1.5 h-4 w-px bg-white/25"
          />
        )}
        {fabricLinks.map((link) => (
          <a
            key={link.name}
            href={link.href}
            target="_blank"
            rel="noopener noreferrer"
            className={cn(navLinkClass(false), "inline-flex items-center gap-1")}
          >
            {link.name}
            <ExternalLink size={11} aria-hidden="true" />
          </a>
        ))}
      </div>

      <div className="ml-auto shrink-0">
        {cmUserStatus === "active" ? (
          <button onClick={handleLogout} className={topbarButtonClass}>
            Log out
          </button>
        ) : (
          <button onClick={handleLogin} className={topbarButtonClass}>
            Log in
          </button>
        )}
      </div>
    </nav>
  );
}
