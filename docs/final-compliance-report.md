# Final compliance report (Phase 22)

**Date:** 2026-12-27. **Verdict: not complete.** Every mandatory feature (M1 to M6) and both
good-to-haves are built and tested, but the deployment is not live, the live Gemini run has
not happened and voice was not built. Each item below says what was observed on the build
machine, never more. Commands and raw counts: [PROGRESS.md](../PROGRESS.md).

## Requirements

| Requirement | Status | Source | Tests performed | Observed result | Limitations |
|---|---|---|---|---|---|
| **M1** Discovery note | Done | `docs/discovery.md`, `docs/01-requirements.md` | Review only | Two pages: stakeholders, workflow, targets vs observed, scope, risks | Written by the builder, not validated with Dellivery staff |
| **M2** Reliable TMS integration | Done | `app/integrations/tms/`, `app/services/tms_writes.py`, `app/core/locks.py` | `test_tms_client.py` (34), `test_tms_idempotency.py`, `test_tms_write_guards.py`, `integration/test_tms_writes.py` (26), `test_tms_rate_limiter.py`; opt-in `test_tms_live.py` | Retries on 5xx, shared Redis rate limit under 30/window, same idempotency key on every retry, our own guards against double-booking; live sandbox smoke passed in earlier phases | Live sandbox not re-run in Phase 22 |
| **M3** Multilingual conversation agent | Done (rules + LLM path) | `app/nlu/`, `app/agents/understanding.py`, `app/workflows/policy.py`, `replies.py` | `test_understanding.py`, `test_nlu_*.py`, `test_workflow_*.py`, `integration/test_conversation_service.py`; replays | Rules only: pack **300/300**, held-out v1 **62/62**, v2 **40/45** (first run 37/45). Oracle upper bound: 300/300, 62/62, v2 43/45 | **No real LLM measured** (no Gemini key); Hindi/Tamil test lines have no native review |
| **M4** Write-back and shipment timeline | Done | `app/services/tms_writes.py`, `app/repositories/case_events.py`, desk timeline | `integration/test_case_timeline.py`, `test_case_events.py`, browser test "Case history" | Every change writes its event in the same transaction; 18 event kinds, closed values only | — |
| **M5** Ops console and human takeover | Done | `app/services/desk.py`, `app/api/v1/ops.py`, `frontend/src/app/(desk)` | `integration/test_desk.py`, `test_ops_api.py`, `test_desk_send_path.py`, Vitest, browser tests | Queue tabs, AWB search, filters, take over, reply, close; the bot stops on takeover | — |
| **M6** Safety, privacy, opt-out | Done | `app/security/redaction.py`, `promises.py`, `pii.py`, `bot_messages.py`, `nlu/opt_out.py`, `services/retention.py` | `test_redaction.py` (36 + floods), `test_promises.py`, `test_pii.py`, `integration/test_retention.py`, `test_log_redaction.py`, `test_route_guards.py`; `evals.rules` | Opt-out recall 15/15, no false alarm 484/484; redaction no leak 121/121; `privacy/llm` 100 % in every replay; STOP never messaged again | — |
| **G1** Evaluation harness, cost per rescue | Done | `backend/evals/`, `app/services/ops_metrics.py`, `/metrics` | `test_eval_*.py`, `integration/test_eval_replay.py`, `test_ops_metrics.py` | Replays print calls, tokens and INR cost; metrics page shows cost per rescue vs ₹10 | Cost shows "unknown" until LLM prices are set; no live LLM cost measured |
| **G2** Per-brand configuration | Done (Phase 20) | `app/workflows/brand_policy.py`, `services/brand_policies.py`, `/brands` | `test_brand_policy.py`, `integration/test_brand_policies.py`, conversation/outreach/no-reply/API tests, Vitest | Tone, allowed actions, languages, hand-off per brand; global safety not settable (DB CHECKs) | — |
| Bonus: outbound voice | **Not built** | — | — | — | No provider, credentials or approval; nothing simulated |
| Bonus: pincode serviceability | Done | `TmsClient` `GET /v1/pincodes/{pin}`, policy | 8 integration tests (`test_conversation_service.py`) | Checked before every address write; at most 3 checks per conversation | — |
| Bonus: Hindi and Tamil script | Done | `app/workflows/replies.py` | `test_each_language_is_written_in_its_own_script` | Devanagari and Tamil script replies; Hinglish in Roman | No native-speaker review |
| Exact evaluator endpoints | Done | `app/api/evaluator.py` | `integration/test_evaluator_api.py` (29 tests, 35 cases) | 35/35 on 3 reruns in Phase 22 | Off by default; refused in production |
| Evaluator's own sandbox key | Done | `app/security/tenant_keys.py`, `services/eval_tenants.py` | same file + `test_eval_tenants.py` | Each tenant's key sealed (AES-256-GCM) and used for all its TMS calls, never the feed's | — |
| Idempotency under lost responses | Done | `tms_writes.py`, `derive_idempotency_key()` | `test_a_retry_after_a_lost_answer_resends_the_same_key_and_succeeds`, `test_a_failed_write_is_retried_with_the_same_key_until_it_lands` | One write per decision; zero duplicate writes in every replay | — |
| Automated tests | Done | `backend/tests`, `frontend/src/**/*.test.ts`, `frontend/e2e` | Full suites | Backend **2267 passed, 4 skipped, 1 flake**; Vitest **446 passed** | Flake explained below |
| Database migrations | Done | `backend/migrations/versions` (0001 to 0010) | `integration/test_migrations.py`, `alembic check` | Up/down tested; models and migrations agree | — |
| Deployment | **Blocked** | `docs/12-deployment.md` (plan, section 10) | — | Nothing deployed | Needs the owner's Railway/Vercel accounts and approval; Docker images never built |
| Public GitHub repository | Done | https://github.com/AnudeepMasura/QuickBox | `check-sensitive-files.sh` before the push | Phases 0 to 22 pushed to `main` on 2026-12-27 (with the owner's approval) | — |
| Documentation | Done | `README.md`, `ARCHITECTURE.md`, `docs/01` to `docs/13`, this report | Review | — | — |
| No secrets or customer data | Done | `.gitignore`, `scripts/check-sensitive-files.sh` | Guard on every commit; leak scan (pack values) and secret scan of each phase diff | 0 sensitive files tracked; 0 leaks | — |

## Tests

| Kind | Result |
|---|---|
| Backend unit + integration | 2267 passed, 4 skipped (opt-in live), 1 failed: `test_two_evaluators_at_once_each_use_only_their_own_tenant`. All its assertions passed; Windows' asyncio proactor raised `ConnectionResetError` (WinError 10054) while closing a socket WSL's localhost relay had reset. Passed 35/35 on 3 reruns. Environment flake, not suppressed |
| TMS failure injection | in the suite: 5xx retries, 429 waits, lost answers, refusals, unknown shapes |
| Multilingual conversations | in the suite and the replays (EN, HI, Hinglish, TA) |
| Security | route guards, body limit, security headers, CSP, redaction, PII, log redaction: in the suite |
| Evaluator contract | 35/35 |
| Frontend unit, typecheck, lint | 446 passed; clean; clean |
| Production build, browser tests | `npm run build` passed; `npm run e2e` **10/10** in Chrome against the standalone server and the real API (sign-in, desk takeover and reply, metrics and brand policies per role, customer chat read-back, security headers, no console error or CSP violation) |
| Docker | **Not run** (no Docker on this machine) |
| Live deployment smoke | **Not run** (nothing deployed) |
| Live Gemini | **Not run** (no key) |

## Demonstration walkthrough (10 steps)

Setup: backend, frontend and worker running natively (README, "Quick start: native");
`uv run python -m app.cli.demo_data create` for synthetic cases.

1. **NDR detection.** The worker polls the TMS sandbox feed; a new failed delivery becomes a
   case (one per NDR, DB-enforced) and gets an opener in the customer's language.
2. **Multilingual conversation.** Open a chat link (`app.cli.chat_link --awb <AWB>`); write
   "kal shaam ko bhej do" or "நாளை மாலை அனுப்புங்கள்": the reply comes back in the same language and script.
3. **Confirmation.** The bot reads the change back ("Thursday 24 December, evening") and
   waits; nothing is written before an explicit yes.
4. **Verified write-back.** On a sandbox shipment, "yes" books the re-attempt; the timeline
   shows "TMS updated: re-attempt" and whether the TMS answer shows the change.
5. **Lost-response recovery.** Show `test_a_retry_after_a_lost_answer_resends_the_same_key_and_succeeds`:
   the retry sends the same Idempotency-Key, and the TMS applies it once. No duplicate booking.
6. **Address and pincode.** Give a house number, landmark and pincode; a 5-digit pincode is
   refused at once, a full one is checked with `GET /v1/pincodes/{pin}` before the read-back.
7. **Human takeover.** Sign in as desk, open the conversation, "Take over", reply: the bot
   goes silent and the customer sees the desk's reply.
8. **STOP.** Type STOP: one confirmation, the TMS opt-out, our own list; no message after it,
   even from the desk.
9. **Timeline.** "Case history" on the conversation: every step, closed values only, no PII.
10. **Metrics and evaluation.** `/metrics` as ops head (rescued, cost per rescue vs ₹10,
    funnel, times vs targets); `/brands` for brand policies; `uv run python -m evals.replay
    --heldout-v2` for the measured results.

## Answers for the judges

**What if the bot reschedules to the wrong day?** It cannot book without reading the day
back and getting a yes typed after the read-back. A message naming two days books neither
(found by held-out v2, fixed). The window (today to +3 days IST, never Sunday) is checked in
code, not by the LLM, which only fills a schema and never decides a write. If a wrong booking
still happens, the customer's correction starts a new read-back, the desk sees every step on
the timeline, and our guard refuses a second live re-attempt on the same case.

**Main engineering trade-offs.** Rules first, LLM second (cheap, testable, works with no
key; costs coverage on unusual phrasing). Fail closed on addresses (a message with an address
never reaches the LLM; costs some desk hand-offs). An outbox with deterministic idempotency
keys (exactly-once writes across crashes; costs a DB row per write). Web chat instead of
WhatsApp (in scope; swappable behind the same services). Brand policies only narrow the bot,
never weaken safety.

**First-week rollout metrics.** Rescued shipments and cost per rescue against ₹10; share of
contacted customers rescued; median time to first contact (target 30 min) and to close
(target 2 h); hand-off rate and reasons (`not_understood`, `brand_policy`, `write_refused`);
TMS write failures and retries; opt-out rate; zero duplicate re-attempts (alert on any);
LLM calls and tokens per conversation. Start with one brand and one city, review the desk
queue daily, widen when hand-offs stay low.
