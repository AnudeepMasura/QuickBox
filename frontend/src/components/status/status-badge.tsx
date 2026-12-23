import { CircleCheck, CircleX, TriangleAlert, type LucideIcon } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import type { StatusTone } from "@/lib/status-display";

const TONE_STYLES: Record<StatusTone, { className: string; Icon: LucideIcon }> = {
  ok: {
    className: "bg-emerald-500/15 text-emerald-700 dark:text-emerald-400",
    Icon: CircleCheck,
  },
  warn: {
    className: "bg-amber-500/15 text-amber-700 dark:text-amber-400",
    Icon: TriangleAlert,
  },
  error: { className: "bg-red-500/15 text-red-700 dark:text-red-400", Icon: CircleX },
};

// Colour is never the only signal: every badge also carries an icon and a word.
export function StatusBadge({ tone, label }: { tone: StatusTone; label: string }) {
  const { className, Icon } = TONE_STYLES[tone];
  return (
    <Badge variant="secondary" className={className}>
      <Icon aria-hidden data-icon="inline-start" />
      {label}
    </Badge>
  );
}
