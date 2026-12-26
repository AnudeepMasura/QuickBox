import { describe, expect, it } from "vitest";

import { METRICS } from "@/lib/ops/fixtures";
import { costMeter, funnelRows, outcomeRows, RESCUE_OUTCOMES, statusRows, timeRows } from "@/lib/ops/metrics";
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

describe("funnelRows (Phase 17)", () => {
  it("names every rate's denominator", () => {
    expect(funnelRows(metrics())).toEqual([
      { label: "NDRs received", count: 10, rate: null, note: null },
      { label: "Customers contacted", count: 8, rate: "80% of NDRs", note: null },
      { label: "Cases closed", count: 4, rate: "40% of NDRs", note: null },
      {
        label: "Rescued",
        count: 3,
        rate: "38% of customers contacted, 30% of NDRs",
        note: "A rescue written to the TMS, not a delivery",
      },
      { label: "Handed to a person", count: 2, rate: "25% of customers contacted", note: null },
      { label: "Returns confirmed (RTO)", count: 1, rate: "10% of NDRs", note: null },
      {
        label: "Delivered after a rescue",
        count: null,
        rate: null,
        note: "Not available: the TMS sandbox reports no deliveries",
      },
    ]);
  });

  it("shows no rate over nothing", () => {
    const empty = metrics({
      cases: 0,
      contacted: 0,
      resolved: 0,
      rescued: 0,
      escalated: 0,
      rto_confirmed: 0,
      rescued_share_of_contacted: null,
      rescued_share_of_cases: null,
    });

    expect(funnelRows(empty).map((row) => row.rate)).toEqual([null, null, null, null, null, null, null]);
  });
});

describe("funnel rates near the ends", () => {
  it("never rounds a few cases to 0% or nearly all to 100%", () => {
    const rows = funnelRows(
      metrics({
        cases: 2006,
        contacted: 2005,
        resolved: 3,
        rescued: 2,
        rescued_share_of_contacted: 2 / 2005,
        rescued_share_of_cases: 2 / 2006,
      }),
    );
    const rate = (label: string) => rows.find((row) => row.label === label)?.rate;

    expect(rate("Customers contacted")).toBe("over 99% of NDRs");
    expect(rate("Cases closed")).toBe("under 1% of NDRs");
    expect(rate("Rescued")).toBe("under 1% of customers contacted, under 1% of NDRs");
  });

  it("keeps 0% and 100% for none and all", () => {
    const rows = funnelRows(metrics({ cases: 4, contacted: 4, resolved: 0 }));

    expect(rows[1]?.rate).toBe("100% of NDRs");
    expect(rows[2]?.rate).toBe("0% of NDRs");
  });
});

describe("timeRows (Phase 17)", () => {
  it("compares each median with the pilot's target", () => {
    expect(timeRows(metrics())).toEqual([
      { label: "Failed attempt to first message", minutes: 12, target: "Target: within 30 min", met: true },
      { label: "Failed attempt to case closed", minutes: 95, target: "Target: under 2 h", met: true },
      { label: "Failed attempt to rescue", minutes: 42.5, target: null, met: null },
    ]);
  });

  it("says when a target is missed and when nothing is measured yet", () => {
    const rows = timeRows(
      metrics({ median_minutes_to_first_contact: 45, median_minutes_to_resolve: null, median_minutes_to_rescue: null }),
    );

    expect(rows.map((row) => [row.minutes, row.met])).toEqual([
      [45, false],
      [null, null],
      [null, null],
    ]);
  });
});
