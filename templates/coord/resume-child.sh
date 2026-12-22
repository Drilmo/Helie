#!/usr/bin/env bash
# Redémarre la session d'un enfant qui ne tourne plus. Une session sans processus
# n'est plus joignable par message : c'est la seule façon de la relancer.
#   - enfant arrêté ou en échec en cours de tâche : il reçoit un message qui le remet au
#     travail là où il en était, sans refaire les étapes déjà terminées du workflow ;
#   - enfant terminé puis endormi (Claude Code arrête le processus d'une session
#     inactive au bout d'une heure environ) : il se réveille et attend ton message.
# Usage : coord/resume-child.sh <nom>      réveille cet enfant s'il ne tourne plus, terminé ou non (un enfant en pause
#                                          le reste : le réveiller pour lui écrire n'est pas le relancer)
#         coord/resume-child.sh --all      relance seulement les enfants arrêtés en cours de tâche, sauf ceux en pause, ceux
#                                          que tu as arrêtés toi-même depuis le front (marque STOPPED) et ceux qui
#                                          attendent la fusion d'une autre PR (fichier WAIT)
#         coord/resume-child.sh --paused   relance les enfants mis en pause par une pause du projet : réveille ceux dont
#                                          la session ne tourne plus, puis liste ceux à qui envoyer le message de reprise
#                                          (« La pause est levée : reprends ta tâche là où tu l'as laissée. »). Leur
#                                          marque « en pause » tombe quand le suivi voit ce message dans leur conversation.
#                                          Si le mode du projet a changé, l'enfant repart dans une copie, dans le nouveau
#                                          mode, avec ce message. Un enfant encore au travail sera relancé à la fin de
#                                          son tour (événement resume_due).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
# shellcheck source=/dev/null
source coord/config.env
# shellcheck source=/dev/null
. "$ROOT/coord/i18n.sh" 2>/dev/null || t() { local f="$1"; shift; printf -- "$f\n" "$@"; }

if [ -e "$COORD_DIR/PAUSED" ]; then
  t "Project paused: nothing is resumed. Lift the pause with coord/resume.sh." >&2
  exit 1
fi
WHO="${1:?usage: coord/resume-child.sh <name> | --all | --paused}"
ONLY=""
PAUSED_MODE=0
case "$WHO" in
  --all) ;;
  --paused) PAUSED_MODE=1 ;;
  *) ONLY="$WHO" ;;
esac
RESUME_TEXT="$(t "The pause is lifted: pick your task back up where you left off.")"
# Le même mot pour mot que dans front.py (TASK_TEXT).
TASK_TEXT="$(t "Your session had stopped before the end: pick your task back up where you left off. If a workflow was interrupted, resume it the way your instructions say for an interruption: the steps already done are not redone. If your task was already finished, do nothing.")"

# Rouvrir une session arrêtée ou en échec (claude respawn) ne la remet pas au travail, et efface l'échec : il lui faut un
# message. Jamais à une session « working » sans processus : Claude Code est peut-être en train de la relancer, et le
# message en ferait naître une seconde. </dev/null : la liste des enfants est lue sur l'entrée de la boucle.
back_to_work() {  # <id> <processus> <id de conversation> <nom>
  if [ "$2" != "-" ]; then
    # Encore ouverte : tant que son processus n'est pas fini, le message partirait dans une copie. Huit secondes au plus.
    claude stop "$1" </dev/null >/dev/null 2>&1 || true
    local n=0
    while kill -0 "$2" 2>/dev/null; do
      if [ "$n" -ge 8 ]; then return 1; fi
      n=$((n + 1))
      sleep 1
    done
  fi
  # La marque « arrêté par toi » est mise de côté, pas effacée à la fin : si tu l'arrêtes pendant l'envoi, la tienne reste.
  local out mark="$COORD_DIR/children/$4/STOPPED"
  mv -f "$mark" "$mark.old" 2>/dev/null || true
  if out="$(claude --resume "$3" --bg "$TASK_TEXT" </dev/null 2>&1)"; then
    case "$out" in *"started a copy"*) ;; *) rm -f "$mark.old"; return 0 ;; esac
  fi
  mv -f "$mark.old" "$mark" 2>/dev/null || true
  return 1
}

list_children() {  # [nom]
  # shellcheck disable=SC2086
  claude agents --json --all 2>/dev/null </dev/null | python3 coord/child-sessions.py "$COORD_DIR" "$ROOT" ${1:-$ONLY} --pid
}

# Avec --all, un enfant arrêté ou en échec n'est pas relancé s'il avait fini sa tâche, s'il est en pause (une limite d'usage
# levée ou un changement de compte ne doit pas reprendre ce que tu as mis en pause : seul --paused le relance), si tu l'as
# arrêté toi-même, ou s'il s'est arrêté pour attendre une autre PR (le coordinateur le relancera à la fusion).
by_you() { [ -e "$COORD_DIR/children/$name/STOPPED" ] && { [ "$state" = "stopped" ] || [ "$state" = "failed" ]; }; }
left_alone() {
  [ -e "$KID/DONE" ] || [ -e "$KID/PAUSED" ] || by_you || { [ "$state" = "stopped" ] && [ -s "$KID/WAIT" ]; }
}

if [ "$PAUSED_MODE" = "1" ]; then
  HAVE=0
  for m in "$COORD_DIR"/children/*/PAUSED; do
    if [ -e "$m" ]; then HAVE=1; fi
  done
  if [ "$HAVE" = "0" ]; then
    t "No child is paused."
    exit 0
  fi
fi

FOUND=0
RESPAWNED=0
SENT=" "  # ceux à qui le message qui les remet au travail vient de partir
TO_MESSAGE=""
DIRECT=""
BUSY=""
FAILED=""
WANT="${CHILD_PERMISSION_MODE:-auto}"
while read -r id state status sid pid name; do
  [ -n "$id" ] || continue
  KID="$COORD_DIR/children/$name"
  HAD="$(cat "$KID/MODE" 2>/dev/null || echo "$WANT")"
  if [ "$PAUSED_MODE" = "1" ]; then
    # --paused ne regarde que les enfants en pause. La demande de relance est notée : « coord », elle vient de toi ;
    # « coord-wait », elle attend la fin de son tour.
    [ -e "$KID/PAUSED" ] || continue
    if [ -e "$COORD_DIR/PAUSED" ]; then t "The project has just been paused: the others are not resumed."; break; fi
    if by_you; then continue; fi  # arrêté par toi depuis : sa reprise n'est plus demandée
    if [ "$state" = "blocked" ] || { [ "$state" = "working" ] && [ "$status" = "busy" ]; }; then
      # Encore dans le tour commencé avant la pause, ou en attente d'une réponse : il sera relancé à la fin de ce tour,
      # quand le suivi enverra l'événement resume_due.
      echo coord-wait > "$KID/RESUMING"
      BUSY="${BUSY:+$BUSY, }$name"
      continue
    fi
    echo coord > "$KID/RESUMING"
    if [ "$HAD" != "$WANT" ]; then
      # Le mode du projet a changé depuis son lancement : il repart dans une copie, dans le nouveau mode, avec le
      # message de reprise lui-même. Même une session encore ouverte : elle tourne dans l'ancien mode.
      t "resuming %s (%s) in mode %s" "$name" "$id" "$WANT"
      if coord/relaunch-child.sh "$name" --paused </dev/null >/dev/null 2>&1; then
        RESPAWNED=1; DIRECT="${DIRECT:+$DIRECT, }$name"
      else
        rm -f "$KID/RESUMING"; FAILED="${FAILED:+$FAILED, }$name"
      fi
    elif [ "$state" = "stopped" ] || [ "$state" = "failed" ] || [ "$status" = "-" ]; then
      t "resuming %s (%s)" "$name" "$id"
      if claude respawn "$id" </dev/null >/dev/null 2>&1; then
        RESPAWNED=1; TO_MESSAGE="${TO_MESSAGE:+$TO_MESSAGE, }$name"
      else
        rm -f "$KID/RESUMING"; FAILED="${FAILED:+$FAILED, }$name"
      fi
    else
      TO_MESSAGE="${TO_MESSAGE:+$TO_MESSAGE, }$name"
    fi
    continue
  fi
  FOUND=1
  WAKE=0
  case "$state" in
    stopped|failed)
      WAKE=1
      if [ -z "$ONLY" ] && left_alone; then WAKE=0; fi ;;
    *) if [ -n "$ONLY" ] && [ "$status" = "-" ]; then WAKE=1; fi ;;
  esac
  if [ "$WAKE" = "1" ] && [ -z "$ONLY" ]; then
    # La liste date du début de la boucle : entre-temps, le front ou toi l'avez peut-être relancé (un message de plus en
    # ferait naître une copie), ou arrêté, ou tu as mis le projet en pause.
    for _ in 1 2; do  # une lecture peut échouer
      read -r fresh state status sid pid _ < <(list_children "$name") || true
      if [ -n "$fresh" ]; then id="$fresh"; break; fi
    done
    case "$state" in
      stopped|failed) if left_alone; then continue; fi ;;
      "") t "resuming %s (%s)" "$name" "$id"; t "  relaunch of %s failed" "$name" >&2; continue ;;
      *) continue ;;
    esac
    # Dit sur la sortie normale : sur l'autre, le changement de compte lirait que tout le projet était en pause.
    if [ -e "$COORD_DIR/PAUSED" ]; then t "The project has just been paused: the others are not resumed."; break; fi
  fi
  if [ "$WAKE" = "1" ]; then
    t "resuming %s (%s)" "$name" "$id"
    if [ "$HAD" != "$WANT" ]; then
      # Le mode du projet a changé depuis son lancement : un simple redémarrage garderait l'ancien.
      if [ "$state" = "done" ] || [ -e "$KID/PAUSED" ]; then  # réveillé par son nom, il n'est pas relancé pour autant
        MSG="$(t "Your session has just been relaunched in another permission mode. Do nothing for now: wait for the coordinator's message.")"
        if coord/relaunch-child.sh "$name" "$MSG" </dev/null >/dev/null 2>&1; then RESPAWNED=1; else t "  relaunch of %s failed" "$name" >&2; fi
      else
        if coord/relaunch-child.sh "$name" </dev/null >/dev/null 2>&1; then RESPAWNED=1; SENT="$SENT$name "; else t "  relaunch of %s failed" "$name" >&2; fi
      fi
    elif [ "$sid" != "-" ] && [ ! -e "$KID/PAUSED" ] &&
        { [ "$state" = "failed" ] || { [ "$state" = "stopped" ] && [ ! -e "$KID/DONE" ]; }; }; then
      # En pause, un enfant réveillé par son nom n'est pas relancé pour autant : sa session est seulement rouverte.
      if back_to_work "$id" "$pid" "$sid" "$name"; then RESPAWNED=1; SENT="$SENT$name "; else t "  relaunch of %s failed" "$name" >&2; fi
    elif claude respawn "$id" </dev/null >/dev/null 2>&1; then RESPAWNED=1; else t "  relaunch of %s failed" "$name" >&2; fi
  fi
done < <(list_children)
if [ "$FOUND" = "0" ] && [ "$PAUSED_MODE" = "0" ]; then
  if [ -n "$ONLY" ]; then t "No child session found for %s." "$ONLY" >&2; else t "No child session found." >&2; fi
  exit 1
fi

# Une session relancée reprend parfois seule, parfois elle attend un message : on regarde.
if [ "$RESPAWNED" = "1" ]; then sleep 10; fi
t "Status:"
while read -r id state status _sid _pid name; do
  [ -n "$id" ] || continue
  if by_you; then
    t "- %s: stopped from the front, not to be resumed unless asked (then: coord/resume-child.sh %s)" "$name" "$name"
    continue
  fi
  if [ -e "$COORD_DIR/children/$name/PAUSED" ]; then
    if [ -e "$COORD_DIR/children/$name/RESUMING" ]; then
      t "- %s: paused, resume requested" "$name"
    else
      t "- %s: paused, not to be resumed without “resume” (then: coord/resume-child.sh --paused)" "$name"
    fi
    continue
  fi
  case "$state/$status" in working/busy) ;; working/*)
    # Il vient de repartir : la liste peut le dire encore au repos. Un second message lui ferait refaire son travail.
    case "$SENT" in *" $name "*) t "- %s: the message that puts it back to work has gone out, nothing to send it" "$name"; continue ;; esac
    if [ -e "$COORD_DIR/children/$name/DONE" ]; then t "- %s: finished, reachable by message" "$name"; continue; fi ;;
  esac
  case "$state/$status" in
    done/-)       t "- %s: finished, asleep (to write to it: coord/resume-child.sh %s)" "$name" "$name" ;;
    done/*)       t "- %s: finished, reachable by message" "$name" ;;
    blocked/*)    t "- %s: blocked on a request (see coord/child-log.sh %s)" "$name" "$name" ;;
    working/busy) t "- %s: working" "$name" ;;
    working/-)    t "- %s: no longer running" "$name" ;;
    working/*)    t "- %s: open but idle -> send it the resume message" "$name" ;;
    stopped/*)    t "- %s: stopped" "$name" ;;
    failed/*)     t "- %s: failed" "$name" ;;
    *)            t "- %s: %s" "$name" "$state" ;;
  esac
done < <(list_children)
if [ -n "$DIRECT" ]; then
  t "Relaunched in the new mode, with the resume message: %s (nothing to send them)." "$DIRECT"
fi
if [ -n "$FAILED" ]; then
  t "Cannot resume: %s. They stay paused: retry coord/resume-child.sh --paused in a moment, or look at coord/child-log.sh <name>." "$FAILED"
fi
if [ -n "$BUSY" ]; then
  t "Still working or waiting for an answer: %s. Their resume is noted: when one has finished its turn, the resume_due event will tell you to relaunch it (coord/resume-child.sh --paused, then the resume message)." "$BUSY"
fi
if [ -n "$TO_MESSAGE" ]; then
  t "To resume with a message: %s. Send each one a message that starts with “%s”" "$TO_MESSAGE" "$RESUME_TEXT"
elif [ "$PAUSED_MODE" = "1" ] && [ -z "$DIRECT" ] && [ -z "$BUSY" ] && [ -z "$FAILED" ]; then
  t "No paused child has a session to resume: the supervisor will remove their mark."
fi
