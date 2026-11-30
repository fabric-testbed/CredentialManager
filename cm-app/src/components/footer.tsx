"use client";

export default function Footer() {
  return (
    <footer className="flex flex-col items-center justify-center gap-1 py-6 px-4 w-full bg-fabric-bg-light text-fabric-gray-800 text-sm text-center">
      <span>
        FABRIC is funded by NSF grants CNS-1935966, CNS-2029176, CNS-2029200,
        CNS-2029235, CNS-2029260, CNS-2029261 and CNS-2330891.
      </span>
      <span className="font-bold">
        &copy; FABRIC {new Date().getFullYear()}
      </span>
    </footer>
  );
}
