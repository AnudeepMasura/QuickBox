# scripts/

Developer and CI helper scripts.

| Script | Purpose |
|---|---|
| `check-sensitive-files.sh` | Fails if any secret or customer-data file is tracked by Git. Run from the repo root: `bash scripts/check-sensitive-files.sh`. Also runs in CI. |
