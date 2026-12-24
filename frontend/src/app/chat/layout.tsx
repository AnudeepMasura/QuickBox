import type { Metadata, Viewport } from "next";
import { Mukta, Mukta_Malar } from "next/font/google";

// Only Latin is preloaded; Devanagari and Tamil load (by unicode-range) when the
// conversation uses them, so nobody on slow mobile data downloads three scripts.
const mukta = Mukta({
  variable: "--font-chat-latin",
  subsets: ["latin"],
  weight: ["400", "500", "700"],
});

const muktaMalar = Mukta_Malar({
  variable: "--font-chat-tamil",
  subsets: ["tamil"],
  weight: ["400", "500", "700"],
  preload: false,
});

export const metadata: Metadata = {
  title: "Dellivery chat",
  description: "Sort out your delivery with Dellivery.",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
};

export const viewport: Viewport = {
  themeColor: "#e9edf1",
  // The keyboard shrinks the page instead of covering the message box (Android).
  interactiveWidget: "resizes-content",
};

export default function ChatLayout({ children }: LayoutProps<"/chat">) {
  return (
    <div
      className={`${mukta.variable} ${muktaMalar.variable} flex h-dvh flex-col bg-chat-asphalt font-chat`}
    >
      <div className="mx-auto flex w-full max-w-xl min-h-0 flex-1 flex-col">{children}</div>
    </div>
  );
}
