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
    <div className="app-shell h-dvh flex flex-col overflow-hidden">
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
      {/* On a phone the rail is a row under the top bar, so the page keeps
          its full width. */}
      <div className="app-shell-body flex flex-1 min-h-0 flex-col md:flex-row">
        {cmUserStatus === "active" && <IconRail />}
        <div className="app-shell-main flex flex-1 min-w-0 min-h-0 flex-col overflow-y-auto overflow-x-hidden bg-background">
          <main className="flex-1 px-3 pt-3 pb-[22px] md:px-[18px] md:pt-3.5 md:pb-[26px]">{children}</main>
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
