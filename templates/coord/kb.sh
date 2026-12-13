#!/usr/bin/env bash
# Raccourci vers la base de connaissances du projet.
# Exemples : coord/kb.sh status | coord/kb.sh list | coord/kb.sh search "customer billing"
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck source=/dev/null
source "$ROOT/coord/config.env"
[ -n "${HELIE_DATA:-}" ] || [ -z "${ORBITE_DATA:-}" ] || export HELIE_DATA="$ORBITE_DATA"  # ORBITE_DATA : l'ancien nom d'Helie
[ -n "${HELIE_DATA:-}" ] || [ "${FRONT_DIR:-$HOME/.claude-coord/_front}" = "$HOME/.claude-coord/_front" ] || export HELIE_DATA="$FRONT_DIR"
exec "$KB_BIN" --dir "$COORD_DIR" "$@"
