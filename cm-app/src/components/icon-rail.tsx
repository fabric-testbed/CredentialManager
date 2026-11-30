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

interface RailItem {
  name: string;
  path: string;
  icon: LucideIcon;
}

// The portal's icon rail, holding this app's own pages. Shown only to a
// logged-in user, since every page on it needs a login.
export default function IconRail() {
  const pathname = usePathname();
  const isStorageOperator = useStorageOperator(true);

  const items: RailItem[] = [
    { name: "Tokens", path: "/", icon: ShieldCheck },
    ...(featureFlags.llmTokens
      ? [{ name: "LLM Tokens", path: "/llm", icon: Sparkles }]
      : []),
    ...(featureFlags.storage
      ? [{ name: "Storage", path: "/storage", icon: HardDrive }]
      : []),
    ...(featureFlags.storage && isStorageOperator
      ? [{ name: "Storage Admin", path: "/storage/admin", icon: DatabaseZap }]
      : []),
  ];

  return (
    <nav
      aria-label="Credential Manager pages"
      className="flex w-[74px] min-w-[74px] shrink-0 flex-col overflow-y-auto border-r border-fabric-border bg-fabric-surface"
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
              "flex flex-col items-center gap-[5px] border-l-[3px] px-0.5 py-[11px] text-center text-[9.5px] font-medium uppercase leading-tight tracking-[0.04em] no-underline transition-colors hover:no-underline",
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
