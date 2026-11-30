"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import Image from "next/image";
import { cn } from "@/lib/utils";
import { featureFlags } from "@/lib/config";
import { useStorageOperator } from "@/hooks/use-storage-operator";

// The portal's nav link: quiet gray text, and a yellow rule under the page
// you are on (and under whatever you hover).
const navLinkClass = (active: boolean) =>
  cn(
    "px-2 py-3 text-[15px] no-underline hover:no-underline border-b-[3px] transition-colors",
    active
      ? "border-fabric-warning text-fabric-gray-600"
      : "border-transparent text-fabric-gray-800 hover:border-fabric-warning hover:text-fabric-gray-600"
  );

interface HeaderProps {
  cmUserStatus: string;
}

export default function Header({ cmUserStatus }: HeaderProps) {
  const pathname = usePathname();
  const isStorageOperator = useStorageOperator(cmUserStatus === "active");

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
    <nav className="sticky top-0 z-50 flex items-center justify-between px-2 bg-fabric-bg-light text-[15px]">
      <Link href="/" className="flex items-center gap-2 py-2 no-underline hover:no-underline">
        <Image
          src="/fabric-brand.png"
          width={51}
          height={24}
          alt="FABRIC Logo"
        />
        <span className="text-fabric-navy font-medium">
          FABRIC Credential Manager
        </span>
      </Link>

      {cmUserStatus === "active" && (
        <div className="flex flex-row gap-2 self-stretch items-stretch">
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

      <div>
        {cmUserStatus === "active" ? (
          <button
            onClick={handleLogout}
            className="px-3 py-1.5 text-sm border border-fabric-success text-fabric-success rounded-md transition-colors hover:bg-fabric-success hover:text-white"
          >
            Log out
          </button>
        ) : (
          <button
            onClick={handleLogin}
            className="px-3 py-1.5 text-sm border border-fabric-primary text-fabric-primary rounded-md transition-colors hover:bg-fabric-primary hover:text-white"
          >
            Log in
          </button>
        )}
      </div>
    </nav>
  );
}
