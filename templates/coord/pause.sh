#!/usr/bin/env bash
# Met le projet en pause : bloque les nouveaux lancements, marque « en pause » les enfants en cours de tâche et les
# arrête. La marque (children/<nom>/PAUSED) dit que sa tâche est interrompue : il n'est pas tenu pour fini, et elle ne
# tombe que sur le message de reprise (« La pause est levée : reprends ta tâche… »).
# Usage : coord/pause.sh            marque et arrête les enfants en cours de tâche
#         coord/pause.sh --soft     marque seulement, personne n'est arrêté : chacun finit son tour à un point sûr
#         coord/pause.sh --finish   second temps de --soft : arrête (et marque) ceux qui travaillent encore, sauf si la
#                                   pause a été levée entre-temps. Le suivi le lance seul quand une pause douce dure
#                                   depuis un quart d'heure (« soft » dans PAUSED).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
MODE=stop
case "${1:-}" in
  "") ;;
  --soft) MODE=soft ;;
  --finish) MODE=finish ;;
  *) echo "usage: coord/pause.sh [--soft | --finish]" >&2; exit 2 ;;
esac
# shellcheck source=/dev/null
source coord/config.env
# shellcheck source=/dev/null
. "$ROOT/coord/i18n.sh" 2>/dev/null || t() { local f="$1"; shift; printf -- "$f\n" "$@"; }
if [ "$MODE" = "finish" ] && [ ! -e "$COORD_DIR/PAUSED" ]; then
  t "The pause was lifted in the meantime: nobody is stopped."
  exit 0
fi
case "$MODE" in
  soft) echo "soft $(date '+%Y-%m-%dT%H:%M:%S')" > "$COORD_DIR/PAUSED" ;;
  stop) date '+%Y-%m-%dT%H:%M:%S' > "$COORD_DIR/PAUSED" ;;
esac
RAW="$(claude agents --json --all 2>/dev/null)" || RAW=""
# Les enfants en cours de tâche : au travail ou en attente d'une réponse. Un enfant « au travail » mais au repos dont la
# conversation finit sur une commande « / » locale avait fini avant elle : il n'est pas en cours de tâche.
if ! LIST="$(printf '%s' "$RAW" | python3 -c '
import json, os, sys
coord, root = sys.argv[1], os.path.realpath(sys.argv[2])
raw = sys.stdin.read()
start = raw.find("[")
try:
    data = json.loads(raw[start:]) if start >= 0 else None
except ValueError:
    data = None
if not isinstance(data, list):
    sys.exit(3)
sys.path.insert(0, os.path.join(sys.argv[2], "coord"))
try:
    import overview
    home = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    after_command = lambda s: overview.ended_on_command(s.get("sessionId"), home)
except Exception:
    after_command = lambda s: False
cdir = os.path.join(coord, "children")
names = {d for d in os.listdir(cdir) if d != "_template"} if os.path.isdir(cdir) else set()
for s in data:
    if not isinstance(s, dict):
        continue
    cwd = os.path.realpath(s.get("cwd") or "")
    inside = cwd == root or cwd.startswith(root + os.sep)
    if not (s.get("kind") == "background" and s.get("name") in names and s.get("id") and inside):
        continue
    if s.get("state") == "blocked" or (s.get("state") == "working"
                                       and (s.get("status") == "busy" or not after_command(s))):
        print(s["id"], s["name"])
' "$COORD_DIR" "$ROOT")"; then
  t "The session list cannot be read (claude agents): no child is marked or stopped. The project is paused;" >&2
  t "run coord/pause.sh %s again in a moment." "${1:-}" >&2
  exit 1
fi
MARKED=""
while read -r id name; do
  [ -n "$id" ] || continue
  if [ "$MODE" = "finish" ] && [ ! -e "$COORD_DIR/PAUSED" ]; then
    t "The pause was lifted in the meantime: the others are not stopped."
    exit 0
  fi
  # Un enfant en pleine tâche n'a pas fini : on le marque « en pause » et on retire une marque « terminé » périmée.
  date '+%Y-%m-%dT%H:%M:%S' > "$COORD_DIR/children/$name/PAUSED"
  rm -f "$COORD_DIR/children/$name/DONE" "$COORD_DIR/children/$name/RESUMING"
  MARKED="${MARKED:+$MARKED, }$name"
  if [ "$MODE" != "soft" ]; then
    t "stopping %s (%s)" "$name" "$id"
    claude stop "$id" </dev/null || true
  fi
done <<< "$LIST"
if [ "$MODE" = "soft" ]; then
  if [ -z "$MARKED" ]; then
    t "Project paused: no child will be launched. None is in the middle of a task, nothing to mark."
  else
    t "Project paused: no child will be launched, and nobody is stopped. Marked as paused: %s." "$MARKED"
    t "Ask each one to stop at a safe point and to note how to resume in its task memory. When they have"
    t "finished their turn, run coord/pause.sh --finish: it stops those still working. Otherwise the follow-up runs it"
    t "on its own after a quarter of an hour."
  fi
else
  if [ "$MODE" = "finish" ] && [ -e "$COORD_DIR/PAUSED" ]; then
    date '+%Y-%m-%dT%H:%M:%S' > "$COORD_DIR/PAUSED"  # la pause n'est plus douce : le suivi n'a plus à la finir
  fi
  t "Project paused. To resume: coord/resume.sh"
fi
