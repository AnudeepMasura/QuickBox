"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

export function DeskNavLink({ href, children }: { href: "/desk" | "/metrics" | "/brands"; children: ReactNode }) {
  const pathname = usePathname();
  const current = pathname === href || pathname.startsWith(`${href}/`);
  return (
    <Link
      href={href}
      aria-current={current ? "page" : undefined}
      className={`rounded-md px-2.5 py-1.5 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-desk-amber ${
        current ? "bg-desk-paper/15 text-desk-paper" : "text-desk-paper/75 hover:bg-desk-paper/10 hover:text-desk-paper"
      }`}
    >
      {children}
    </Link>
  );
}
