#!/usr/bin/env bash
# État des sessions et des PR ouvertes de chaque dépôt, en brut.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
# shellcheck source=/dev/null
if [ -r coord/config.env ]; then . coord/config.env; fi
# Le fichier est testé d'abord : le bash 3.2 de macOS sort sans un mot, sous set -e, sur un « . » d'un fichier absent.
if [ -r "$ROOT/coord/i18n.sh" ]; then
  # shellcheck source=/dev/null
  . "$ROOT/coord/i18n.sh"
else
  t() { local f="$1"; shift; printf -- "$f\n" "$@"; }
fi
claude agents --json --all
exec 3>&1  # la liste va à l'écran, l'erreur de gh est gardée
coord/list-repos.sh | while IFS= read -r repo; do
  echo
  echo "== Open PRs: $repo"
  if ! command -v gh >/dev/null 2>&1; then
    t "gh cannot be found (https://cli.github.com): the pull requests are not listed."
  elif ! ERR="$(cd "$ROOT/$repo" && gh pr list --state open 2>&1 >&3)"; then
    t "gh failed, the pull requests are not listed: %s" "${ERR%%$'\n'*}"
  fi
done
