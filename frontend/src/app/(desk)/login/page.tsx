import { Package } from "lucide-react";

import { SignInForm } from "@/components/desk/sign-in-form";

export default function SignInPage() {
  return (
    <main className="flex flex-1 items-start justify-center overflow-y-auto px-4 py-16 sm:items-center sm:py-8">
      <div className="w-full max-w-sm drop-shadow-[0_1px_1px_rgb(20_35_58/0.14)]">
        <div className="desk-slip bg-desk-paper px-6 pt-6">
          <div className="flex items-center gap-3">
            <span className="flex size-10 shrink-0 items-center justify-center rounded-lg bg-desk-ink">
              <Package aria-hidden className="size-5 text-desk-amber" strokeWidth={2.25} />
            </span>
            <div>
              <h1 className="text-xl leading-tight font-bold">RescueFlow desk</h1>
              <p className="text-[0.9375rem] leading-snug text-desk-muted">For Dellivery&apos;s NDR team</p>
            </div>
          </div>
          <SignInForm />
          <p className="mt-6 border-t border-dashed border-desk-ink/25 pt-3 pb-2 text-sm leading-snug text-desk-muted">
            No account, or locked out? Ask your team lead: accounts are made and reset by them.
          </p>
        </div>
      </div>
    </main>
  );
}
