#!/usr/bin/env bash
# Relance un enfant avec les réglages actuels du projet : mode d'autorisation, modèle, effort, ultracode.
# Claude Code ne change pas le mode d'une session existante : cette commande en lance une COPIE,
# avec la même conversation et le même nom, depuis le dossier de travail de l'enfant. La copie ne
# peut pas reprendre un workflow à mi-chemin : elle le relance, et constate ce qui est déjà fait.
# L'ancienne session reste dans la liste, arrêtée ; les scripts suivent toujours la plus récente.
# Usage : coord/relaunch-child.sh <nom> [message de reprise]
#         coord/relaunch-child.sh <nom> --paused   pour un enfant en pause : la copie reçoit le message de reprise
#                                                  (« La pause est levée : … »), qui lève sa pause, suivi de la note
#                                                  sur la copie
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
# shellcheck source=/dev/null
source coord/config.env
# shellcheck source=/dev/null
. "$ROOT/coord/i18n.sh" 2>/dev/null || t() { local f="$1"; shift; printf -- "$f\n" "$@"; }
NAME="${1:?usage: coord/relaunch-child.sh <name> [message]}"
case "$NAME" in
  *[!A-Za-z0-9._-]*) t "Invalid name." >&2; exit 1 ;;
esac
MSG="${2:-}"
LEAD=""
if [ "$MSG" = "--paused" ]; then
  LEAD="$(t "The pause is lifted: pick your task back up where you left off.") "
  MSG=""
fi
LINE="$(claude agents --json --all 2>/dev/null | python3 coord/child-sessions.py "$COORD_DIR" "$ROOT" "$NAME" | head -1)"
if [ -z "$LINE" ]; then t "No child session found for %s." "$NAME" >&2; exit 1; fi
read -r ID _STATE STATUS SID _NAME <<EOF
$LINE
EOF
if [ "$SID" = "-" ]; then t "Conversation of %s not found." "$NAME" >&2; exit 1; fi
DIR="$COORD_DIR/children/$NAME"
WORKDIR="$(cat "$DIR/REPO" 2>/dev/null || true)"
if [ -z "$WORKDIR" ] || [ ! -d "$WORKDIR" ]; then WORKDIR="$ROOT"; fi
# La copie prend les réglages actuels du projet : modèle, effort, ultracode.
# shellcheck source=/dev/null
source coord/child-opts.sh
MODE="${PERMISSION_MODE:-${CHILD_PERMISSION_MODE:-auto}}"
if [ -z "$MSG" ]; then
  if [ "$ULTRA" = "on" ]; then
    MSG="$(t "Your session has been relaunched in a copy, with the project's current settings. What you had already done is in your working folder. The previous workflow cannot be resumed from this copy: check with git status what is done, then resume your task with your own workflows. If your task was already finished, do nothing.")$ULTRA_NOTE"
  else
    MSG="$(t "Your session has been relaunched in a copy, with the project's current settings. What you had already done is in your working folder. The previous workflow cannot be resumed from this copy: relaunch ship-task by its name, from the start, with the same input and without a resume id. The steps already done in the files will be recognized, not redone. If your task was already finished, do nothing.")"
  fi
fi
MSG="$LEAD$MSG"

# L'ancienne session est arrêtée : deux sessions ne doivent pas travailler dans le même dossier.
if [ "$STATUS" != "-" ]; then
  claude stop "$ID" >/dev/null 2>&1 || true
  sleep 2
fi
# La copie démarre dans le dossier de travail de l'enfant s'il existe, pour continuer sur ses fichiers.
if [ -d "$WORKDIR/.claude/worktrees/$NAME" ]; then
  cd "$WORKDIR/.claude/worktrees/$NAME"
else
  cd "$WORKDIR"
fi
# La marque « arrêté par toi » est mise de côté, pas effacée à la fin : si tu l'arrêtes pendant ce temps, la tienne reste.
mv -f "$DIR/STOPPED" "$DIR/STOPPED.old" 2>/dev/null || true
MCP=()
if [ -f "$ROOT/coord/mcp.json" ]; then MCP=(--mcp-config "$ROOT/coord/mcp.json"); fi
if OUT="$(claude --resume "$SID" --bg \
    --name "$NAME" \
    --agent child-lead \
    --model "$MODEL" \
    --effort "$EFFORT" \
    --permission-mode "$MODE" \
    ${MCP[@]+"${MCP[@]}"} \
    --settings "$SETTINGS_FILE" \
    ${EXTRA[@]+"${EXTRA[@]}"} \
    "$MSG" 2>&1)"; then
  printf '%s\n' "$MODE" > "$DIR/MODE"
  rm -f "$DIR/STOPPED.old"
  printf '%s\n' "$OUT" | grep -E 'backgrounded|note:' || true
  t "relaunching %s in mode %s" "$NAME" "$MODE"
else
  mv -f "$DIR/STOPPED.old" "$DIR/STOPPED" 2>/dev/null || true
  printf '%s\n' "$OUT" >&2
  exit 1
fi
