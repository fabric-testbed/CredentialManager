"use client";

import Image from "next/image";

// Mirrors the portal's 2.0 footer: one quiet line under a hairline.
export default function Footer() {
  return (
    <footer className="flex flex-wrap items-center justify-between gap-2 min-h-[34px] px-[18px] py-2 text-[11px] text-fabric-muted bg-fabric-surface border-t border-fabric-border">
      <div className="flex items-center gap-[7px]">
        <Image src="/nsf-seal.png" width={18} height={18} alt="NSF" />
        <span>
          Funded by NSF grants CNS-1935966, CNS-2029176, CNS-2029200,
          CNS-2029235, CNS-2029260, CNS-2029261, CNS-2330891
        </span>
      </div>
      <span className="ml-auto">&copy; FABRIC {new Date().getFullYear()}</span>
    </footer>
  );
}
