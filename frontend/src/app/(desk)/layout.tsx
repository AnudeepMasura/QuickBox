import type { Metadata } from "next";
import { Mukta, Mukta_Malar } from "next/font/google";

// The customer chat's family: the desk reads the same Hindi, Hinglish and Tamil
// messages. Only Latin is preloaded; the other scripts load when a thread uses them.
const mukta = Mukta({
  variable: "--font-desk-latin",
  subsets: ["latin"],
  weight: ["400", "500", "600", "700"],
});

const muktaMalar = Mukta_Malar({
  variable: "--font-desk-tamil",
  subsets: ["tamil"],
  weight: ["400", "500", "600", "700"],
  preload: false,
});

export const metadata: Metadata = {
  title: "RescueFlow desk",
  description: "Dellivery's NDR desk: conversations with customers after a failed delivery.",
  robots: { index: false, follow: false },
};

// The ops desk: sign-in, conversations and the numbers. A route group, so its URLs
// are /login, /desk and /metrics; the Phase 0 status page keeps app/(ops).
export default function DeskLayout({ children }: LayoutProps<"/">) {
  return (
    <div
      className={`${mukta.variable} ${muktaMalar.variable} flex h-dvh flex-col bg-desk-floor font-desk text-desk-ink`}
    >
      {children}
    </div>
  );
}
