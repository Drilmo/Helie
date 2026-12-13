#!/usr/bin/env bash
# Supprime la session et le dossier de travail des enfants qui n'en ont plus besoin.
# Claude Code refuse de lui-même s'il reste du travail non committé ou non poussé ;
# rien n'est jamais forcé, et la conversation reste sur le disque (claude --resume).
# Usage : coord/clean-children.sh          les enfants dont la PR est fusionnée
#         coord/clean-children.sh <nom>    cet enfant, quelle que soit sa PR, s'il ne travaille pas
# Le superviseur fait le premier cas tout seul quand AUTO_CLEAN vaut on dans coord/config.env.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
# shellcheck source=/dev/null
source coord/config.env
# shellcheck source=/dev/null
. "$ROOT/coord/i18n.sh" 2>/dev/null || t() { local f="$1"; shift; printf -- "$f\n" "$@"; }
if [ $# -gt 0 ]; then
  case "$1" in
    *[!A-Za-z0-9._-]*) t "Invalid name." >&2; exit 1 ;;
  esac
  exec python3 "$ROOT/coord/overview.py" "$ROOT" --clean "$1"
fi
exec python3 "$ROOT/coord/overview.py" "$ROOT" --clean
