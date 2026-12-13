#!/usr/bin/env bash
# Comptes Claude (communs à tous tes projets), gérés par claude-swap.
# Usage : coord/accounts.sh list              liste des comptes et de leur limite hebdomadaire (JSON)
#         coord/accounts.sh switch <numéro>   bascule sur ce compte et relance les enfants dessus
# Ajouter un compte se fait depuis le front (« Ajouter un compte »), ou dans un terminal :
# cswap add pour le compte connecté, cswap login pour un autre.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck source=/dev/null
source "$ROOT/coord/config.env"
# shellcheck source=/dev/null
. "$ROOT/coord/i18n.sh" 2>/dev/null || t() { local f="$1"; shift; printf -- "$f\n" "$@"; }
ACC="$(dirname "${FRONT_SH:-/nonexistent/x}")/accounts.py"
if [ ! -f "$ACC" ]; then
  t "Accounts tool not found: run install-coordinator.sh again." >&2
  exit 1
fi
exec python3 "$ACC" "$@"
