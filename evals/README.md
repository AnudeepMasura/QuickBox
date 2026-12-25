# evals/

The evaluation harness lives in `backend/evals/`, next to the code it imports.
From `backend/`:

```bash
uv run python -m evals.replay ../data/raw/dellivery_pack_v1.1/sample_conversations.jsonl [--llm none|oracle|gemini]
uv run python -m evals.rules  ../data/raw/dellivery_pack_v1.1/sample_conversations.jsonl
uv run python -m evals.replay --heldout   # 62 synthetic held-out conversations, frozen
```

`evals.replay` replays the gold conversations through the real pipeline and scores the
outcomes; `evals.rules` scores the language rules alone. Both print counts only.
The held-out set (`backend/evals/heldout.py`) is never edited to make a rule pass.
Optional `--json` results go to `evals/results/` (git-ignored at any depth).
How it works, what it checks and the observed numbers: `docs/11-evaluation-harness.md`.
