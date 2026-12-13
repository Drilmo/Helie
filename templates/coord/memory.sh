#!/usr/bin/env bash
# Mémoire du projet (<COORD_DIR>/project/) : des fichiers à la forme des projets de Claude, communs au
# coordinateur et aux enfants. Chaque écriture d'une session y est vérifiée, sans tokens.
# Exemples : coord/memory.sh new no-merge-without-approval --type feedback --description "No merge without my approval"
#            coord/memory.sh new test-commands --type reference --description "The commands that check the project"
#            coord/memory.sh check | list | format
#            coord/memory.sh task <child>       (done when the child is launched)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck source=/dev/null
source "$ROOT/coord/config.env"
[ -n "${HELIE_DATA:-}" ] || [ -z "${ORBITE_DATA:-}" ] || export HELIE_DATA="$ORBITE_DATA"  # ORBITE_DATA : l'ancien nom d'Helie
[ -n "${HELIE_DATA:-}" ] || [ "${FRONT_DIR:-$HOME/.claude-coord/_front}" = "$HOME/.claude-coord/_front" ] || export HELIE_DATA="$FRONT_DIR"
exec python3 "$(dirname "$KB_BIN")/memfile.py" --dir "$COORD_DIR" "$@"
