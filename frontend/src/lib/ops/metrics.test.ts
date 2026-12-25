import { describe, expect, it } from "vitest";

import { METRICS } from "@/lib/ops/fixtures";
import { costMeter, outcomeRows, RESCUE_OUTCOMES, statusRows } from "@/lib/ops/metrics";
import { isOpsMetrics, type OpsMetrics } from "@/lib/ops/types";

function metrics(overrides: Partial<OpsMetrics> = {}): OpsMetrics {
  const base: unknown = METRICS;
  if (!isOpsMetrics(base)) throw new Error("the fixture must be valid metrics");
  return { ...base, ...overrides };
}

describe("RESCUE_OUTCOMES", () => {
  it("are the three writes that save a delivery, as the backend counts them", () => {
    expect([...RESCUE_OUTCOMES].sort()).toEqual(["address_updated", "prepaid_switched", "reattempt_booked"]);
  });
});

describe("outcomeRows", () => {
  const byOutcome = {
    reattempt_booked: 5,
    address_updated: 1,
    prepaid_switched: 2,
    rto_requested: 0,
    opted_out: 3,
    ended_politely: 0,
    suppressed: 1,
    closed_by_desk: 3,
  };

  it("splits rescues from the rest, each largest first", () => {
    const { rescued, other } = outcomeRows(metrics({ by_outcome: byOutcome }));

    expect(rescued.map((row) => row.outcome)).toEqual(["reattempt_booked", "prepaid_switched", "address_updated"]);
    // Ties keep the backend's order: opted_out before closed_by_desk.
    expect(other.map((row) => row.outcome)).toEqual([
      "opted_out",
      "closed_by_desk",
      "suppressed",
      "rto_requested",
      "ended_politely",
    ]);
  });

  it("gives each outcome its share of every closed case", () => {
    const { rescued } = outcomeRows(metrics({ by_outcome: byOutcome }));

    expect(rescued[0]).toMatchObject({ count: 5, share: 5 / 15, label: "Re-attempt booked" });
  });

  it("draws nothing when no case has closed yet", () => {
    const empty = Object.fromEntries(Object.keys(byOutcome).map((key) => [key, 0])) as typeof byOutcome;

    const { rescued, other } = outcomeRows(metrics({ by_outcome: empty }));

    expect([...rescued, ...other].every((row) => row.share === 0)).toBe(true);
  });
});

describe("statusRows", () => {
  it("keeps the order a case moves through", () => {
    const rows = statusRows(metrics({ cases: 10, by_status: { pending: 2, in_progress: 3, handed_off: 1, closed: 4 } }));

    expect(rows.map((row) => [row.status, row.count, row.share])).toEqual([
      ["pending", 2, 0.2],
      ["in_progress", 3, 0.3],
      ["handed_off", 1, 0.1],
      ["closed", 4, 0.4],
    ]);
  });

  it("draws nothing before the first case", () => {
    const rows = statusRows(metrics({ cases: 0, by_status: { pending: 0, in_progress: 0, handed_off: 0, closed: 0 } }));

    expect(rows.every((row) => row.share === 0)).toBe(true);
  });
});

describe("costMeter", () => {
  it.each([
    ["4.20", { position: 0.28, over: false }],
    // "More than ten rupees" is when finance asks: exactly ten is still fine.
    ["10.00", { position: 10 / 15, over: false }],
    ["10.01", { position: 10.01 / 15, over: true }],
    ["22.00", { position: 1, over: true }],
  ])("places %s on the ruler", (value, meter) => {
    const result = costMeter(value);

    expect(result.over).toBe(meter.over);
    expect(result.position).toBeCloseTo(meter.position);
  });
});
