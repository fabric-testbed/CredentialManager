"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  DatabaseZap,
  HardDrive,
  ShieldCheck,
  Sparkles,
  type LucideIcon,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { featureFlags } from "@/lib/config";
import { useStorageOperator } from "@/hooks/use-storage-operator";
import { useStorageStatus } from "@/hooks/use-storage-status";

interface RailItem {
  name: string;
  path: string;
  icon: LucideIcon;
}

// The portal's icon rail, holding this app's own pages. Shown only to a
// logged-in user, since every page on it needs a login.
export default function IconRail() {
  const pathname = usePathname();
  // Hidden until the status arrives, so the entries never flash in and out.
  const storageEnabled = useStorageStatus().state === "enabled";
  const isStorageOperator = useStorageOperator();

  const items: RailItem[] = [
    { name: "Tokens", path: "/", icon: ShieldCheck },
    ...(featureFlags.llmTokens
      ? [{ name: "LLM Tokens", path: "/llm", icon: Sparkles }]
      : []),
    ...(storageEnabled
      ? [{ name: "Storage", path: "/storage", icon: HardDrive }]
      : []),
    ...(storageEnabled && isStorageOperator
      ? [{ name: "Storage Admin", path: "/storage/admin", icon: DatabaseZap }]
      : []),
  ];

  return (
    <nav
      aria-label="Credential Manager pages"
      className="flex w-full shrink-0 flex-row overflow-x-auto border-b border-fabric-border bg-fabric-surface md:w-[82px] md:min-w-[82px] md:flex-col md:overflow-x-hidden md:overflow-y-auto md:border-b-0 md:border-r"
    >
      {items.map((item) => {
        const Icon = item.icon;
        // Exact match: /storage/admin must not light up Storage as well.
        const active = pathname === item.path;
        return (
          <Link
            key={item.path}
            href={item.path}
            aria-current={active ? "page" : undefined}
            className={cn(
              "flex min-w-[68px] flex-[1_0_auto] flex-col items-center gap-[3px] border-b-[3px] px-2 pt-[7px] pb-[5px] text-center text-[11px] font-medium uppercase leading-tight tracking-[0.02em] no-underline transition-colors hover:no-underline md:flex-none md:gap-[5px] md:border-b-0 md:border-l-[3px] md:px-0.5 md:py-[11px]",
              active
                ? "border-fabric-blue bg-fabric-blue-tint text-fabric-blue hover:text-fabric-blue"
                : "border-transparent text-fabric-muted hover:bg-fabric-border-soft hover:text-fabric-ink-body"
            )}
          >
            <Icon size={19} strokeWidth={1.5} aria-hidden="true" />
            <span>{item.name}</span>
          </Link>
        );
      })}
    </nav>
  );
}
