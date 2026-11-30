"use client";

import Image from "next/image";
import { useUserStatus } from "@/hooks/use-user-status";
import CredentialManagerPage from "@/app/cm/page";

export default function Home() {
  const { cmUserStatus } = useUserStatus();

  if (cmUserStatus === "active") {
    return <CredentialManagerPage />;
  }

  return (
    <div className="flex flex-col items-center py-10">
      <h1>FABRIC Credential Manager</h1>
      <Image
        src="/fabric-brand.png"
        width={490}
        height={210}
        className="my-4"
        alt="FABRIC Logo"
      />
      <div className="bg-fabric-blue-tint border border-fabric-blue-tint-border text-fabric-ink-body p-4 mb-4">
        Please consult{" "}
        <a
          href="https://learn.fabric-testbed.net/knowledge-base/obtaining-and-using-fabric-api-tokens/"
          target="_blank"
          rel="noreferrer"
        >
          this guide
        </a>{" "}
        for obtaining and using FABRIC API tokens.
      </div>
    </div>
  );
}
