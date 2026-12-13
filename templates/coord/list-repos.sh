#!/usr/bin/env bash
# Liste les dépôts du projet, un par ligne ("." pour un projet à un seul dépôt).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
# shellcheck source=/dev/null
source coord/config.env
if [ "${PROJECT_MODE:-single}" = "single" ]; then
  echo "."
  exit 0
fi
for d in */; do
  d="${d%/}"
  if [ -e "$d/.git" ]; then echo "$d"; fi
done
