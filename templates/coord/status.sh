#!/usr/bin/env bash
# État des sessions et des PR ouvertes de chaque dépôt, en brut.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
claude agents --json --all
coord/list-repos.sh | while IFS= read -r repo; do
  echo
  echo "== Open PRs: $repo"
  (cd "$ROOT/$repo" && gh pr list --state open 2>/dev/null) || true
done
