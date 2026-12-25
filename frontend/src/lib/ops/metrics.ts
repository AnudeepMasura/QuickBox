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
