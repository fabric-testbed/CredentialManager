"use client";

import { useState, useSyncExternalStore } from "react";
import Link from "next/link";
import Image from "next/image";
import { DropdownMenu } from "radix-ui";
import { ExternalLink, LogIn, Menu, X } from "lucide-react";
import { getEnvironment, type Environment } from "@/lib/config";
import { externalLinks, portalLinkMap } from "@/lib/external-links";
import ThemeToggle from "@/components/theme-toggle";

// Portal 2.0 top bar. It carries the FABRIC-wide links, the theme toggle and
// the account menu; this app's own pages live in the icon rail, as the
// portal's do.

const topbarLinkClass =
  "inline-flex items-center gap-1 px-2 py-1.5 text-xs whitespace-nowrap text-white no-underline hover:text-white hover:no-underline hover:bg-white/[0.08]";

const drawerLinkClass =
  "flex w-full cursor-pointer items-center gap-2 px-[18px] py-2.5 text-left text-[13px] text-white no-underline hover:bg-white/[0.08] hover:text-white hover:no-underline";

// The environment comes from the address bar, which the server render cannot
// see. Reading it this way gives the prerendered page the production links
// and swaps in the right ones after hydration, without a mismatch.
const subscribeNever = () => () => {};
const serverEnvironment = (): Environment => "production";

function Avatar({ name, size }: { name: string; size: number }) {
  const initials =
    name
      .split(/\s+/)
      .filter(Boolean)
      .slice(0, 2)
      .map((part) => part[0]?.toUpperCase())
      .join("") || "U";
  return (
    <span
      aria-hidden="true"
      style={{ width: size, height: size, fontSize: size * 0.4 }}
      // The one round thing in the design, as on the portal. Navy on sky
      // rather than the portal's white on teal, which is only 3.3:1.
      className="inline-flex shrink-0 items-center justify-center rounded-[50%] bg-fabric-sky font-semibold text-fabric-navy"
    >
      {initials}
    </span>
  );
}

interface HeaderProps {
  cmUserStatus: string;
  userName: string;
  userEmail: string;
}

export default function Header({
  cmUserStatus,
  userName,
  userEmail,
}: HeaderProps) {
  const [drawerOpen, setDrawerOpen] = useState(false);
  const isActive = cmUserStatus === "active";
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
  const displayName = userName || "Account";

  const handleLogin = () => {
    sessionStorage.removeItem("cmUserStatus");
    window.location.href = "/login";
  };

  const handleLogout = () => {
    for (const key of ["cmUserStatus", "cmUserID", "cmUserName", "cmUserEmail"]) {
      sessionStorage.removeItem(key);
    }
    window.location.href = "/logout";
  };

  return (
    <>
      <header className="z-50 flex h-[52px] min-h-[52px] shrink-0 items-center gap-1 bg-fabric-navy px-3.5">
        <Link
          href="/"
          className="mr-2 flex min-w-0 shrink items-center gap-2 no-underline hover:no-underline"
        >
          <Image
            src="/fabric-logo-light-horizontal.png"
            width={168}
            height={24}
            alt="FABRIC"
            priority
            className="shrink-0"
          />
          <span className="hidden whitespace-nowrap border border-fabric-sky/45 px-1.5 py-px text-[10px] font-semibold tracking-[0.08em] text-fabric-sky sm:inline">
            CREDENTIAL MANAGER
          </span>
        </Link>

        <nav
          aria-label="FABRIC"
          className="hidden flex-row items-center gap-1 lg:flex"
        >
          {fabricLinks.map((link) => (
            <a
              key={link.name}
              href={link.href}
              target="_blank"
              rel="noopener noreferrer"
              className={topbarLinkClass}
            >
              {link.name}
              <ExternalLink size={11} aria-hidden="true" />
            </a>
          ))}
        </nav>

        <div className="min-w-2 flex-1" />

        <ThemeToggle className="hidden lg:flex" />

        {isActive ? (
          <DropdownMenu.Root>
            <DropdownMenu.Trigger asChild>
              <button
                type="button"
                className="hidden shrink-0 cursor-pointer items-center gap-[7px] px-2 py-1 hover:bg-white/[0.08] lg:flex"
              >
                <Avatar name={displayName} size={28} />
                <span className="whitespace-nowrap text-xs text-white/90">
                  {displayName.split(" ")[0]}
                </span>
              </button>
            </DropdownMenu.Trigger>
            <DropdownMenu.Portal>
              <DropdownMenu.Content
                align="end"
                sideOffset={4}
                className="z-[300] w-60 border border-fabric-border-strong bg-fabric-surface shadow-[0_8px_26px_rgba(27,58,92,0.18)]"
              >
                <div className="flex items-center gap-2.5 border-b border-fabric-border-soft px-3.5 py-3">
                  <Avatar name={displayName} size={36} />
                  <div className="min-w-0">
                    <div className="truncate text-xs font-semibold text-fabric-ink">
                      {displayName}
                    </div>
                    {userEmail && (
                      <div className="truncate text-[11px] text-fabric-muted">
                        {userEmail}
                      </div>
                    )}
                  </div>
                </div>
                <DropdownMenu.Item asChild>
                  <a
                    href={`${portalLink}user`}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="flex cursor-pointer items-center gap-1.5 border-b border-fabric-border-soft px-3.5 py-2 text-xs font-medium text-fabric-ink no-underline outline-none hover:bg-fabric-surface-tint hover:text-fabric-ink hover:no-underline data-[highlighted]:bg-fabric-surface-tint"
                  >
                    User Profile
                    <ExternalLink size={11} aria-hidden="true" />
                  </a>
                </DropdownMenu.Item>
                <DropdownMenu.Item
                  onSelect={handleLogout}
                  className="cursor-pointer px-3.5 py-2 text-xs font-medium text-fabric-danger-fg outline-none hover:bg-fabric-surface-tint data-[highlighted]:bg-fabric-surface-tint"
                >
                  Log out
                </DropdownMenu.Item>
              </DropdownMenu.Content>
            </DropdownMenu.Portal>
          </DropdownMenu.Root>
        ) : (
          <button
            type="button"
            onClick={handleLogin}
            className="hidden shrink-0 cursor-pointer items-center gap-[5px] whitespace-nowrap border border-white/30 px-3 py-1 text-xs text-white/90 transition-colors hover:bg-white/10 lg:flex"
          >
            <LogIn size={14} aria-hidden="true" /> Log in
          </button>
        )}

        <button
          type="button"
          onClick={() => setDrawerOpen((open) => !open)}
          aria-label="Toggle menu"
          aria-expanded={drawerOpen}
          className="flex shrink-0 cursor-pointer items-center justify-center p-1 text-white/90 hover:bg-white/[0.08] lg:hidden"
        >
          {drawerOpen ? <X size={20} /> : <Menu size={20} />}
        </button>
      </header>

      {/* Below lg everything in the bar except the logo moves in here. */}
      {drawerOpen && (
        <div className="z-40 flex max-h-[calc(100dvh-52px)] shrink-0 flex-col overflow-y-auto border-t border-white/10 bg-fabric-navy py-2 lg:hidden">
          {isActive && (
            <div className="flex items-center gap-2.5 px-[18px] py-2.5">
              <Avatar name={displayName} size={32} />
              <div className="min-w-0">
                <div className="truncate text-[13px] font-semibold text-white">
                  {displayName}
                </div>
                {userEmail && (
                  <div className="truncate text-[11px] text-white/70">
                    {userEmail}
                  </div>
                )}
              </div>
            </div>
          )}
          {fabricLinks.map((link) => (
            <a
              key={link.name}
              href={link.href}
              target="_blank"
              rel="noopener noreferrer"
              className={drawerLinkClass}
            >
              {link.name}
              <ExternalLink size={11} aria-hidden="true" />
            </a>
          ))}
          <div className="my-1.5 h-px bg-white/10" />
          <ThemeToggle
            showLabel
            className="w-full justify-start px-[18px] py-2.5 text-[13px] text-white hover:bg-white/[0.08]"
          />
          <div className="my-1.5 h-px bg-white/10" />
          {isActive ? (
            <>
              <a
                href={`${portalLink}user`}
                target="_blank"
                rel="noopener noreferrer"
                className={drawerLinkClass}
              >
                User Profile
                <ExternalLink size={11} aria-hidden="true" />
              </a>
              <button
                type="button"
                onClick={handleLogout}
                className={drawerLinkClass}
              >
                Log out
              </button>
            </>
          ) : (
            <button
              type="button"
              onClick={handleLogin}
              className={drawerLinkClass}
            >
              <LogIn size={14} aria-hidden="true" /> Log in
            </button>
          )}
        </div>
      )}
    </>
  );
}
