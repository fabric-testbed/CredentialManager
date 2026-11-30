import type { Metadata } from "next";
import { Inter, Geist_Mono } from "next/font/google";
import Providers from "@/components/providers";
import "./globals.css";

// Inter, with the same subsets and weights the portal loads.
const inter = Inter({
  variable: "--font-inter",
  subsets: ["latin", "latin-ext"],
  weight: ["300", "400", "500", "600", "700"],
});

const geistMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  title: "FABRIC Credential Manager",
  description: "Manage OAuth2 credentials and JWT tokens for FABRIC testbed researchers",
  icons: {
    icon: "/fabric.ico",
  },
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body
        className={`${inter.variable} ${geistMono.variable} antialiased`}
      >
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
