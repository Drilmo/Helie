#!/usr/bin/env bash
# Change le mode d'autorisation de tout le projet : coordinateur, enfants à venir et enfants en cours.
# Usage : coord/set-mode.sh status
#         coord/set-mode.sh auto                un contrôle automatique bloque les actions jugées risquées
#         coord/set-mode.sh acceptEdits         toute commande hors liste demande ton accord
#         coord/set-mode.sh bypassPermissions   plus aucune demande ni contrôle (« dangerously skip permissions »)
# Ajoute --relaunch-working pour relancer aussi les enfants qui sont en train de travailler.
#
# Claude Code ne change pas le mode d'une session existante. Le nouveau mode vaut donc pour :
#   - tous les prochains enfants, et le coordinateur une fois relancé (coord/start-coordinator.sh --relaunch) ;
#   - les enfants bloqués ou arrêtés en cours de tâche, relancés tout de suite dans une copie ;
#   - les enfants terminés, à leur prochain réveil.
# Un enfant au travail garde son mode jusqu'à la fin de sa tâche, sauf avec --relaunch-working :
# sa copie recommence alors son workflow, ce qui consomme des tokens.
# C'est toi qui changes ce mode, jamais un agent.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
# shellcheck source=/dev/null
source coord/config.env
# shellcheck source=/dev/null
. "$ROOT/coord/i18n.sh" 2>/dev/null || t() { local f="$1"; shift; printf -- "$f\n" "$@"; }
WANT="${1:?usage: coord/set-mode.sh status | auto | acceptEdits | bypassPermissions [--relaunch-working]}"
ALSO_WORKING=0
if [ "${2:-}" = "--relaunch-working" ]; then ALSO_WORKING=1; fi
case "$WANT" in
  status) echo "${CHILD_PERMISSION_MODE:-auto}"; exit 0 ;;
  auto) CHILD=auto; COORD=auto ;;
  acceptEdits) CHILD=acceptEdits; COORD=default ;;
  bypassPermissions) CHILD=bypassPermissions; COORD=bypassPermissions ;;
  *) t "Unknown mode: %s (auto, acceptEdits or bypassPermissions)." "$WANT" >&2; exit 2 ;;
esac

if [ "$WANT" = "bypassPermissions" ]; then
  if [ "$(id -u)" = "0" ]; then
    t "Claude Code refuses the bypassPermissions mode for root: the sessions would fail at launch. Use Helie from an ordinary account." >&2
    exit 3
  fi
  # Claude Code n'accepte ce mode en arrière-plan que si TU as accepté son avertissement,
  # dans une session interactive. Ce script ne l'accepte jamais à ta place.
  if ! python3 - <<'__PY__'
import json, os, sys
home = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
try:
    with open(os.path.join(home, "settings.json"), encoding="utf-8") as f:
        d = json.load(f)
except (OSError, ValueError):
    d = {}
perms = d.get("permissions") or {}
sys.exit(0 if d.get("skipDangerousModePermissionPrompt") is True and perms.get("disableBypassPermissionsMode") != "disable" else 1)
__PY__
  then
    t "Claude Code has not yet recorded your acceptance of this mode's warning." >&2
    t "Run once, in a terminal: claude --dangerously-skip-permissions   then accept the warning and quit." >&2
    exit 3
  fi
fi

python3 - "$ROOT/coord/config.env" "$CHILD" "$COORD" <<'__PY__'
import os, sys
path, child, coord = sys.argv[1:4]
with open(path, encoding="utf-8") as f:
    lines = f.read().splitlines()
seen = set()
for i, line in enumerate(lines):
    for key, val in (("CHILD_PERMISSION_MODE", child), ("COORD_PERMISSION_MODE", coord)):
        if line.startswith(key + "="):
            lines[i] = "%s='%s'" % (key, val)
            seen.add(key)
for key, val in (("CHILD_PERMISSION_MODE", child), ("COORD_PERMISSION_MODE", coord)):
    if key not in seen:
        lines.append("%s='%s'" % (key, val))
tmp = path + ".tmp"
with open(tmp, "w", encoding="utf-8") as f:
    f.write("\n".join(lines) + "\n")
os.replace(tmp, path)
__PY__
export CHILD_PERMISSION_MODE="$CHILD"
t "Project mode: %s" "$CHILD"

# Les enfants en cours de tâche sont relancés dans le nouveau mode. Les enfants terminés le
# seront au moment où on les réveillera (coord/resume-child.sh s'en charge).
N=0
LATE=0  # la liste date d'avant une relance : l'état de chacun est relu, il a pu repartir, finir ou être arrêté entre-temps
while read -r id state status _sid name; do
  [ -n "$id" ] || continue
  if [ -e "$COORD_DIR/children/$name/PAUSED" ]; then
    # En pause : il ne repart que sur « reprends ». coord/resume-child.sh --paused le relancera alors dans ce mode.
    t "- %s: paused, it will take mode %s when resumed" "$name" "$CHILD"
    continue
  fi
  HAD="$(cat "$COORD_DIR/children/$name/MODE" 2>/dev/null || echo "?")"
  if [ "$HAD" = "$CHILD" ]; then continue; fi
  if [ "$LATE" = "1" ]; then
    for _ in 1 2; do  # une lecture peut échouer
      read -r fresh state status _sid _ < <(claude agents --json --all 2>/dev/null </dev/null |
        python3 coord/child-sessions.py "$COORD_DIR" "$ROOT" "$name") || true
      if [ -n "$fresh" ]; then id="$fresh"; break; fi
    done
    if [ -z "$state" ]; then
      t "- %s: the relaunch failed (see coord/child-log.sh %s)" "$name" "$name"
      continue
    fi
  fi
  case "$state" in
    done)
      # Terminé mais encore ouvert dans l'ancien mode : on l'endort. Il prendra le mode du projet à son réveil.
      if [ "$status" != "-" ]; then
        : > "$COORD_DIR/children/$name/DONE"
        claude stop "$id" </dev/null >/dev/null 2>&1 || true
        t "- %s: finished, asleep; it will take mode %s when it wakes up" "$name" "$CHILD"
      fi ;;
    working|blocked|stopped|failed)
      if [ -e "$COORD_DIR/children/$name/DONE" ] && [ "$state" != "working" ] && [ "$state" != "blocked" ]; then continue; fi
      if [ -e "$COORD_DIR/PAUSED" ] && [ "$state" != "working" ] && [ "$state" != "blocked" ]; then continue; fi
      if { [ "$state" = "stopped" ] && [ -s "$COORD_DIR/children/$name/WAIT" ]; } ||
         { [ -e "$COORD_DIR/children/$name/STOPPED" ] && { [ "$state" = "stopped" ] || [ "$state" = "failed" ]; }; }; then
        # Arrêté par toi depuis le front, ou en attente d'une autre PR : il ne repart pas pour un changement de mode.
        t "- %s: stopped, it will take mode %s when resumed" "$name" "$CHILD"
        continue
      fi
      if [ "$state" = "working" ] && [ "$ALSO_WORKING" = "0" ]; then
        t "- %s: working, it keeps its mode (%s) until the end of its task" "$name" "$HAD"
        continue
      fi
      LATE=1
      # </dev/null : la liste des enfants est lue sur l'entrée de la boucle, claude l'avalerait.
      if PERMISSION_MODE="$CHILD" coord/relaunch-child.sh "$name" </dev/null >/dev/null 2>&1; then
        t "- %s: relaunched in mode %s" "$name" "$CHILD"
        N=$((N + 1))
      else
        t "- %s: the relaunch failed (see coord/child-log.sh %s)" "$name" "$name"
      fi ;;
  esac
done < <(claude agents --json --all 2>/dev/null | python3 coord/child-sessions.py "$COORD_DIR" "$ROOT")
printf '{"t": "%s", "child": "-", "event": "mode_changed", "detail": "%s"}\n' \
  "$(date +%Y-%m-%dT%H:%M:%S)" "$(t "%s, %s child(ren) relaunched" "$CHILD" "$N")" >> "$COORD_DIR/events.log"
t "%s child(ren) relaunched in a copy. The next children will start in this mode. A coordinator that is already running keeps its own: relaunch it from the front (project page, “Settings”) or with coord/start-coordinator.sh --relaunch." "$N"
