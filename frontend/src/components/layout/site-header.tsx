import { PackageCheck } from "lucide-react";
import Link from "next/link";

export function SiteHeader() {
  return (
    <header className="border-b border-border">
      <div className="mx-auto flex h-14 w-full max-w-5xl items-center px-6">
        <Link href="/" className="flex items-center gap-2 font-semibold tracking-tight">
          <PackageCheck aria-hidden className="size-5 text-primary" />
          RescueFlow AI
        </Link>
      </div>
    </header>
  );
}
