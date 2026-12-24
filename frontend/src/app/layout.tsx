import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";

import "./globals.css";

// Variable names must match globals.css (`--font-sans` / `--font-geist-mono`).
const geistSans = Geist({
  variable: "--font-sans",
  subsets: ["latin"],
});

const geistMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  title: "RescueFlow AI",
  description: "Intelligent Last-Mile Delivery Recovery",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={`${geistSans.variable} ${geistMono.variable} h-full antialiased`}>
      {/* The ops pages add their header and footer in app/(ops)/layout.tsx; the
          customer chat (app/chat) has its own, without our internal branding. */}
      <body className="flex min-h-full flex-col bg-background text-foreground">{children}</body>
    </html>
  );
}
