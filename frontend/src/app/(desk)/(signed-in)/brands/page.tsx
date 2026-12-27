import { Check } from "lucide-react";
import Link from "next/link";
import { redirect } from "next/navigation";
import { Suspense, type ReactNode } from "react";

import { BrandPolicyForm } from "@/components/desk/brand-policy-form";
import { listBrandPolicies } from "@/lib/ops/backend";
import { formatClock } from "@/lib/ops/display";
import {
  currentUser,
  opsClient,
  sessionToken,
  SIGN_IN_PATH,
} from "@/lib/ops/server";
import type { BrandPolicy } from "@/lib/ops/types";

// Global safety (backend/app/workflows/brand_policy.py): no brand setting reaches these.
const ALWAYS = [
  "A customer who says STOP is never messaged again.",
  "Every change is read back and needs the customer's yes.",
  "Nothing is promised: no refund, discount or free delivery.",
  "No phone number or address goes to the AI model.",
];

function Notice({ children }: { children: ReactNode }) {
  return (
    <p className="mx-auto max-w-xl px-6 py-16 text-center text-[0.9375rem] leading-relaxed text-desk-muted">
      {children}
    </p>
  );
}

const UNAVAILABLE = (
  <Notice>
    Cannot load the brand policies: RescueFlow is not answering. Reload the page
    to try again.
  </Notice>
);
const OPS_HEAD_ONLY = (
  <Notice>
    Only the ops head sets brand policies.{" "}
    <Link
      href="/desk"
      className="font-medium text-desk-ink underline underline-offset-2"
    >
      Back to the conversations
    </Link>
  </Notice>
);

function Brand({ policy }: { policy: BrandPolicy }) {
  return (
    <section
      aria-label={policy.brand}
      className="border-t border-desk-rule pt-4"
    >
      <div className="flex flex-wrap items-baseline justify-between gap-x-4">
        <h2 className="text-lg font-semibold">{policy.brand}</h2>
        <p className="text-sm text-desk-muted">
          {policy.configured && policy.updated_at !== null
            ? `Saved ${formatClock(policy.updated_at)} India time`
            : "Nothing saved: the bot does everything it can"}
        </p>
      </div>
      <BrandPolicyForm policy={policy} />
    </section>
  );
}

async function Policies() {
  const user = await currentUser();
  if (user === null) return UNAVAILABLE;
  // The backend refuses a desk user too (403); asking first saves the call.
  if (user.role !== "ops_head") return OPS_HEAD_ONLY;
  const token = await sessionToken(); // before opsClient(): see currentUser
  const outcome = await listBrandPolicies(opsClient(), token);
  if (outcome.kind === "unauthorized") redirect(SIGN_IN_PATH);
  if (outcome.kind === "forbidden") return OPS_HEAD_ONLY;
  if (outcome.kind === "unavailable") return UNAVAILABLE;
  if (outcome.brands.length === 0) {
    return (
      <Notice>
        No brands yet. A brand appears here with its first failed delivery.
      </Notice>
    );
  }
  return outcome.brands.map((policy) => (
    <Brand key={policy.brand} policy={policy} />
  ));
}

export default function BrandsPage() {
  return (
    <div className="min-h-0 flex-1 overflow-y-auto bg-desk-paper">
      <div className="mx-auto flex w-full max-w-6xl flex-col gap-6 px-4 py-6 sm:px-6">
        <div className="max-w-3xl">
          <h1 className="text-2xl font-bold tracking-tight">Brand policies</h1>
          <p className="mt-1 text-[0.9375rem] leading-relaxed text-desk-muted">
            What the bot may do on its own for each brand&apos;s customers. A
            brand can only narrow it: what you leave out goes to the desk. These
            hold for every brand and cannot be changed here:
          </p>
          <ul className="mt-2 grid gap-1 sm:grid-cols-2">
            {ALWAYS.map((rule) => (
              <li
                key={rule}
                className="flex items-start gap-2 text-[0.9375rem] leading-snug"
              >
                <Check
                  aria-hidden
                  className="mt-0.5 size-4 shrink-0 text-desk-ink"
                />
                {rule}
              </li>
            ))}
          </ul>
        </div>
        <Suspense fallback={<div aria-hidden className="h-96" />}>
          <Policies />
        </Suspense>
      </div>
    </div>
  );
}
