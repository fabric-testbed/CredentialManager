"use client";

import { type ReactNode } from "react";
import { ThemeProvider } from "next-themes";
import { Toaster } from "@/components/ui/sonner";
import { UserStatusProvider, useUserStatus } from "@/hooks/use-user-status";
import { useSessionTimeout } from "@/hooks/use-session-timeout";
import Header from "@/components/header";
import Footer from "@/components/footer";
import IconRail from "@/components/icon-rail";
import SessionTimeoutModal from "@/components/session-timeout-modal";

function AppShell({ children }: { children: ReactNode }) {
  const { cmUserStatus, cmUserName, cmUserEmail } = useUserStatus();
  const { showModal1, showModal2, closeModal1, closeModal2 } =
    useSessionTimeout(cmUserStatus === "active");

  return (
    // The portal's shell: a fixed top bar, an icon rail, and a main column
    // that scrolls on its own with the footer at its end.
    <div className="h-dvh flex flex-col overflow-hidden">
      <Header
        cmUserStatus={cmUserStatus}
        userName={cmUserName}
        userEmail={cmUserEmail}
      />
      <SessionTimeoutModal
        timeLeft={300000}
        open={showModal1}
        onClose={closeModal1}
      />
      <SessionTimeoutModal
        timeLeft={60000}
        open={showModal2}
        onClose={closeModal2}
      />
      <div className="flex flex-1 min-h-0">
        {cmUserStatus === "active" && <IconRail />}
        <div className="flex flex-1 min-w-0 flex-col overflow-y-auto overflow-x-hidden bg-background">
          <main className="flex-1 px-[18px] pt-3.5 pb-[26px]">{children}</main>
          <Footer />
        </div>
      </div>
      <Toaster richColors position="top-right" />
    </div>
  );
}

export default function Providers({ children }: { children: ReactNode }) {
  return (
    // Light unless the user opts in to dark or "system", as on the portal.
    <ThemeProvider
      attribute="class"
      defaultTheme="light"
      enableSystem
      storageKey="fabricCmTheme"
      disableTransitionOnChange
    >
      <UserStatusProvider>
        <AppShell>{children}</AppShell>
      </UserStatusProvider>
    </ThemeProvider>
  );
}
