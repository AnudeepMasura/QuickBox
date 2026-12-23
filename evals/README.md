# evals/

Automated evaluation harness (Phase 11). It replays the gold conversations in
`data/raw/dellivery_pack_v1.1/sample_conversations.jsonl` against the agent and
scores outcomes. Results are written to `evals/results/` (git-ignored).

Empty so far. The language rules already have an offline scorer:
`backend/evals/rules.py` (Phase 5; run from `backend/` with `uv run python -m evals.rules <jsonl>`).
