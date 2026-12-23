# data/

Local-only data. **Nothing under `data/raw/`, `data/private/`, `data/processed/` or
`data/exports/` is ever committed.** `.gitignore` blocks it and
`scripts/check-sensitive-files.sh` (run in CI) fails if any of it is tracked.

| Path | Contents |
|---|---|
| `raw/dellivery_pack_v1.1/` | Dellivery pilot pack v1.1: `client_brief.md`, `kickoff_transcript.md`, `ndr_events.jsonl` (2,000 NDR events), `sample_conversations.jsonl` (300 gold conversations). Contains customer PII. |

The pilot pack is copied here by hand from the challenge download; it is not
reproducible from the repo. Analysis happens in Phase 1.
