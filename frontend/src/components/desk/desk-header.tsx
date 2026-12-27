import { LogOut, Package } from "lucide-react";
import Link from "next/link";
import { Suspense } from "react";

import { signOutAction } from "@/app/(desk)/actions";
import { DeskNavLink } from "@/components/desk/desk-nav-link";
import { currentUser } from "@/lib/ops/server";

const ROLE_LABELS = { desk: "Desk", ops_head: "Ops head" } as const;

async function UserArea() {
  const user = await currentUser();
  if (user === null) {
    return <p className="text-sm text-desk-paper/80">Cannot reach RescueFlow right now</p>;
  }
  return (
    <>
      <nav aria-label="Desk pages" className="flex items-center gap-1">
        <DeskNavLink href="/desk">Conversations</DeskNavLink>
        {user.role === "ops_head" ? (
          <>
            <DeskNavLink href="/metrics">Numbers</DeskNavLink>
            <DeskNavLink href="/brands">Brand policies</DeskNavLink>
          </>
        ) : null}
      </nav>
      <div className="ml-auto flex items-center gap-3">
        <p className="hidden text-sm leading-tight sm:block">
          <span className="font-semibold">{user.username}</span>{" "}
          <span className="text-desk-paper/70">({ROLE_LABELS[user.role]})</span>
        </p>
        <form action={signOutAction}>
          <button
            type="submit"
            className="flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-sm font-medium text-desk-paper/90 hover:bg-desk-paper/10 hover:text-desk-paper focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-desk-amber"
          >
            <LogOut aria-hidden className="size-4" />
            Sign out
          </button>
        </form>
      </div>
    </>
  );
}

export function DeskHeader() {
  return (
    <header className="shrink-0 bg-desk-ink text-desk-paper">
      <div className="flex h-12 items-center gap-4 px-4">
        <Link
          href="/desk"
          className="flex shrink-0 items-center gap-2 rounded-sm font-bold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-desk-amber"
        >
          <Package aria-hidden className="size-5 text-desk-amber" strokeWidth={2.25} />
          RescueFlow desk
        </Link>
        <Suspense fallback={null}>
          <UserArea />
        </Suspense>
      </div>
    </header>
  );
}
