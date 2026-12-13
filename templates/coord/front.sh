#!/usr/bin/env bash
# Front de suivi (commun à tous tes projets) : démarrage, arrêt, adresse.
# Usage : coord/front.sh start | stop | status | url | forget <projet>
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck source=/dev/null
source "$ROOT/coord/config.env"
# shellcheck source=/dev/null
. "$ROOT/coord/i18n.sh" 2>/dev/null || t() { local f="$1"; shift; printf -- "$f\n" "$@"; }
if [ ! -x "${FRONT_SH:-}" ]; then
  t "Front not found: run install-coordinator.sh again." >&2
  exit 1
fi
exec "$FRONT_SH" "$@"
