/** The ops head's numbers, shaped for the page: rows to draw, and the cost against the line. */

import {
  costRulerPosition,
  COST_RULER_MAX_INR,
  FINANCE_LINE_INR,
  OUTCOME_LABELS,
  STATUS_LABELS,
} from "@/lib/ops/display";
import { CASE_OUTCOMES, CASE_STATUSES, type CaseOutcome, type CaseStatus, type OpsMetrics } from "@/lib/ops/types";

/** Same set as the backend's RESCUE_OUTCOMES (app/services/ops_metrics.py). */
export const RESCUE_OUTCOMES: readonly CaseOutcome[] = ["reattempt_booked", "address_updated", "prepaid_switched"];

export interface Row {
  label: string;
  count: number;
  /** Of the whole the bar is drawn against, from 0 to 1. */
  share: number;
}

export interface OutcomeRow extends Row {
  outcome: CaseOutcome;
}

export interface StatusRow extends Row {
  status: CaseStatus;
}

function share(count: number, whole: number): number {
  return whole === 0 ? 0 : count / whole;
}

/** Rescues and the rest, each largest first; ties keep the backend's order. */
export function outcomeRows(metrics: OpsMetrics): { rescued: OutcomeRow[]; other: OutcomeRow[] } {
  // Only closed cases have an outcome: this sum is every closed case.
  const closed = CASE_OUTCOMES.reduce((sum, outcome) => sum + metrics.by_outcome[outcome], 0);
  const rows = CASE_OUTCOMES.map((outcome) => ({
    outcome,
    label: OUTCOME_LABELS[outcome],
    count: metrics.by_outcome[outcome],
    share: share(metrics.by_outcome[outcome], closed),
  }));
  // Array.prototype.sort is stable: equal counts stay in CASE_OUTCOMES order.
  const largestFirst = (a: OutcomeRow, b: OutcomeRow) => b.count - a.count;
  return {
    rescued: rows.filter((row) => RESCUE_OUTCOMES.includes(row.outcome)).sort(largestFirst),
    other: rows.filter((row) => !RESCUE_OUTCOMES.includes(row.outcome)).sort(largestFirst),
  };
}

/** In the order a case moves through, so the list reads like the pipeline. */
export function statusRows(metrics: OpsMetrics): StatusRow[] {
  return CASE_STATUSES.map((status) => ({
    status,
    label: STATUS_LABELS[status],
    count: metrics.by_status[status],
    share: share(metrics.by_status[status], metrics.cases),
  }));
}

export interface CostMeter {
  position: number;
  /** Above the finance line: Ritu's "more than ten rupees". */
  over: boolean;
}

export function costMeter(costPerRescueInr: string): CostMeter {
  return {
    position: costRulerPosition(costPerRescueInr, COST_RULER_MAX_INR),
    over: Number(costPerRescueInr) > FINANCE_LINE_INR,
  };
}

// The pilot's targets (docs/discovery.md, success metrics): first contact within 30 min,
// median resolution under 2 h. Both are measured from the failed attempt.
export const FIRST_CONTACT_TARGET_MINUTES = 30;
export const RESOLVE_TARGET_MINUTES = 120;
const PERCENT = 100;
const MINUTES_PER_HOUR = 60;

export interface FunnelRow {
  label: string;
  /** null: not something this deploy can count. */
  count: number | null;
  /** Each rate names its denominator; null over nothing. */
  rate: string | null;
  note: string | null;
}

function percentText(share: number): string {
  const rounded = Math.round(share * PERCENT);
  // 3 of 2,006 is not "0%", and 2,005 of 2,006 is not "100%": rounding must not hide a case.
  if (rounded === 0 && share > 0) return "under 1%";
  if (rounded === PERCENT && share < 1) return `over ${PERCENT - 1}%`;
  return `${rounded}%`;
}

function percentOf(part: number | null, whole: string): string | null {
  return part === null ? null : `${percentText(part)} of ${whole}`;
}

function ratio(count: number, whole: number): number | null {
  return whole === 0 ? null : count / whole;
}

function joined(parts: (string | null)[]): string | null {
  const present = parts.filter((part) => part !== null);
  return present.length === 0 ? null : present.join(", ");
}

/** From NDR to outcome, each step against the number it is a share of. */
export function funnelRows(metrics: OpsMetrics): FunnelRow[] {
  const ndrs = "NDRs";
  const contacted = "customers contacted";
  return [
    { label: "NDRs received", count: metrics.cases, rate: null, note: null },
    {
      label: "Customers contacted",
      count: metrics.contacted,
      rate: percentOf(ratio(metrics.contacted, metrics.cases), ndrs),
      note: null,
    },
    {
      label: "Cases closed",
      count: metrics.resolved,
      rate: percentOf(ratio(metrics.resolved, metrics.cases), ndrs),
      note: null,
    },
    {
      label: "Rescued",
      count: metrics.rescued,
      rate: joined([
        percentOf(metrics.rescued_share_of_contacted, contacted),
        percentOf(metrics.rescued_share_of_cases, ndrs),
      ]),
      // The backend counts the write; whether the parcel then arrived is the TMS's to say.
      note: "A rescue written to the TMS, not a delivery",
    },
    {
      label: "Handed to a person",
      count: metrics.escalated,
      rate: percentOf(ratio(metrics.escalated, metrics.contacted), contacted),
      note: null,
    },
    {
      label: "Returns confirmed (RTO)",
      count: metrics.rto_confirmed,
      rate: percentOf(ratio(metrics.rto_confirmed, metrics.cases), ndrs),
      note: null,
    },
    {
      label: "Delivered after a rescue",
      count: null,
      rate: null,
      note: "Not available: the TMS sandbox reports no deliveries",
    },
  ];
}

export interface TimeRow {
  label: string;
  minutes: number | null;
  target: string | null;
  /** null: no target, or nothing measured yet. */
  met: boolean | null;
}

function against(minutes: number | null, isMet: (value: number) => boolean): boolean | null {
  return minutes === null ? null : isMet(minutes);
}

/** Medians from the failed attempt, each beside the pilot's target where it set one. */
export function timeRows(metrics: OpsMetrics): TimeRow[] {
  const firstContact = metrics.median_minutes_to_first_contact;
  const resolve = metrics.median_minutes_to_resolve;
  return [
    {
      label: "Failed attempt to first message",
      minutes: firstContact,
      target: `Target: within ${FIRST_CONTACT_TARGET_MINUTES} min`,
      met: against(firstContact, (value) => value <= FIRST_CONTACT_TARGET_MINUTES),
    },
    {
      label: "Failed attempt to case closed",
      minutes: resolve,
      target: `Target: under ${RESOLVE_TARGET_MINUTES / MINUTES_PER_HOUR} h`,
      met: against(resolve, (value) => value < RESOLVE_TARGET_MINUTES),
    },
    { label: "Failed attempt to rescue", minutes: metrics.median_minutes_to_rescue, target: null, met: null },
  ];
}
