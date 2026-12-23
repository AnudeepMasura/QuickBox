#!/usr/bin/env bash
# Fails if any file that may hold secrets or customer data is tracked by Git.
# .gitignore prevents accidents; this catches `git add -f` and ignore-rule regressions.
#
# Usage (from the repo root):  bash scripts/check-sensitive-files.sh
set -euo pipefail

# Extended regexes matched against every tracked path.
blocked_patterns=(
  '(^|/)\.env$'                 # real env files
  '(^|/)\.env\.[^/]+$'          # .env.local, .env.production, ...
  '^data/(raw|private|processed|exports)/'
  '\.jsonl$'                    # pilot datasets / conversation logs
  '\.(zip|tar|tgz|7z|rar)$'     # archives (the pilot pack ships as a zip)
  '\.tar\.gz$'
  '\.(dump|backup|bak|sqlite3?|db)$'
  '\.sql\.gz$'
  '\.(pem|key|p12|pfx)$'
  '(^|/)logs?/'
  '\.log$'
)
# Documented templates are allowed.
allowed_pattern='(^|/)\.env\.example$'

violations=$(
  git ls-files \
    | grep -Ev "$allowed_pattern" \
    | grep -E "$(IFS='|'; echo "${blocked_patterns[*]}")" \
    || true
)

if [[ -n "$violations" ]]; then
  echo "ERROR: sensitive files are tracked by Git:" >&2
  echo "$violations" | sed 's/^/  - /' >&2
  echo "Remove them with: git rm --cached <file>" >&2
  exit 1
fi

echo "OK: no sensitive files are tracked ($(git ls-files | wc -l | tr -d ' ') tracked files checked)."
