#!/usr/bin/env bash
# Front de suivi de tous tes projets : une page par projet, lisible sur ce Mac et,
# avec Tailscale, depuis tes autres appareils (ton réseau Tailscale uniquement, jamais public).
# Usage : front.sh start | stop | restart | status | url | forget <projet> | run
# Réglages : fichier config.env du dossier _front voisin
#   FRONT_PORT       port local du front (8765)
#   FRONT_TS_PORT    port publié sur ton réseau Tailscale (8443)
#   FRONT_TAILSCALE  on | off
#   FRONT_ACTIONS    on | off : off remet le front en lecture seule (plus de changement de compte)
#   FRONT_UPDATE_CHECK on | off : off, le front ne regarde plus sur pypi.org si une nouvelle version d'Helie existe
#   FRONT_AUTOSTART  on | off : « start » inscrit aussi le front à l'ouverture de ta session (launchd sur
#                    macOS, unité « systemd --user » sous Linux : service.sh) ; il repart seul après un
#                    redémarrage de l'ordinateur, jusqu'à « stop » (on)
# Ce script n'ajoute et ne retire que SA publication Tailscale ; il ne touche jamais aux autres.
set -euo pipefail
BIN="$(cd "$(dirname "$0")" && pwd)"
FRONT="${HELIE_DATA:-${ORBITE_DATA:-$HOME/.claude-coord/_front}}"  # ORBITE_DATA : ancien nom, encore lu
# FRONT est aussi un réglage de l'installeur (on|off) : si l'environnement en avait un, ce dossier ne doit pas partir
# avec lui vers les programmes que lance le front (l'installeur, quand on ajoute un projet depuis le front).
export -n FRONT 2>/dev/null || true
mkdir -p "$FRONT"
if [ -f "$FRONT/config.env" ]; then
  # shellcheck source=/dev/null
  source "$FRONT/config.env"
fi
# Messages in Helie's language, as in the coord scripts (i18n.sh next to this script; without it, in English).
I18N_CATALOG="$BIN/locales/fr.json"
# Tester avant de charger : sous « set -e », le bash 3.2 de macOS s'arrête sans rien dire sur « . » d'un fichier absent,
# même suivi de « || » (mise à jour en cours, par exemple).
if [ -r "$BIN/i18n.sh" ]; then
  # shellcheck source=/dev/null
  . "$BIN/i18n.sh"
else
  t() { local f="$1"; shift; printf -- "$f\n" "$@"; }
fi
if [ -r "$BIN/service.sh" ]; then  # systemd (Linux)
  # shellcheck source=/dev/null
  . "$BIN/service.sh"
else
  svc_ok() { return 1; }; svc_unreachable() { return 1; }; svc_linger_hint() { :; }; svc_lock() { :; }
fi
PORT="${FRONT_PORT:-8765}"
TS_PORT="${FRONT_TS_PORT:-8443}"
USE_TS="${FRONT_TAILSCALE:-on}"
AUTO="${FRONT_AUTOSTART:-on}"
export FRONT_ACTIONS="${FRONT_ACTIONS:-on}"
export FRONT_UPDATE_CHECK="${FRONT_UPDATE_CHECK:-on}"
LABEL="com.claude-coord.front"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
# Priorité normale : en « Background », macOS bride le front et tout ce qu'il lance (claude agents passait
# de 0,2 s à 2 à 20 s sur un Mac chargé). Une inscription plus ancienne est refaite par « restart », ou par
# « start » quand le front ne répond pas ; sinon « start » la corrige sur disque, sans interrompre le front.
PROCESS_TYPE="Standard"
DOMAIN="gui/$(id -u)"
UNIT="helie-front"
PIDFILE="$FRONT/front.pid"
LOG="$FRONT/front.log"
LOCAL="http://127.0.0.1:$PORT"
case "$PORT$TS_PORT" in *[!0-9]*) t "FRONT_PORT and FRONT_TS_PORT must be numbers." >&2; exit 1 ;; esac

TS=""
if command -v tailscale >/dev/null 2>&1; then
  TS="$(command -v tailscale)"
elif [ -x /Applications/Tailscale.app/Contents/MacOS/Tailscale ]; then
  TS=/Applications/Tailscale.app/Contents/MacOS/Tailscale
fi

# La ligne de commande d'un pid : /proc quand il se lit, sinon ps (en UTF-8 : sinon macOS maquille les accents).
cmd_of() {
  if [ -r "/proc/$1/cmdline" ]; then tr '\0' ' ' < "/proc/$1/cmdline" 2>/dev/null
  else LC_ALL=en_US.UTF-8 ps -ww -o command= -p "$1" 2>/dev/null; fi
}
# Un fichier pid périmé peut désigner un autre programme : sa commande doit être celle du front (le pid est écrit
# avant exec). Commande illisible : on s'en tient à kill -0.
running() {
  local pid cmd
  [ -f "$PIDFILE" ] || return 1
  pid="$(cat "$PIDFILE")"
  kill -0 "$pid" 2>/dev/null || return 1
  cmd="$(cmd_of "$pid")" || true
  case "$cmd" in ''|*/front.py*|*"/front.sh run"*) return 0 ;; esac
  return 1
}
has_launchd() { [ "$(uname)" = "Darwin" ] && command -v launchctl >/dev/null 2>&1; }
# The registration at login is shared by every front of this user (same label). Only the real front, on the data
# folder of the system's user directory (not HOME, which a test can change), registers or touches it. A front on
# another folder (HELIE_DATA: a test, a sandbox) runs as a plain process: what it launches inherits HELIE_DATA, and
# it can neither restart nor stop the real one. Same rule as the accounts (accounts.unsafe_for_writes).
REAL_FRONT="$(python3 -c 'import os, pwd; print(pwd.getpwuid(os.getuid()).pw_dir)' 2>/dev/null || true)/.claude-coord/_front"
own_data() { [ "$(cd "$FRONT" 2>/dev/null && pwd -P)" = "$(cd "$REAL_FRONT" 2>/dev/null && pwd -P)" ]; }
can_autostart() { [ "$AUTO" = "on" ] && { has_launchd || svc_ok; } && own_data; }
# agent_* : l'inscription à l'ouverture de session, launchd ou unité systemd.
agent_loaded() {
  if svc_ok; then svc_live "$UNIT"; return; fi
  has_launchd && launchctl print "$DOMAIN/$LABEL" >/dev/null 2>&1
}
# L'inscription existante lance-t-elle bien CE script ? On ne touche jamais à celle d'une autre installation.
# Les chemins sont comparés une fois résolus : le script est souvent appelé par un lien (~/.claude-coord/_bin
# vers le dépôt) alors que l'inscription nomme le dépôt, ou l'inverse. Inscription illisible : comparaison du texte.
agent_ours() {
  own_data || return 1
  if svc_ok; then svc_ours "$UNIT" "$BIN/front.sh"; return; fi
  [ -f "$PLIST" ] || return 1
  local rc=0
  python3 - "$PLIST" "$BIN/front.sh" <<'__PY__' || rc=$?
import os, plistlib, sys
try:
    with open(sys.argv[1], "rb") as f:
        args = plistlib.load(f).get("ProgramArguments") or []
except Exception:
    sys.exit(2)
me = os.path.realpath(sys.argv[2])
sys.exit(0 if any(isinstance(a, str) and os.path.realpath(a) == me for a in args) else 1)
__PY__
  if [ "$rc" = 2 ]; then grep -q -F "$BIN/front.sh" "$PLIST"; return; fi
  return "$rc"
}
agent_foreign() {
  if svc_ok; then svc_known "$UNIT" && ! agent_ours; return; fi
  [ -f "$PLIST" ] && ! agent_ours
}
stuck() { own_data && svc_unreachable "$UNIT" "$BIN/front.sh"; }
wait_answers() {
  for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24; do
    if answers; then return 0; fi
    sleep 0.25
  done
  return 1
}
wait_answers_long() { wait_answers || wait_answers || wait_answers; }

write_plist() { # inscription à l'ouverture de session
  mkdir -p "$HOME/Library/LaunchAgents"
  python3 - "$PLIST" "$LABEL" "$BIN" "$LOG" "$PATH" "$PROCESS_TYPE" <<'__PY__'
import plistlib, sys
plist, label, bindir, log, path, kind = sys.argv[1:7]
data = {
    "Label": label,
    "ProgramArguments": ["/bin/bash", bindir + "/front.sh", "run"],
    "EnvironmentVariables": {"PATH": path, "LANG": "en_US.UTF-8", "PYTHONIOENCODING": "utf-8"},
    "RunAtLoad": True,
    "KeepAlive": True,
    "ThrottleInterval": 30,
    "ProcessType": kind,
    "StandardOutPath": log,
    "StandardErrorPath": log,
}
with open(plist, "wb") as f:
    plistlib.dump(data, f)
__PY__
}
plist_current() { # l'inscription, sur disque et chargée, a-t-elle la priorité de cette version ?
  local loaded
  loaded="$(launchctl print "$DOMAIN/$LABEL" 2>/dev/null || true)"
  case "$loaded" in *"spawn type = background"*) return 1 ;; esac
  python3 - "$PLIST" "$PROCESS_TYPE" <<'__PY__'
import plistlib, sys
try:
    with open(sys.argv[1], "rb") as f:
        same = plistlib.load(f).get("ProcessType") == sys.argv[2]
except Exception:
    same = False
sys.exit(0 if same else 1)
__PY__
}
fix_plist() { # met la priorité de cette version dans l'inscription, sans toucher au reste (dont le PATH retenu)
  python3 - "$PLIST" "$PROCESS_TYPE" <<'__PY__'
import os, plistlib, sys
plist, kind = sys.argv[1:3]
try:
    with open(plist, "rb") as f:
        data = plistlib.load(f)
    data["ProcessType"] = kind
    with open(plist + ".tmp", "wb") as f:
        plistlib.dump(data, f)
    os.replace(plist + ".tmp", plist)
except Exception:
    sys.exit(1)
__PY__
}
reload_agent() { # fait relire l'inscription à launchd : le front redémarre avec elle
  # Le retrait et la réinscription se font dans un processus à part, dans sa propre session : lancé par le front
  # lui-même (installeur ouvert depuis la page), ce script s'arrête avec lui au retrait, et le front ne
  # repartirait plus. Essayé : le processus à part survit au retrait et réinscrit le front.
  python3 - "$DOMAIN" "$LABEL" "$PLIST" <<'__PY__'
import subprocess, sys
script = r'''
launchctl bootout "$1/$2" 2>/dev/null
i=0
while launchctl print "$1/$2" >/dev/null 2>&1 && [ "$i" -lt 40 ]; do sleep 0.25; i=$((i + 1)); done
for _ in 1 2 3 4; do
  launchctl bootstrap "$1" "$3" 2>/dev/null && exit 0
  launchctl print "$1/$2" >/dev/null 2>&1 && exit 0
  sleep 2
done
exit 1
'''
r = subprocess.run(["/bin/sh", "-c", script, "reload"] + sys.argv[1:4], start_new_session=True,
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
sys.exit(r.returncode)
__PY__
}
wake_agent() { # relance le front inscrit ; si son inscription date d'avant la priorité normale, la refait
  # systemd : relance directe, même demandée par le front (mise à jour depuis la page), grâce à KillMode=process.
  if svc_ok; then svc_start "$UNIT" "$BIN/front.sh" "$LOG" || true; return 0; fi
  if plist_current || ! fix_plist; then
    launchctl kickstart -k "$DOMAIN/$LABEL" >/dev/null 2>&1 || true
  elif reload_agent; then
    t "Startup registration updated: the front now runs at normal priority."
  else
    t "Updating the startup registration failed." >&2
  fi
}
answers() { # sans curl (certaines installations Linux), python3 lit la même chose
  if command -v curl >/dev/null 2>&1; then
    curl -sS -m 2 -D - -o /dev/null "$LOCAL/healthz" 2>/dev/null | grep -qi '^x-coord-front'
    return
  fi
  python3 - "$LOCAL/healthz" <<'__PY__' 2>/dev/null
import sys, urllib.error, urllib.request
try:
    r = urllib.request.build_opener(urllib.request.ProxyHandler({})).open(sys.argv[1], timeout=2)
except urllib.error.HTTPError as exc:
    r = exc
sys.exit(0 if "x-coord-front" in r.headers else 1)
__PY__
}

other_account() { # le port est celui du front d'un autre compte de l'ordinateur (voir turn_away dans front.py)
  python3 - "$LOCAL/healthz" <<'__PY__' 2>/dev/null
import sys, urllib.error, urllib.request
try:
    urllib.request.build_opener(urllib.request.ProxyHandler({})).open(sys.argv[1], timeout=2)
except urllib.error.HTTPError as exc:
    sys.exit(0 if "x-coord-other" in exc.headers else 1)
except Exception:
    pass
sys.exit(1)
__PY__
}
free_port() { # le premier port libre après le nôtre
  python3 - "$PORT" <<'__PY__' 2>/dev/null || echo $((PORT + 1))
import socket, sys
for port in range(int(sys.argv[1]) + 1, int(sys.argv[1]) + 50):
    with socket.socket() as s:
        try:
            s.bind(("127.0.0.1", port))
        except OSError:
            continue
    print(port)
    sys.exit(0)
sys.exit(1)
__PY__
}
say_other_account() {
  # D'abord « stop » : il retire la publication Tailscale de l'ancien port, qui mènerait sinon au front de l'autre compte.
  t "Port %s serves the front of another account on this computer. Run helie front stop, write %s in %s/config.env in place of the FRONT_PORT line, then run helie refresh (it forbids the new port to your sessions) and helie front start." "$PORT" "FRONT_PORT='$(free_port)'" "$FRONT" >&2
}

ts_info() { # affiche « <état> <adresse> » ; état : absent, hors-ligne, libre, nous, autre
  if [ -z "$TS" ]; then echo "absent -"; return; fi
  python3 - "$TS" "$TS_PORT" "$LOCAL" <<'__PY__'
import json, subprocess, sys
ts, port, local = sys.argv[1:4]

def js(args):
    try:
        r = subprocess.run([ts] + args, capture_output=True, timeout=10)
        return json.loads(r.stdout.decode("utf-8", "replace") or "{}")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None

st = js(["status", "--json"])
if not st or st.get("BackendState") != "Running":
    print("hors-ligne -")
    sys.exit(0)
dns = ((st.get("Self") or {}).get("DNSName") or "").rstrip(".")
url = ("https://%s:%s/" % (dns, port)) if dns else "-"
cfg = js(["serve", "status", "--json"]) or {}
state = "libre"
for host, web in (cfg.get("Web") or {}).items():
    if host.rsplit(":", 1)[-1] != port:
        continue
    handlers = web.get("Handlers") or {}
    root = handlers.get("/") or {}
    state = "nous" if len(handlers) == 1 and root.get("Proxy") == local else "autre"
if state == "libre" and port in (cfg.get("TCP") or {}):
    state = "autre"
print(state, url)
__PY__
}

ts_run() { # lance une commande tailscale sans jamais rester bloqué
  local rc=0
  python3 - "$TS" "$@" <<'__PY__' || rc=$?
import subprocess, sys
try:
    r = subprocess.run(sys.argv[1:], capture_output=True, timeout=25)
    out = (r.stdout + r.stderr).decode("utf-8", "replace").strip()
    if r.returncode != 0 and out:
        print(out)
    sys.exit(r.returncode)
except subprocess.TimeoutExpired as exc:
    out = ((exc.stdout or b"") + (exc.stderr or b"")).decode("utf-8", "replace").strip()
    if out:
        print(out)
    sys.exit(124)  # le message vient du bash, dans la langue d'Helie
__PY__
  if [ "$rc" = 124 ]; then
    t "Tailscale didn't answer within 25 seconds. If it asks for an activation (Serve or HTTPS), open the link above, then run this again."
    return 1
  fi
  return "$rc"
}

write_identity() { # note ton utilisateur et ton nom Tailscale : le changement de compte leur est réservé
  if [ -z "$TS" ] || [ "$USE_TS" != "on" ]; then return 0; fi
  python3 - "$TS" "$FRONT/identity.json" <<'__PY__'
import json, os, subprocess, sys
ts, path = sys.argv[1:3]
try:
    r = subprocess.run([ts, "status", "--json"], capture_output=True, timeout=10)
    st = json.loads(r.stdout.decode("utf-8", "replace") or "{}")
except (OSError, ValueError, subprocess.TimeoutExpired):
    sys.exit(0)
me = st.get("Self") or {}
owner = ((st.get("User") or {}).get(str(me.get("UserID"))) or {}).get("LoginName") or ""
dns = (me.get("DNSName") or "").rstrip(".")
if not (owner or dns):
    sys.exit(0)
tmp = path + ".tmp"
with open(tmp, "w", encoding="utf-8") as f:
    json.dump({"owner": owner, "dns": dns}, f)
os.replace(tmp, path)
__PY__
}

still_ours() { kill -0 $$ 2>/dev/null && [ "$(cat "$PIDFILE" 2>/dev/null)" = "$$" ]; }  # pour « run » : le front vit
publish() { # publie sur Tailscale si son port est libre ; échoue seulement si Tailscale n'est pas encore connecté
  # publish run : sauf si le front de ce « run » s'est arrêté pendant que Tailscale répondait
  if [ "$USE_TS" != "on" ] || [ -z "$TS" ]; then return 0; fi
  read -r state _url < <(ts_info)
  case "$state" in
    libre)      if [ "${1:-}" != "run" ] || still_ours; then ts_run serve --bg --https="$TS_PORT" "$LOCAL" || true; fi
                # « stop » passé pendant ce temps (il efface front.pid) : la publication mènerait à un port libre.
                if [ "${1:-}" = "run" ] && [ ! -f "$PIDFILE" ]; then ts_run serve --https="$TS_PORT" off || true; fi ;;
    hors-ligne) return 1 ;;
  esac
  return 0
}

show() {
  if answers; then t "Front running on this computer: %s/" "$LOCAL"; else t "Front stopped."; fi
  if stuck; then t "Automatic restart: unknown, systemd is not answering."
  elif agent_loaded && agent_ours; then t "Automatic restart: active."
  elif [ "$(uname)" = "Linux" ] && ! svc_ok; then t "Automatic restart: not available here (no systemd --user)."
  else t "Automatic restart: inactive."; fi
  if [ "$USE_TS" != "on" ]; then t "Tailscale publication turned off (FRONT_TAILSCALE)."; return; fi
  read -r state url < <(ts_info)
  case "$state" in
    nous)       t "From your Tailscale devices: %s" "$url" ;;
    libre)      t "Not published on Tailscale yet (front.sh start does it)." ;;
    autre)      t "Tailscale port %s is already used for something else: change FRONT_TS_PORT in %s/config.env." "$TS_PORT" "$FRONT" ;;
    hors-ligne) t "Tailscale isn't connected: the front can only be read on this computer." ;;
    absent)     t "Tailscale not found: the front can only be read on this computer." ;;
  esac
}

case "${1:-status}" in
  start|stop|restart)
    if stuck; then
      t "systemd is not answering, so nothing was changed, although %s is registered. Run this again from a normal login (su - user)." "$SVC_DIR/$UNIT.service" >&2
      exit 1
    fi
    svc_lock "$UNIT"
    ;;
esac

case "${1:-status}" in
  run)
    # Mode au premier plan, pour le lancement à l'ouverture de session.
    echo $$ > "$PIDFILE"
    # Au démarrage du Mac, Tailscale peut ne pas être encore connecté : on réessaie quelques minutes.
    ( for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do
        # Front arrêté ou remplacé : la boucle finit avec lui (l'unité ne la tue pas, KillMode=process).
        if ! still_ours; then break; fi
        if publish run; then write_identity || true; break; fi
        sleep 20
      done ) &
    exec python3 "$BIN/front.py" "$PORT"
    ;;
  start)
    if agent_foreign; then
      t "Another front is already registered at the start of your session: this one is started without registration." >&2
      AUTO=off
    fi
    if can_autostart; then
      if agent_loaded && agent_ours; then
        # Déjà inscrit : s'il ne répond pas, on le relance (en refaisant une inscription d'avant la priorité
        # normale). S'il répond, on ne l'interrompt pas (seul « restart » le fait) : on corrige seulement son
        # inscription sur disque, qui vaudra à la prochaine ouverture de session.
        if ! answers; then
          wake_agent
          wait_answers_long || true
        elif svc_ok; then
          svc_refresh "$UNIT" "$BIN/front.sh" "$LOG" || true  # l'environnement retenu vaudra à la prochaine relance
        elif ! plist_current; then
          fix_plist || true
        fi
      fi
      if ! agent_loaded || ! agent_ours; then
        # Pas (ou plus) inscrit : on arrête une éventuelle instance simple, puis on inscrit.
        if running; then kill "$(cat "$PIDFILE")" 2>/dev/null || true; sleep 1; fi
        REGISTERED=0
        if svc_ok; then
          if svc_start "$UNIT" "$BIN/front.sh" "$LOG"; then REGISTERED=1; fi
        else
          write_plist
          for _ in 1 2 3 4; do
            if launchctl bootstrap "$DOMAIN" "$PLIST" 2>/dev/null || agent_loaded; then REGISTERED=1; break; fi
            sleep 2
          done
        fi
        if [ "$REGISTERED" = "1" ]; then
          wait_answers_long || true
        else
          t "Startup registration failed: plain start, without automatic restart." >&2
          if svc_ok; then
            if agent_ours; then svc_stop "$UNIT"; fi
          else
            rm -f "$PLIST"
          fi
        fi
      fi
    fi
    if ! answers; then
      if agent_loaded && agent_ours; then
        if other_account; then say_other_account; exit 1; fi
        t "The front is registered but not answering: port %s may be taken. See %s." "$PORT" "$LOG" >&2
        exit 1
      fi
      if running; then kill "$(cat "$PIDFILE")" 2>/dev/null || true; sleep 1; fi
      # Dans sa propre session, comme le superviseur : ce qui tue le groupe de l'appelant ne l'emporte pas.
      # setsid puis exec : même pid, celui noté dans front.pid.
      nohup python3 -c 'import os, sys
try:
    os.setsid()
except OSError:
    pass
os.execv(sys.executable, [sys.executable] + sys.argv[1:])' "$BIN/front.py" "$PORT" >> "$LOG" 2>&1 9>&- &
      echo $! > "$PIDFILE"
      if ! wait_answers; then
        if other_account; then say_other_account; exit 1; fi
        t "The front doesn't start: port %s may be taken. See %s, or change FRONT_PORT in %s/config.env, then run helie refresh." "$PORT" "$LOG" "$FRONT" >&2
        exit 1
      fi
    fi
    publish || true
    write_identity || true
    show
    svc_linger_hint
    ;;
  restart)
    # Recharge le programme du front (après une mise à jour), sans toucher à la publication Tailscale.
    if agent_loaded && agent_ours; then
      wake_agent
      sleep 1
      wait_answers_long || true
    elif running; then
      kill "$(cat "$PIDFILE")" 2>/dev/null || true
      sleep 1
    fi
    exec /bin/bash "$BIN/front.sh" start
    ;;
  stop)
    if agent_ours; then
      if svc_ok; then
        svc_stop "$UNIT"
      else
        if agent_loaded; then launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true; fi
        rm -f "$PLIST"
      fi
    fi
    # Avant de regarder Tailscale : une publication en cours (voir publish run) sait alors qu'elle doit se retirer.
    if running; then kill "$(cat "$PIDFILE")" 2>/dev/null || true; fi
    rm -f "$PIDFILE"
    if [ -n "$TS" ]; then
      read -r state _url < <(ts_info)
      if [ "$state" = "nous" ]; then
        ts_run serve --https="$TS_PORT" off || true
        t "Tailscale publication of the front removed."
      fi
    fi
    if [ -f "$BIN/autoswitch.py" ] && python3 "$BIN/autoswitch.py" stop; then
      t "Automatic switching stopped (it resumes at the next start of the front if it is turned on)."
    fi
    t "Front stopped. It won't start again by itself."
    ;;
  status|url)
    show
    ;;
  forget)
    NAME="${2:-}"
    if [ -z "$NAME" ]; then t "usage: front.sh forget <project>" >&2; exit 1; fi
    REG="$FRONT/projects.tsv"
    if [ -f "$REG" ]; then
      TMP="$(mktemp)"
      awk -F '\t' -v n="$NAME" '$1 != n' "$REG" > "$TMP"
      mv "$TMP" "$REG"
    fi
    t "Project %s removed from the front (its files are not touched)." "$NAME"
    ;;
  *)
    t "usage: front.sh start | stop | restart | status | url | forget <project> | run" >&2
    exit 1
    ;;
esac
