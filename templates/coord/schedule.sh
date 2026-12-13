#!/usr/bin/env bash
# Tâches planifiées du projet : des consignes que le front de suivi envoie au coordinateur à heure fixe.
# Attendre l'heure ne consomme aucun token ; le front doit tourner (coord/front.sh status).
# Exemples : coord/schedule.sh list
#            coord/schedule.sh add day 08:00 "Give me the morning update"
#            coord/schedule.sh add week monday 09:00 "Weekly report"
#            coord/schedule.sh add hours 6 "Check the pending PRs"
#            coord/schedule.sh pause <id> | resume <id> | remove <id>
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck source=/dev/null
source "$ROOT/coord/config.env"
[ -n "${HELIE_DATA:-}" ] || [ -z "${ORBITE_DATA:-}" ] || export HELIE_DATA="$ORBITE_DATA"  # ORBITE_DATA : l'ancien nom d'Helie
[ -n "${HELIE_DATA:-}" ] || [ "${FRONT_DIR:-$HOME/.claude-coord/_front}" = "$HOME/.claude-coord/_front" ] || export HELIE_DATA="$FRONT_DIR"
exec python3 "$(dirname "$KB_BIN")/planning.py" --dir "$COORD_DIR" "$@"
