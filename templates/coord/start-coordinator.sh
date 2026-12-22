#!/usr/bin/env bash
# Lance le coordinateur du projet, et avec lui le superviseur et le front de suivi.
# Par défaut il tourne en arrière-plan : tu lui parles depuis le front (coord/front.sh url),
# ou sur le Mac avec « claude attach <id> ».
# Usage : coord/start-coordinator.sh [--terminal | --relaunch] [première consigne]
#   --terminal : session interactive dans ce terminal, avec Remote Control. Le front peut alors
#                lire son fil, mais pas lui écrire.
#   --relaunch : un coordinateur déjà lancé garde le modèle, l'effort et le mode de son lancement.
#                Cette option le relance dans une COPIE de sa session (même conversation, même nom)
#                avec les réglages actuels du projet. La copie relit toute la conversation.
# Variables : MODEL, EFFORT et PERMISSION_MODE (défauts dans coord/config.env : COORD_MODEL,
#             COORD_EFFORT, COORD_PERMISSION_MODE ; réglables depuis le front),
#             REMOTE_CONTROL=0 pour le mode terminal sans Remote Control.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
# shellcheck source=/dev/null
source coord/config.env
# shellcheck source=/dev/null
. "$ROOT/coord/i18n.sh" 2>/dev/null || t() { local f="$1"; shift; printf -- "$f\n" "$@"; }

# Copie d'un projet installé, pas encore réinstallée ici : elle écrirait dans la coordination de l'original.
OWNER="$(cat "$COORD_DIR/PROJECT_ROOT" 2>/dev/null || true)"
if [ -n "$OWNER" ] && ! [ "$OWNER" -ef "$ROOT" ] && grep -q -x -F "COORD_DIR='$COORD_DIR'" "$OWNER/coord/config.env" 2>/dev/null; then
  t "This folder is a copy of another project (%s) and still uses its coordination. Run helie init here first: it gives this one its own." "$OWNER" >&2
  exit 1
fi
MODEL="${MODEL:-${COORD_MODEL:-opus}}"
EFFORT="${EFFORT:-${COORD_EFFORT:-high}}"
MODE="${PERMISSION_MODE:-${COORD_PERMISSION_MODE:-default}}"
NAME="${COORD_NAME:-coordinator}"
TERMINAL=0
RELAUNCH=0
case "${1:-}" in
  --terminal) TERMINAL=1; shift ;;
  --relaunch) RELAUNCH=1; shift ;;
esac
# L'outil de plan accompagne la session : son plan s'affiche dans le front tant qu'il n'est pas fini.
MCP=()
if [ -f "$ROOT/coord/mcp.json" ]; then MCP=(--mcp-config "$ROOT/coord/mcp.json"); fi
# On note les réglages du lancement : le front sait ainsi si le coordinateur en cours a ceux du projet.
note_launch() { printf '%s %s %s\n' "$MODEL" "$EFFORT" "$MODE" > "$COORD_DIR/COORDINATOR_LAUNCH"; }

# Lancée mais sans compte, la session répondrait « Not logged in » : le dire. Toute autre réponse : rien.
warn_signed_out() {
  # Dix secondes au plus (python3 : macOS n'a pas « timeout ») : la session est déjà lancée.
  case "$(python3 -c 'import subprocess
print(subprocess.run(["claude", "auth", "status"], stdin=subprocess.DEVNULL, capture_output=True, timeout=10).stdout.decode())' 2>/dev/null || true)" in
    *'"loggedIn": false'*) t "Claude Code does not seem to be signed in: open claude in a terminal and sign in." >&2 ;;
  esac
}

# Sans claude, rien ne démarrerait : le dire avant d'annoncer quoi que ce soit.
if ! command -v claude >/dev/null 2>&1; then
  t "The command 'claude' cannot be found: the coordinator is not started. Install Claude Code, or add its folder to your PATH (often ~/.local/bin)." >&2
  exit 1
fi

t "Coordination folder: %s" "$COORD_DIR"
# Le superviseur tient la vue d'ensemble à jour et, sur macOS, garde le Mac éveillé, sans tokens.
coord/watch.sh start || true

if [ "$TERMINAL" = "1" ]; then
  RC_FLAG="--remote-control"
  if [ "${REMOTE_CONTROL:-1}" = "0" ]; then RC_FLAG=""; fi
  # shellcheck disable=SC2086
  exec claude \
    --agent coordinator \
    --name "$NAME" \
    --model "$MODEL" \
    --effort "$EFFORT" \
    --permission-mode "$MODE" \
    ${MCP[@]+"${MCP[@]}"} \
    --settings "$ROOT/coord/coordinator-settings.json" \
    $RC_FLAG "$@"
fi

# Y a-t-il déjà un coordinateur pour ce projet ?
FOUND="$(claude agents --json --all 2>/dev/null | python3 -c '
import json, os, sys
name, root = sys.argv[1], os.path.realpath(sys.argv[2])
raw = sys.stdin.read()
start = raw.find("[")
try:
    data = json.loads(raw[start:]) if start >= 0 else []
except ValueError:
    data = []
best = None
for s in data:
    if not isinstance(s, dict) or s.get("name") != name or s.get("kind") != "background":
        continue
    cwd = os.path.realpath(s.get("cwd") or "")
    if not (cwd == root or cwd.startswith(root + os.sep)):
        continue
    if best is None or (s.get("startedAt") or 0) > (best.get("startedAt") or 0):
        best = s
if best:
    print(best.get("id"), best.get("sessionId") or "-", "ouvert" if best.get("pid") else "endormi", best.get("state") or "-", best.get("pid") or "-")
' "$NAME" "$ROOT" || true)"

if [ -n "$FOUND" ]; then
  read -r ID SID STATE ENDED PID <<EOF
$FOUND
EOF
  if [ "$RELAUNCH" = "1" ]; then
    if [ "$SID" = "-" ]; then t "Coordinator conversation not found." >&2; exit 1; fi
    # L'ancienne session est arrêtée : deux coordinateurs ne doivent pas piloter le même projet.
    if [ "$STATE" = "ouvert" ]; then
      claude stop "$ID" >/dev/null 2>&1 || true
      sleep 2
    fi
    MSG="${1:-}"
    if [ -z "$MSG" ] && [ "$ENDED" = "failed" ] && [ ! -e "$COORD_DIR/PAUSED" ]; then
      MSG="$(t "Your session stopped on an error. It has been relaunched in a copy, with the project's current settings (model, effort, permission mode). Reread coord/config.env, check where the project stands, then pick your work back up where you left off.")"
    elif [ -z "$MSG" ]; then
      MSG="$(t "Your session has been relaunched in a copy, with the project's current settings (model, effort, permission mode). Reread coord/config.env, then wait for my next instruction. Do not give a status update if nothing has changed.")"
    fi
    if OUT="$(claude --resume "$SID" --bg \
        --agent coordinator \
        --name "$NAME" \
        --model "$MODEL" \
        --effort "$EFFORT" \
        --permission-mode "$MODE" \
        ${MCP[@]+"${MCP[@]}"} \
        --settings "$ROOT/coord/coordinator-settings.json" \
        "$MSG" 2>&1)"; then
      note_launch
      printf '%s\n' "$OUT" | grep -E 'backgrounded|note:' || true
      t "Coordinator relaunched: model %s, effort %s, mode %s." "$MODEL" "$EFFORT" "$MODE"
      warn_signed_out
    else
      printf '%s\n' "$OUT" >&2
      exit 1
    fi
  elif [ "$ENDED" = "failed" ] && [ "$SID" != "-" ]; then
    # Rouvrir une session en échec (claude respawn) efface l'échec sans la remettre au travail : il lui faut un message.
    if [ -e "$COORD_DIR/PAUSED" ]; then
      t "The coordinator (%s) stopped on an error. The project is paused: lift the pause, then run this command again to resume it." "$ID"
    else
      if [ "$STATE" = "ouvert" ]; then
        claude stop "$ID" >/dev/null 2>&1 || true
        # Tant que son processus n'est pas fini, le message partirait dans une copie. Huit secondes au plus.
        for _ in 1 2 3 4 5 6 7 8; do
          sleep 1
          kill -0 "$PID" 2>/dev/null || break
        done
      fi
      MSG="${1:-}"
      if [ -z "$MSG" ]; then
        MSG="$(t "Your session stopped on an error. Check where the project stands, then pick your work back up where you left off.")"
      fi
      if OUT="$(claude --resume "$SID" --bg "$MSG" 2>&1)"; then
        t "The coordinator (%s) had stopped on an error: it is getting back to work." "$ID"
        warn_signed_out
      else
        printf '%s\n' "$OUT" >&2
        exit 1
      fi
    fi
  elif [ "$STATE" = "endormi" ]; then
    claude respawn "$ID" >/dev/null 2>&1 || true
    t "Coordinator woken up (%s)." "$ID"
  else
    t "The coordinator is already running (%s)." "$ID"
  fi
else
  FIRST="${1:-}"
  if [ -z "$FIRST" ]; then
    FIRST="$(t "Start: read the project configuration, instructions and memory, then give me a status update in a few lines.")"
  fi
  OUT="$(claude --bg \
    --agent coordinator \
    --name "$NAME" \
    --model "$MODEL" \
    --effort "$EFFORT" \
    --permission-mode "$MODE" \
    ${MCP[@]+"${MCP[@]}"} \
    --settings "$ROOT/coord/coordinator-settings.json" \
    "$FIRST" 2>&1)" || true
  # Sans « backgrounded », rien n'est parti : dossier non approuvé, erreur de claude…
  case "$OUT" in
    *backgrounded*) ;;
    *) if [ -z "$OUT" ]; then OUT="$(t "claude gave no answer: the coordinator is not started.")"; fi
       printf '%s\n' "$OUT" >&2
       exit 1 ;;
  esac
  printf '%s\n' "$OUT" | grep -E 'backgrounded|note:|rror' || true
  note_launch
  warn_signed_out
fi
t "To talk to it: open the tracking front, project page, Coordinator tab."
if [ -x "${FRONT_SH:-}" ]; then "$FRONT_SH" url 2>/dev/null | sed -n '1p;/Tailscale/p' || true; fi
