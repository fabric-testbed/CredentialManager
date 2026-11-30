"use client";

import { useSyncExternalStore } from "react";
import { useTheme } from "next-themes";
import { Monitor, Moon, Sun, type LucideIcon } from "lucide-react";
import { cn } from "@/lib/utils";

type Preference = "light" | "dark" | "system";

const NEXT: Record<Preference, Preference> = {
  light: "dark",
  dark: "system",
  system: "light",
};
const ICONS: Record<Preference, LucideIcon> = {
  light: Sun,
  dark: Moon,
  system: Monitor,
};
const LABELS: Record<Preference, string> = {
  light: "Light theme",
  dark: "Dark theme",
  system: "System theme",
};

const subscribeNever = () => () => {};

// Cycles light -> dark -> system, as the portal's toggle does.
export default function ThemeToggle({
  className,
  showLabel = false,
}: {
  className?: string;
  showLabel?: boolean;
}) {
  const { theme, setTheme } = useTheme();
  // The stored preference is only known in the browser. Until hydration the
  // button shows the default, so server and client markup agree.
  const mounted = useSyncExternalStore(
    subscribeNever,
    () => true,
    () => false
  );
  const current: Preference =
    mounted && (theme === "dark" || theme === "system") ? theme : "light";
  const Icon = ICONS[current];
  const nextLabel = LABELS[NEXT[current]].toLowerCase();

  return (
    <button
      type="button"
      className={cn(
        "flex shrink-0 cursor-pointer items-center justify-center gap-2 text-white/85 transition-colors hover:bg-white/10 hover:text-white",
        !showLabel && "size-[30px]",
        className
      )}
      onClick={() => setTheme(NEXT[current])}
      title={`${LABELS[current]} (switch to ${nextLabel})`}
      aria-label={`${LABELS[current]}. Switch to ${nextLabel}`}
    >
      <Icon size={showLabel ? 14 : 16} aria-hidden="true" />
      {showLabel && <span>{LABELS[current]}</span>}
    </button>
  );
}
