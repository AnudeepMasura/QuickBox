"use client";

import { Check, Copy } from "lucide-react";
import { useEffect, useState } from "react";

const COPIED_FOR_MS = 2500;

/**
 * Copies the customer's chat link for the desk to send them. The link is a password
 * for one conversation: it goes to the clipboard, never onto the screen.
 */
export function CopyLinkButton({ url, expires }: { url: string; expires: string }) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");

  useEffect(() => {
    if (state !== "copied") return;
    const timer = window.setTimeout(() => setState("idle"), COPIED_FOR_MS);
    return () => window.clearTimeout(timer);
  }, [state]);

  async function copy() {
    try {
      await navigator.clipboard.writeText(url);
      setState("copied");
    } catch {
      // No clipboard permission, or not a secure context.
      setState("failed");
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
      <button
        type="button"
        onClick={copy}
        className="flex items-center gap-1.5 rounded-md border border-desk-rule px-2.5 py-1 text-sm font-medium hover:border-desk-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-desk-ink"
      >
        {state === "copied" ? <Check aria-hidden className="size-4" /> : <Copy aria-hidden className="size-4" />}
        {state === "copied" ? "Copied" : "Copy chat link"}
      </button>
      <span className="text-sm text-desk-muted" aria-live="polite">
        {state === "failed" ? "The browser did not allow copying." : `Works until ${expires}`}
      </span>
    </div>
  );
}
