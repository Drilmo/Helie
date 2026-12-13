#!/usr/bin/env bash
# Affiche les événements apparus depuis le dernier appel (un JSON par ligne), puis les marque comme lus.
# N'affiche rien s'il n'y a rien de nouveau.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck source=/dev/null
source "$ROOT/coord/config.env"
LOGF="$COORD_DIR/events.log"
OFFSET="$COORD_DIR/events.offset"
# Une fois : prévient un coordinateur lancé avant que le front remette lui-même les événements.
NOTED="$COORD_DIR/events.push-noted"
if [ ! -f "$NOTED" ]; then
  : > "$NOTED"
  echo '{"event":"push","detail":"The front now hands you the events by message (“[suivi] …”), as soon as there are any. If you scheduled a periodic check of coord/events.sh, delete it (CronList then CronDelete) and do not schedule it again, even after a message from me."}'
fi
[ -f "$LOGF" ] || exit 0
total="$(wc -l < "$LOGF" | tr -d ' ')"
seen=0
if [ -f "$OFFSET" ]; then seen="$(tr -cd '0-9' < "$OFFSET")"; fi
if [ -z "$seen" ] || [ "$seen" -gt "$total" ]; then seen=0; fi
if [ "$total" -gt "$seen" ]; then
  tail -n "+$((seen + 1))" "$LOGF"
  echo "$total" > "$OFFSET"
fi
