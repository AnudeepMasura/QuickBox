# docs/

Long-lived project documentation. Phase status and decisions live in
[`../PROGRESS.md`](../PROGRESS.md).

| Doc | Contents |
|---|---|
| [discovery.md](discovery.md) | Two-page discovery summary: stakeholders, today's manual workflow, problems, targets vs observed results, scope, risks, architecture trade-offs |
| [01-requirements.md](01-requirements.md) | Requirements catalogue (R-xx, N-xx) with source citations and success metrics |
| [02-pilot-data.md](02-pilot-data.md) | Pilot dataset profile: schemas, distributions, gold-label semantics (aggregates only, no PII) |
| [03-tms-api.md](03-tms-api.md) | TMS sandbox API: documented vs observed vs unverified, verbatim docs, design consequences |
| [04-open-questions-and-risks.md](04-open-questions-and-risks.md) | Questions for the user, working assumptions, risk register, plan adjustments |
| [05-data-model.md](05-data-model.md) | Database tables, the rules the database enforces, PII policy, schema design decisions |
| [06-ai-agent.md](06-ai-agent.md) | Understanding agent: rules (incl. the Phase 12 request rules), address parser, redaction, LLM contract, scores on the pilot pack |
| [07-conversation-workflows.md](07-conversation-workflows.md) | Conversation flow: stages, policy rules, exactly-once writes, who may be messaged, the one send path |
| [08-security.md](08-security.md) | Threat model, ops sign-in, controls and where they are tested, accepted risks |
| [09-customer-chat.md](09-customer-chat.md) | Customer chat: the signed link, chat API, the page and its route handlers, limits |
| [10-ops-dashboard.md](10-ops-dashboard.md) | Ops desk and numbers: the list, takeover/reply/close, abuse review, audit notes, metrics definitions, the API, cookie sessions |
| [11-evaluation-harness.md](11-evaluation-harness.md) | Evaluation harness: replaying the 300 gold conversations through the real pipeline, the checks, LLM modes, observed results, the frozen held-out set (Phase 12), limitations |
| [12-deployment.md](12-deployment.md) | Deployment runbook: what runs and what is public, settings, first deploy, reverse proxy, connection budget, backups, operations, checks before going live |
| [13-evaluator-api.md](13-evaluator-api.md) | Evaluator API (Phase 15, the challenge's contract): the two routes, turning it on, how a conversation runs, tenant keys, errors, budget, security, tests, live check, limits |

Rule for everything in this folder: **no customer PII** (names, phones, addresses).
Use aggregates, field shapes, or obviously synthetic examples.
