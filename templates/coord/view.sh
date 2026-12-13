#!/usr/bin/env bash
# Vue personnalisée du projet : la page d'avancement affichée dans le front (<COORD_DIR>/view/index.html).
# Exemples : coord/view.sh init "Project progress"
#            coord/view.sh set payment-api --etat en-cours --note "The service responds" --etape "fait:Explore" --etape "cours:Code"
#            coord/view.sh set invoices --etat a-faire --titre "PDF invoices"
#            coord/view.sh remove <task> | stamp | status
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck source=/dev/null
source "$ROOT/coord/config.env"
# shellcheck source=/dev/null
. "$ROOT/coord/i18n.sh" 2>/dev/null || t() { local f="$1"; shift; printf -- "$f\n" "$@"; }
export VIEW_BY="${VIEW_BY:-$(t "the coordinator")}"
exec python3 "$(dirname "$KB_BIN")/customview.py" --dir "$COORD_DIR" "$@"
