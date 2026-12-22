#!/usr/bin/env bash
# Superviseur local, sans tokens : met à jour la vue d'ensemble chaque minute, note les
# événements, envoie les notifications, rafraîchit la carte du code et retient la mise en veille.
# Usage : coord/watch.sh start | stop | status | once | run
# Avec AUTOSTART='on' dans coord/config.env, « start » l'inscrit aussi à l'ouverture de ta session
# (launchd sur macOS, unité « systemd --user » sous Linux : coord/service.sh) : il repart seul après un
# redémarrage de l'ordinateur, jusqu'à ce que tu fasses « stop ».
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
# shellcheck source=/dev/null
source coord/config.env
# Tester avant de charger : sous « set -e », le bash 3.2 de macOS s'arrête sans rien dire sur « . » d'un fichier absent,
# même suivi de « || » (mise à jour en cours, par exemple).
if [ -r "$ROOT/coord/i18n.sh" ]; then
  # shellcheck source=/dev/null
  . "$ROOT/coord/i18n.sh"
else
  t() { local f="$1"; shift; printf -- "$f\n" "$@"; }
fi
if [ -r "$ROOT/coord/service.sh" ]; then
  # shellcheck source=/dev/null
  . "$ROOT/coord/service.sh"
else
  svc_ok() { return 1; }; svc_unreachable() { return 1; }; svc_linger_hint() { :; }; svc_keep_awake() { :; }
  svc_lock() { :; }; svc_unlock() { :; }
fi
PIDFILE="$COORD_DIR/watch.pid"
LOG="$COORD_DIR/watch.log"
LABEL="com.claude-coord.watch.$(printf '%s' "${PROJECT_NAME:-projet}" | tr -c 'A-Za-z0-9._-' '-')"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
DOMAIN="gui/$(id -u)"
UNIT="helie-watch-${LABEL#com.claude-coord.watch.}"  # même nettoyage du nom que l'étiquette launchd

# La ligne de commande d'un pid : /proc quand il se lit, sinon ps (en UTF-8 : sinon macOS maquille les accents).
cmd_of() {
  if [ -r "/proc/$1/cmdline" ]; then tr '\0' ' ' < "/proc/$1/cmdline" 2>/dev/null
  else LC_ALL=en_US.UTF-8 ps -ww -o command= -p "$1" 2>/dev/null; fi
}
# Les boucles de ce dossier, trouvées par leur commande : watch.pid n'en connaît qu'une, qui peut être morte, ou celle d'un
# autre dossier dans une copie. Celles des versions précédentes se dédoublaient le temps de refaire la carte du code :
# « all » donne aussi ces doubles, à arrêter avec elles ; restés seuls, ils passeraient pour un superviseur en marche.
own_loops() {
  LC_ALL=en_US.UTF-8 ps -axww -o pid= -o ppid= -o command= 2>/dev/null | ALL="${1:-}" LOOP=" $ROOT/coord/watch.sh run" awk '
    BEGIN { t = ENVIRON["LOOP"]; n = length(t) }
    length($0) > n && substr($0, length($0) - n + 1) == t { parent[$1] = $2 }
    END { for (p in parent) if (ENVIRON["ALL"] != "" || !(parent[p] in parent)) print p }' || true
}
# Copie d'un projet installé, pas encore réinstallée ici : elle se sert encore de la coordination de l'original.
COPY=""
OWNER="$(cat "$COORD_DIR/PROJECT_ROOT" 2>/dev/null || true)"
if [ -n "$OWNER" ] && ! [ "$OWNER" -ef "$ROOT" ] && grep -q -x -F "COORD_DIR='$COORD_DIR'" "$OWNER/coord/config.env" 2>/dev/null; then
  COPY=1
fi

# Un fichier pid périmé peut désigner un autre programme : sa commande doit être « coord/watch.sh run », et de ce
# projet quand le chemin est absolu (il peut contenir des espaces). Commande illisible : on s'en tient à kill -0.
LOOP_PID=""  # la boucle que « running » a trouvée
running() {
  local pid
  if noted; then LOOP_PID="$(cat "$PIDFILE")"; return 0; fi
  # Pas celle que note watch.pid : en reste-t-il une autre, dont une seconde avait pris la place ?
  pid="$(own_loops | sed -n '1p')"
  [ -n "$pid" ] || return 1
  LOOP_PID="$pid"
  if [ -z "$COPY" ]; then printf '%s\n' "$pid" > "$PIDFILE"; fi
}
noted() {
  local pid cmd dir
  [ -f "$PIDFILE" ] || return 1
  pid="$(cat "$PIDFILE")"
  kill -0 "$pid" 2>/dev/null || return 1
  cmd="$(cmd_of "$pid")" || true
  cmd="${cmd% }"
  case "$cmd" in '') return 0 ;; *"coord/watch.sh run") ;; *) return 1 ;; esac
  dir="${cmd#* }"              # sans l'interpréteur
  dir="${dir%coord/watch.sh run}"
  case "$dir" in /*) [ "$dir" -ef "$ROOT" ] ;; esac  # -ef : le même dossier, liens résolus
}
has_launchd() { [ "$(uname)" = "Darwin" ] && command -v launchctl >/dev/null 2>&1; }
can_autostart() { [ "${AUTOSTART:-off}" = "on" ] && { has_launchd || svc_ok; }; }
# agent_* : l'inscription à l'ouverture de session, launchd ou unité systemd.
agent_loaded() {
  if svc_ok; then svc_live "$UNIT"; return; fi
  has_launchd && launchctl print "$DOMAIN/$LABEL" >/dev/null 2>&1
}
# L'inscription existante lance-t-elle bien CE projet ? On ne touche jamais à celle d'un autre.
agent_ours() {
  if svc_ok; then svc_ours "$UNIT" "$ROOT/coord/watch.sh"; return; fi
  [ -f "$PLIST" ] && grep -q -F "$(printf '%s' "$ROOT" | sed 's/&/\&amp;/g;s/</\&lt;/g;s/>/\&gt;/g')/coord/watch.sh" "$PLIST"
}
agent_foreign() {
  if svc_ok; then svc_known "$UNIT" && ! agent_ours; return; fi
  [ -f "$PLIST" ] && ! agent_ours
}
stuck() { svc_unreachable "$UNIT" "$ROOT/coord/watch.sh"; }
wait_running() {
  for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do
    if running; then return 0; fi
    sleep 0.25
  done
  return 1
}

write_plist() { # inscription à l'ouverture de session (le PATH retenu est celui du terminal qui lance « start »)
  mkdir -p "$HOME/Library/LaunchAgents"
  python3 - "$PLIST" "$LABEL" "$ROOT" "$LOG" "$PATH" <<'__PY__'
import plistlib, sys
plist, label, root, log, path = sys.argv[1:6]
data = {
    "Label": label,
    "ProgramArguments": ["/bin/bash", root + "/coord/watch.sh", "run"],
    "WorkingDirectory": root,
    "EnvironmentVariables": {"PATH": path, "LANG": "en_US.UTF-8", "PYTHONIOENCODING": "utf-8"},
    "RunAtLoad": True,
    "KeepAlive": True,
    "ThrottleInterval": 30,
    "ProcessType": "Standard",
    "StandardOutPath": log,
    "StandardErrorPath": log,
}
with open(plist, "wb") as f:
    plistlib.dump(data, f)
__PY__
}

# Inscrit par une version précédente en « Background » ? macOS bridait alors le superviseur et ce qu'il lance
# (claude agents, git, gh) : quelques secondes par appel sur un Mac chargé, au lieu d'une fraction.
registered_background() {
  local loaded
  loaded="$(launchctl print "$DOMAIN/$LABEL" 2>/dev/null || true)"
  case "$loaded" in *"spawn type = background"*) return 0 ;; esac
  return 1
}

detached_run() { # sans inscription : la boucle part dans sa propre session, pour survivre à ce qui l'a lancée
  # (lancé depuis le front, le superviseur mourait quand le front redémarrait, lors d'une mise à jour par exemple)
  nohup python3 -c 'import os, sys
try:
    os.setsid()
except OSError:
    pass
os.execv("/bin/bash", ["/bin/bash"] + sys.argv[1:])' "$ROOT/coord/watch.sh" run >> "$LOG" 2>&1 9>&- &
}

if [ -n "$COPY" ]; then  # elle n'y écrit rien ; « stop » n'arrête que ce qui est à ce dossier
  if [ "${1:-start}" != "stop" ] && [ "${1:-start}" != "status" ]; then
    t "This folder is a copy of another project (%s) and still uses its coordination. Run helie init here first: it gives this one its own." "$OWNER" >&2
    exit 1
  fi
fi
case "${1:-start}" in
  start|stop)
    if stuck; then
      t "systemd is not answering, so nothing was changed, although %s is registered. Run this again from a normal login (su - user)." "$SVC_DIR/$UNIT.service" >&2
      exit 1
    fi
    svc_lock "$UNIT"
    ;;
esac

case "${1:-start}" in
  once)
    exec python3 "$ROOT/coord/overview.py" "$ROOT"
    ;;
  run)
    echo $$ > "$PIDFILE"
    # Empêche la mise en veille tant que le superviseur tourne (macOS : caffeinate ; Linux : systemd-inhibit).
    if command -v caffeinate >/dev/null 2>&1; then caffeinate -i -w $$ & fi
    svc_keep_awake $$
    n=0
    while :; do
      python3 "$ROOT/coord/overview.py" "$ROOT" >> "$LOG" 2>&1 || true
      # Carte du code : au démarrage, puis toutes les 30 boucles. Elle se refait à part, sans retenir la boucle :
      # sur un gros dépôt elle prend plusieurs minutes, pendant lesquelles plus rien ne serait suivi.
      if [ $((n % 30)) -eq 0 ] && command -v graphify >/dev/null 2>&1; then
        nice -n 10 coord/graph.sh update >> "$LOG" 2>&1 &  # sans parenthèses : pas de double de cette boucle (own_loops)
      fi
      n=$((n + 1))
      sleep "${WATCH_INTERVAL:-60}"
    done
    ;;
  start)
    if svc_ok; then svc_others "$ROOT/coord/watch.sh" "$UNIT"; fi
    if agent_foreign; then
      t "Another project with the same name is already registered at startup: this one is started without registration." >&2
      t "Give it a distinct name (PROJECT_NAME in coord/config.env) to register it too." >&2
      AUTOSTART=off
    fi
    if running && can_autostart && agent_loaded && agent_ours && registered_background; then
      # Inscrit en « Background » : on le retire, puis on le réinscrit en priorité normale ci-dessous. Il repart
      # aussitôt et ne perd rien (chaque passage relit tout).
      launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
      for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 35 36 37 38 39 40; do
        if ! agent_loaded && ! running; then break; fi
        sleep 0.25
      done
    fi
    if running && can_autostart && ! agent_loaded; then
      # Il tourne sans inscription : on l'arrête pour le relancer inscrit.
      # shellcheck disable=SC2046
      kill "$LOOP_PID" $(own_loops all) 2>/dev/null || true
      sleep 1
    fi
    if running; then
      t "Supervisor already running (PID %s)." "$(cat "$PIDFILE")"
      # Unité systemd : refaite sans relancer ; l'environnement retenu vaudra à la prochaine relance.
      if can_autostart && svc_ok && agent_ours; then svc_refresh "$UNIT" "$ROOT/coord/watch.sh" "$LOG" || true; fi
    elif can_autostart; then
      REGISTERED=0
      if svc_ok; then
        if svc_start "$UNIT" "$ROOT/coord/watch.sh" "$LOG"; then REGISTERED=1; fi
      else
        write_plist
        if agent_loaded; then launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true; sleep 1; fi
        for _ in 1 2 3 4; do
          if launchctl bootstrap "$DOMAIN" "$PLIST" 2>/dev/null || agent_loaded; then REGISTERED=1; break; fi
          sleep 2
        done
      fi
      if [ "$REGISTERED" = "1" ] && { wait_running || wait_running; }; then
        t "Supervisor started (PID %s). It will restart on its own when you log in, until coord/watch.sh stop." "$(cat "$PIDFILE")"
      else
        t "Startup registration failed: plain launch." >&2
        if svc_ok; then
          if agent_ours; then svc_stop "$UNIT"; fi
        else
          launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
          rm -f "$PLIST"
        fi
        detached_run
        t "Supervisor started (PID %s)." "$!"
      fi
    else
      detached_run
      t "Supervisor started (PID %s)." "$!"
    fi
    t "Overview: %s" "$COORD_DIR/overview.html"
    svc_unlock
    # Le front est commun à tous les projets : on le démarre s'il ne tourne pas, on ne l'arrête jamais d'ici.
    if [ "${FRONT:-on}" = "on" ] && [ -x "${FRONT_SH:-}" ]; then
      "$FRONT_SH" start || true  # il dit lui-même ce qu'il en est de la déconnexion (linger)
    else
      svc_linger_hint
    fi
    ;;
  stop)
    WAS=0
    LOOPS="$(own_loops all)"  # avant d'en arrêter une : ses doubles se retrouveraient seuls
    if running || { svc_ok && agent_ours && agent_loaded; }; then WAS=1; fi  # unité d'un projet déplacé : son pid ment
    if svc_ok; then svc_others "$ROOT/coord/watch.sh" "$UNIT"; fi
    if agent_ours; then
      if svc_ok; then
        svc_stop "$UNIT"
      else
        if agent_loaded; then launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true; fi
        rm -f "$PLIST"
      fi
    fi
    if noted; then
      kill "$(cat "$PIDFILE")" 2>/dev/null || true
      rm -f "$PIDFILE"
    elif [ -z "$COPY" ]; then
      rm -f "$PIDFILE"
    fi
    for pid in $LOOPS; do kill "$pid" 2>/dev/null || true; done
    if [ "$WAS" = "1" ]; then t "Supervisor stopped. It will not restart on its own."; else t "The supervisor was not running."; fi
    ;;
  status)
    if running; then t "Supervisor running (PID %s)." "$LOOP_PID"; else t "Supervisor stopped."; fi
    if stuck; then t "Automatic restart: unknown, systemd is not answering."
    elif agent_loaded && agent_ours; then t "Automatic restart: active."
    elif [ "$(uname)" = "Linux" ] && ! svc_ok; then t "Automatic restart: not available here (no systemd --user)."
    else t "Automatic restart: inactive."; fi
    ;;
  *)
    echo "usage: coord/watch.sh start | stop | status | once | run" >&2
    exit 1
    ;;
esac
