/**
 * Synthetic payloads for the ops tests, shaped like backend/app/schemas/ops.py.
 * Nobody here is a real customer. Imported by tests only.
 */

export const SUMMARY = {
  conversation_id: "3f1c2a7e-9b4d-4e8a-a1c2-5d6e7f8091a2",
  awb: "AWBTEST00000001",
  brand: "Test Brand",
  customer_name: "Test Customer",
  city: "Pune",
  reason_code: "CUSTOMER_NOT_REACHABLE",
  attempt_no: 1,
  case_status: "handed_off",
  outcome: null,
  handler: "desk",
  desk_user: null,
  language: "hi",
  last_message_at: "2026-12-24T05:12:00Z",
};

export const PAGE = {
  items: [SUMMARY],
  next_cursor: null,
  counts: { queue: 1, mine: 0, bot: 4, closed: 2, all: 7 },
};

export const DETAIL = {
  ...SUMMARY,
  courier_remark: "Phone switched off, no answer at door",
  attempted_at: "2026-12-24T04:00:00Z",
  payment_mode: "COD",
  cod_amount_inr: 899,
  stage: "open",
  customer_opted_out: false,
  llm_calls: 1,
  chat_url: "http://localhost:3000/chat#b2NjdXBpZWQtYnktYS1zaWduZWQtY2hhdC1saW5rLTA",
  chat_link_expires_at: "2026-12-31T04:00:00Z",
  messages: [
    { id: 1, sender: "bot", body: "Namaste", sent_at: "2026-12-24T04:30:00Z", author: null },
    { id: 2, sender: "customer", body: "Kal aana", sent_at: "2026-12-24T04:31:00Z", author: null },
    {
      id: 3,
      sender: "system",
      body: "The customer did not reply: handed to the ops desk.",
      sent_at: "2026-12-24T05:12:00Z",
      author: null,
    },
  ],
  timeline: [
    { kind: "ndr_received", occurred_at: "2026-12-24T04:20:00Z", actor: null, detail: {} },
    { kind: "contacted", occurred_at: "2026-12-24T04:30:00Z", actor: null, detail: {} },
    {
      kind: "intent_understood",
      occurred_at: "2026-12-24T04:31:00Z",
      actor: null,
      detail: { intent: "reschedule", source: "rules" },
    },
    {
      kind: "details_collected",
      occurred_at: "2026-12-24T04:31:00Z",
      actor: null,
      detail: { action: "reattempt", parts: ["date"] },
    },
    { kind: "reminder_sent", occurred_at: "2026-12-24T04:45:00Z", actor: null, detail: {} },
    { kind: "escalated", occurred_at: "2026-12-24T05:12:00Z", actor: null, detail: { reason: "no_reply" } },
  ],
};

export const METRICS = {
  cases: 10,
  by_status: { pending: 2, in_progress: 3, handed_off: 1, closed: 4 },
  by_outcome: {
    reattempt_booked: 2,
    address_updated: 1,
    prepaid_switched: 0,
    rto_requested: 1,
    opted_out: 0,
    ended_politely: 0,
    suppressed: 0,
    closed_by_desk: 0,
  },
  rescued: 3,
  llm_calls: 6,
  llm_input_tokens: 12000,
  llm_output_tokens: 3000,
  llm_cost_inr: "0.24",
  cost_per_rescue_inr: "0.08",
  median_minutes_to_rescue: 42.5,
  contacted: 8,
  resolved: 4,
  escalated: 2,
  rto_confirmed: 1,
  rescued_share_of_contacted: 0.375,
  rescued_share_of_cases: 0.3,
  median_minutes_to_resolve: 95,
  median_minutes_to_first_contact: 12,
};

/** A brand's policy as GET /api/v1/ops/brand-policies lists it: synthetic. */
export const BRAND_POLICY = {
  brand: "Test Brand",
  tone: "formal",
  allowed_actions: ["reattempt", "rto"],
  languages: ["en", "hi"],
  hand_off_after_unclear: 1,
  configured: true,
  updated_at: "2026-12-26T10:00:00Z",
};

export const DEFAULT_BRAND_POLICY = {
  brand: "Other Brand",
  tone: "friendly",
  allowed_actions: ["address_update", "prepaid_switch", "reattempt", "rto"],
  languages: ["en", "hi", "hinglish", "ta"],
  hand_off_after_unclear: 2,
  configured: false,
  updated_at: null,
};
