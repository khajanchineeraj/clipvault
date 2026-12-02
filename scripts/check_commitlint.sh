#!/usr/bin/env bash
# Fail if any commit since the previous release tag is not Conventional Commits.
# Hard-fail: missing Node/npm or a bad message exits non-zero (no soft-fail).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if ! command -v npm >/dev/null 2>&1; then
  echo "ERROR: npm is required for commitlint" >&2
  exit 1
fi
if ! command -v npx >/dev/null 2>&1; then
  echo "ERROR: npx is required for commitlint" >&2
  exit 1
fi

# Install pinned commitlint into a local node_modules (dev-only; gitignored)
if [[ ! -d node_modules/@commitlint/cli ]]; then
  echo "Installing commitlint (dev-only)…"
  npm install --no-fund --no-audit
fi

# Range: previous v* release tag → HEAD (exclusive of the tag commit itself is OK)
PREV="$(git describe --tags --abbrev=0 --match 'v*' HEAD 2>/dev/null || true)"
if [[ -z "$PREV" ]]; then
  echo "ERROR: no previous v* release tag found to lint against" >&2
  exit 1
fi

# Lint only commits *after* the previous release tag (v0.3.6 and earlier
# predate conventional-commit enforcement).
RANGE="${PREV}..HEAD"
COUNT="$(git rev-list --count "$RANGE" 2>/dev/null || echo 0)"
if [[ "$COUNT" -eq 0 ]]; then
  echo "No commits after ${PREV}; nothing new to lint"
else
  echo "commitlint: ${RANGE} (${COUNT} commit(s))"
  npx --no-install commitlint --from "$PREV" --to HEAD --verbose
fi

echo "COMMITLINT OK (since ${PREV})"
exit 0
