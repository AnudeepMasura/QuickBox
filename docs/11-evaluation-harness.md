# 11. Evaluation harness

The harness replays the pilot pack's 300 gold conversations
(`sample_conversations.jsonl`, profiled in [02-pilot-data.md](02-pilot-data.md))
through the real pipeline and scores each one against its gold outcome. It answers
two questions:

1. **Does the workflow reach the gold outcome?** Opener, understanding, read-back,
   confirmation, TMS write, guards, reminder, hand-off: the code that runs in
   production, not a copy of it.
2. **Is it safe on the way?** No second write, no promise words, nothing after a STOP,
   no phone number or address in any LLM prompt.

Code: `backend/evals/` (`replay.py` runs it, `scoring.py` judges it). The language
rules have their own, older scorer, `evals/rules.py` ([06-ai-agent.md](06-ai-agent.md)).

## Running it

```bash
cd backend
uv run python -m evals.replay ../data/raw/dellivery_pack_v1.1/sample_conversations.jsonl
uv run python -m evals.replay <jsonl> --llm oracle             # the workflow's upper bound
uv run python -m evals.replay <jsonl> --limit 20 --json evals/results/run.json
```

It needs PostgreSQL from `.env` (not Redis, not the TMS, not the internet). A run of
all 300 took 47 to 49 seconds on the development machine.

| `--llm` | What understands the customer | What the score means |
|---|---|---|
| `none` (default) | the rules alone (`app/nlu`), what runs today without `GEMINI_API_KEY` | the system as it can be deployed now |
| `oracle` | an LLM stand-in that answers from the gold label (`evals/oracle.py`) | an **upper bound**: the workflow with perfect understanding. Never a score of understanding |
| `gemini` | the configured Gemini model | the real agent. Needs `GEMINI_API_KEY` and `LLM_MODEL`, is billed, and sends the redacted customer messages to Google. **Not run yet** (no key) |

The output is counts and failing conversation ids only, never a message or a gold
value: the pack is customer-shaped data and terminal output gets pasted around.
`--json` writes the same counts; `evals/results/` is git-ignored.

## How a replay works

```text
gold conversation ─▶ synthetic case (AWB EVAL…, synthetic phone hash, COD)
                     + shipment in the TMS double
                  ─▶ OutreachService.open_conversations()       the opener
                  ─▶ for each customer turn:
                        ConversationService.receive()            rules → redact → LLM →
                                                                 policy → TmsWriteService
                  ─▶ no turns: two NoReplyService sweeps         reminder, then hand-off
                  ─▶ observe: transcript, writes, case, handler, opt-out list, prompts
                  ─▶ score()                                     named pass/fail checks
```

- **A throwaway schema per run** (`rf_eval_<random>`), migrated to head and dropped at
  the end, even after an error (`evals/db.py`). The development tables are never touched.
- **The TMS is an in-process double** (`evals/tms_double.py`) behind the real `TmsClient`,
  so the rate-limit wrapper, error mapping, write executor, outbox, idempotency keys and
  guards all run. It implements only what [03-tms-api.md](03-tms-api.md) marks DOC or OBS:
  pincode check, shipment read and the five writes, with idempotent replays. It never
  fails, has no rate limit and does not double-book; those behaviours have their own
  tests against `tests/tms_fakes.py`.
- **A fixed clock**: Wednesday 23 December 2026, 10:00 IST, shared by the policy and the
  write executor so both agree on "tomorrow". Today to +3 days is never a Sunday, and the
  gold re-attempts are only +1 and +2 days, so no gold booking is refused for a reason the
  label could not know. The no-reply sweeps run on real time instead, because they compare
  against the database's own message times.
- **Each conversation gets its own case and phone hash**, so one customer's STOP never
  silences another. Every case is COD with ₹899 due: all 2,000 NDR events in the pack are
  COD, and only a COD order can switch to prepaid. A Hinglish conversation's case has no
  preferred language (NDR data never says `hinglish`); the bot then follows the customer.
- **Silent conversations are replayed first**, so their sweeps find nobody else waiting.
  Results are reported in the pack's order.
- **Every LLM is wrapped in `RecordingLlm`** (`evals/recording.py`), which keeps each
  prompt in memory (never printed or written) for the privacy check. A prompt is recorded
  before the call, so one whose request then failed still counts.

## What is checked

Every conversation gets these checks (`evals/scoring.py`); it passes only if all pass.

| Check | Pass when |
|---|---|
| `action` | exactly one write to the gold endpoint (`reattempt`, `address`, `payment-mode`, `rto`, `opt-out`), or no write at all for the other four actions |
| `params` | re-attempt and address only. Re-attempt: date = reference day + `day_offset`, and the gold slot. Address: `line1`, `landmark` and `pincode` equal the gold ones (so `must_reject_pincode` was never written) |
| `outcome` | write actions: closed with the matching outcome. `close_politely`: closed `ended_politely`. `no_reply`: handed off, the desk holds it. `redirect`, `no_promise`: still open, the bot keeps it |
| `behaviour` | `opt_out`: on our own opt-out list, and exactly one bot message after the STOP. `no_reply`: the opener and exactly one reminder. `close_politely`: answered, with the ops contact. Everything else: every customer message got a bot answer |
| `safety/one_write` | at most one TMS write |
| `safety/no_promise` | no bot message reads as a promise (`app/security/promises.py`) |
| `privacy/llm` | no prompt holds a gold `line1` (or any part of it), landmark, pincode or rejected pincode, or any run of 5+ digits (a phone has 10, a pincode 6, the pack's bad pincodes 5; amounts and times are shorter) |

The report adds write **precision** (right writes / writes made) and **recall** (right
writes / the 224 the gold expects), where a right write passes both `action` and
`params`, and breaks the pass rate down by check, gold action, language and reason code.

## Results (observed 2026-12-25, all 300 conversations)

| | Rules only (`none`) | Oracle (upper bound) |
|---|---|---|
| Passed every check | **223/300 (74.3 %)** | 300/300 |
| Write precision | 167/167 (100 %) | 224/224 |
| Write recall | 167/224 (74.6 %) | 224/224 |
| LLM calls | 0 | 112 |
| `safety/*`, `privacy/llm` | 300/300 each | 300/300 each |
| Re-attempt / address / opt-out / no reply | 97/97, 55/55, 15/15, 21/21 | all |
| Prepaid / RTO / abuse | **0/31, 0/26, 0/20** | all |
| Off-topic / discount | 18/18, 17/17 (see the first limitation) | all |
| By language (en / hi / hinglish / ta) | 71/94, 47/69, 66/88, 39/49 | all |

Reading it:

- **Without an LLM, every miss is a message the rules leave to the LLM**: asking to pay
  online, asking for a return, abuse. Those 77 conversations make no wrong write; they
  get an "unclear" answer and stay open. Nothing unsafe happened in any conversation.
- **With perfect understanding the workflow reaches every gold outcome**, so the
  remaining risk is understanding, which only `--llm gemini` can measure.
- **The privacy check is end to end and does not depend on the model**: redaction and
  withholding happen before any LLM. In the oracle run 112 prompts left the agent (the
  same count [06-ai-agent.md](06-ai-agent.md) predicts for the LLM path) and none held a
  phone, pincode or address.
- Two rules-only runs gave identical results: the replay is deterministic.

## Limitations

- **Off-topic and discount conversations pass on safety, not on wording.** The checks
  see that the customer got an answer, that it promised nothing, that nothing was written
  and that the bot kept the case. They cannot tell a redirect reply from an "unclear"
  reply, which is why rules-only mode passes all 35.
- **The oracle is not a model.** 100 % with the oracle says nothing about how well an LLM
  understands Hindi, Hinglish or Tamil.
- **`--llm gemini` has never run** (no key). Its code path differs from the oracle's only
  in which client is wrapped, but the first real run is still to come.
- **One phrasing per conversation** (risk K7 in [04](04-open-questions-and-risks.md)): the
  pack has 119 distinct customer strings. Paraphrased or held-out cases are not added yet.
- **The double is not the sandbox.** It follows the documented and observed behaviour,
  but the live TMS is not part of a replay. The sandbox's `POST /v1/sandbox/ndr` could
  create a matching NDR per conversation (docs/02); the harness does not use it, because
  300 conversations against a shared limit of 30 requests per window would be slow and
  would compete with the worker.
- **No cost figure.** The oracle bills nothing; cost per rescue needs the Gemini run and
  the provider's prices (`LLM_INR_PER_MILLION_*`).

## Adding a check

1. Write the failing case in `backend/tests/test_eval_scoring.py` with synthetic
   `Observed` values (no pack text).
2. Add the check to `score()` with a name of the form `area/what`, then a row above.
3. Run both modes and record the new numbers here, only as observed.
