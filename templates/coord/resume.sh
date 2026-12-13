#!/usr/bin/env bash
# Lève la pause du projet. Les enfants arrêtés ou en pause ne repartent pas seuls :
# relance-les avec coord/resume-child.sh --all et --paused (ou dis « reprends » au coordinateur).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck source=/dev/null
source "$ROOT/coord/config.env"
# shellcheck source=/dev/null
. "$ROOT/coord/i18n.sh" 2>/dev/null || t() { local f="$1"; shift; printf -- "$f\n" "$@"; }
rm -f "$COORD_DIR/PAUSED"
# Les marques des enfants restent : elles ne tombent que sur le message de reprise, que le suivi doit voir dans leur
# conversation après la date de la marque. On les « touche » pour que cette date soit celle de la levée.
PAUSED_KIDS=""
for m in "$COORD_DIR"/children/*/PAUSED; do
  [ -e "$m" ] || continue
  touch "$m"
  PAUSED_KIDS="${PAUSED_KIDS:+$PAUSED_KIDS, }$(basename "$(dirname "$m")")"
done
t "Pause lifted."
if [ -n "$PAUSED_KIDS" ]; then
  t "Children paused (they do not restart on their own): %s" "$PAUSED_KIDS"
  t "To restart them: “Restart” button in the front, or coord/resume-child.sh --paused, then send each one of those"
  t "it lists a message that starts with “%s”" "$(t "The pause is lifted: pick your task back up where you left off.")"
fi
t "To relaunch the stopped children: coord/resume-child.sh --all"
