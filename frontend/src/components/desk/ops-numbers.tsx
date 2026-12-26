import { Check, TriangleAlert } from "lucide-react";
import type { ReactNode } from "react";

import {
  COST_RULER_MAX_INR,
  FINANCE_LINE_INR,
  formatClock,
  formatInr,
  formatMinutes,
} from "@/lib/ops/display";
import {
  costMeter,
  funnelRows,
  outcomeRows,
  statusRows,
  timeRows,
  type FunnelRow,
  type Row,
  type TimeRow,
} from "@/lib/ops/metrics";
import type { OpsMetrics } from "@/lib/ops/types";

const COUNT = new Intl.NumberFormat("en-IN");
const RULER_TICKS = [0, 5, FINANCE_LINE_INR, COST_RULER_MAX_INR];

function percent(fraction: number): string {
  return `${(fraction * 100).toFixed(2)}%`;
}

function Section({ title, children, className = "" }: { title: string; children: ReactNode; className?: string }) {
  return (
    <section aria-label={title} className={`border-t border-desk-rule pt-4 ${className}`}>
      <h2 className="text-base font-semibold">{title}</h2>
      {children}
    </section>
  );
}

/** One row per part: name, a thin bar against the whole, the count. The table is the table view. */
function MeterRows({ rows, tone }: { rows: Row[]; tone: "lead" | "context" }) {
  return rows.map((row) => (
    <tr key={row.label} className="border-b border-desk-rule/60 last:border-b-0">
      <th scope="row" className="py-1.5 pr-4 text-left text-[0.9375rem] font-normal whitespace-nowrap">
        {row.label}
      </th>
      <td className="w-full py-1.5" aria-hidden>
        <div className="h-2 w-full">
          {row.share > 0 ? (
            <div
              // At least 2px: one case in thousands still shows it is not zero.
              className={`h-2 min-w-0.5 rounded-r ${tone === "lead" ? "bg-desk-ink" : "bg-desk-muted/55"}`}
              style={{ width: percent(row.share) }}
            />
          ) : null}
        </div>
      </td>
      <td className="py-1.5 pl-3 text-right text-[0.9375rem] tabular-nums">{COUNT.format(row.count)}</td>
    </tr>
  ));
}

/** Each step beside the number it is a share of: no rate without its denominator. */
function Funnel({ rows }: { rows: FunnelRow[] }) {
  return (
    <table className="mt-2 w-full text-[0.9375rem]">
      <caption className="sr-only">From NDR to outcome, each share naming what it is a share of</caption>
      <thead className="sr-only">
        <tr>
          <th scope="col">Step</th>
          <th scope="col">Count</th>
          <th scope="col">Share</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => (
          <tr key={row.label} className="border-b border-desk-rule/60 align-baseline last:border-b-0">
            <th scope="row" className="py-1.5 pr-4 text-left font-normal">
              {row.label}
              {row.note ? <span className="block text-sm text-desk-muted">{row.note}</span> : null}
            </th>
            <td className="py-1.5 pr-4 text-right font-semibold tabular-nums">
              {row.count === null ? <span className="sr-only">Not available</span> : COUNT.format(row.count)}
            </td>
            <td className="py-1.5 text-sm text-desk-muted">{row.rate}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Verdict({ met }: { met: boolean | null }) {
  if (met === null) return null;
  // An icon and a word, never colour alone.
  return met ? (
    <span className="inline-flex items-center gap-1 text-desk-ink">
      <Check aria-hidden className="size-4" />
      Met
    </span>
  ) : (
    <span className="inline-flex items-center gap-1 font-medium text-desk-alert">
      <TriangleAlert aria-hidden className="size-4" />
      Missed
    </span>
  );
}

/** Medians, each beside the pilot's target where it set one. */
function Times({ rows }: { rows: TimeRow[] }) {
  return (
    <table className="mt-2 w-full text-[0.9375rem]">
      <caption className="sr-only">Median times from the failed attempt, with the pilot&apos;s targets</caption>
      <tbody>
        {rows.map((row) => (
          <tr key={row.label} className="border-b border-desk-rule/60 align-baseline last:border-b-0">
            <th scope="row" className="py-1.5 pr-4 text-left font-normal">
              {row.label}
              {row.target ? <span className="block text-sm text-desk-muted">{row.target}</span> : null}
            </th>
            <td className="py-1.5 pr-4 text-right font-semibold whitespace-nowrap tabular-nums">
              {row.minutes === null ? (
                <span className="font-normal text-desk-muted">Nothing yet</span>
              ) : (
                formatMinutes(row.minutes)
              )}
            </td>
            <td className="py-1.5 text-sm whitespace-nowrap">
              <Verdict met={row.met} />
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function CostRuler({ metrics }: { metrics: OpsMetrics }) {
  const perRescue = metrics.cost_per_rescue_inr;
  if (metrics.llm_cost_inr === null) {
    return (
      <p className="mt-2 max-w-prose text-[0.9375rem] leading-relaxed text-desk-muted">
        Not known yet: the backend has no LLM prices. Set LLM_INR_PER_MILLION_INPUT_TOKENS and
        LLM_INR_PER_MILLION_OUTPUT_TOKENS to the rates on your bill.
      </p>
    );
  }
  if (perRescue === null) {
    return (
      <p className="mt-2 text-[0.9375rem] leading-relaxed text-desk-muted">
        No rescues yet, so no cost per rescue. AI cost so far: {formatInr(metrics.llm_cost_inr)}.
      </p>
    );
  }
  const meter = costMeter(perRescue);
  const line = FINANCE_LINE_INR / COST_RULER_MAX_INR;
  return (
    <>
      <p className="mt-1 flex flex-wrap items-baseline gap-x-3">
        <span className="text-5xl font-semibold tracking-tight">{formatInr(perRescue)}</span>
        {meter.over ? (
          <span className="flex items-center gap-1.5 text-[0.9375rem] font-medium text-desk-alert">
            <TriangleAlert aria-hidden className="size-4" />
            Above the ₹{FINANCE_LINE_INR} finance line
          </span>
        ) : (
          <span className="text-[0.9375rem] text-desk-muted">Within the ₹{FINANCE_LINE_INR} finance line</span>
        )}
      </p>
      <div aria-hidden className="relative mt-5 mb-9">
        <div className="h-3 w-full rounded bg-desk-ink/10">
          <div
            className={`h-3 rounded ${meter.over ? "bg-desk-alert" : "bg-desk-ink"}`}
            style={{ width: percent(meter.position) }}
          />
        </div>
        <div
          className="absolute -top-2 -bottom-2 border-l-[1.5px] border-dashed border-desk-muted"
          style={{ left: percent(line) }}
        />
        {RULER_TICKS.map((tick, index) => (
          <span
            key={tick}
            // The end labels sit inside the ruler; the others centre on their mark.
            className={`absolute top-5 text-sm whitespace-nowrap tabular-nums ${
              index === 0 ? "" : index === RULER_TICKS.length - 1 ? "-translate-x-full" : "-translate-x-1/2"
            } ${tick === FINANCE_LINE_INR ? "font-medium text-desk-ink" : "text-desk-muted"}`}
            style={{ left: percent(tick / COST_RULER_MAX_INR) }}
          >
            ₹{tick}
            {tick === FINANCE_LINE_INR ? " finance line" : ""}
          </span>
        ))}
      </div>
      <p className="text-sm text-desk-muted">
        {formatInr(metrics.llm_cost_inr)} of AI calls for {COUNT.format(metrics.rescued)}{" "}
        {metrics.rescued === 1 ? "rescue" : "rescues"}. The ruler stops at ₹{COST_RULER_MAX_INR}.
      </p>
    </>
  );
}

export function OpsNumbers({ metrics, asOf }: { metrics: OpsMetrics; asOf: Date }) {
  const outcomes = outcomeRows(metrics);
  return (
    <div className="mx-auto flex w-full max-w-5xl flex-col gap-6 px-4 py-6 sm:px-6">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4">
        <h1 className="text-2xl font-bold tracking-tight">Numbers</h1>
        <p className="text-sm text-desk-muted">
          As of {formatClock(asOf.toISOString())} India time. Updates every minute.
        </p>
      </div>

      <div className="grid gap-x-10 gap-y-6 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
        <Section title="Rescued shipments">
          <p className="mt-1 text-6xl font-semibold tracking-tight">{COUNT.format(metrics.rescued)}</p>
          <p className="mt-1 text-[0.9375rem] leading-relaxed text-desk-muted">
            of {COUNT.format(metrics.cases)} {metrics.cases === 1 ? "case" : "cases"}. A rescue is a re-attempt
            booked, an address updated or a switch to prepaid.
          </p>
        </Section>
        <Section title="Cost per rescued shipment">
          <CostRuler metrics={metrics} />
        </Section>
      </div>

      <div className="grid gap-x-10 gap-y-6 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <Section title="From NDR to outcome">
          <Funnel rows={funnelRows(metrics)} />
        </Section>
        <Section title="Time to act">
          <Times rows={timeRows(metrics)} />
          <p className="mt-2 text-sm leading-relaxed text-desk-muted">
            Medians, timed from the failed attempt: an NDR that reaches RescueFlow late brings its wait
            with it.
          </p>
        </Section>
      </div>

      <div className="grid gap-x-10 gap-y-6 lg:grid-cols-2">
        <Section title="How closed cases ended">
          <table className="mt-2 w-full">
            <caption className="sr-only">Closed cases by outcome, rescues first</caption>
            <tbody>
              <tr>
                <th colSpan={3} scope="rowgroup" className="pt-1 pb-0.5 text-left text-sm font-medium text-desk-muted">
                  Rescued
                </th>
              </tr>
              <MeterRows rows={outcomes.rescued} tone="lead" />
              <tr>
                <th colSpan={3} scope="rowgroup" className="pt-3 pb-0.5 text-left text-sm font-medium text-desk-muted">
                  Not rescued
                </th>
              </tr>
              <MeterRows rows={outcomes.other} tone="context" />
            </tbody>
          </table>
        </Section>
        <div className="flex flex-col gap-6">
          <Section title="Where every case is now">
            <table className="mt-2 w-full">
              <caption className="sr-only">Cases by status</caption>
              <tbody>
                <MeterRows rows={statusRows(metrics)} tone="lead" />
              </tbody>
            </table>
          </Section>
          <Section title="AI usage">
            <table className="mt-2 w-full text-[0.9375rem]">
              <caption className="sr-only">AI calls, tokens and cost</caption>
              <tbody className="[&_td]:py-1.5 [&_td]:text-right [&_td]:tabular-nums [&_th]:py-1.5 [&_th]:pr-3 [&_th]:text-left [&_th]:font-normal [&_tr]:border-b [&_tr]:border-desk-rule/60 [&_tr:last-child]:border-b-0">
                <tr>
                  <th scope="row">Calls to the model</th>
                  <td>{COUNT.format(metrics.llm_calls)}</td>
                </tr>
                <tr>
                  <th scope="row">Tokens in</th>
                  <td>{COUNT.format(metrics.llm_input_tokens)}</td>
                </tr>
                <tr>
                  <th scope="row">Tokens out, thinking included</th>
                  <td>{COUNT.format(metrics.llm_output_tokens)}</td>
                </tr>
                <tr>
                  <th scope="row">Cost</th>
                  <td>{metrics.llm_cost_inr === null ? "Prices not set" : formatInr(metrics.llm_cost_inr)}</td>
                </tr>
              </tbody>
            </table>
          </Section>
        </div>
      </div>
    </div>
  );
}
