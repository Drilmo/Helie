#!/usr/bin/env bash
# Front de suivi de tous tes projets : une page par projet, lisible sur ce Mac et,
# avec Tailscale, depuis tes autres appareils (ton réseau Tailscale uniquement, jamais public).
# Usage : front.sh start | stop | restart | status | url | forget <projet> | run
# Réglages : fichier config.env du dossier _front voisin
#   FRONT_PORT       port local du front (8765)
#   FRONT_TS_PORT    port publié sur ton réseau Tailscale (8443)
#   FRONT_TAILSCALE  on | off
#   FRONT_ACTIONS    on | off : off remet le front en lecture seule (plus de changement de compte)
#   FRONT_AUTOSTART  on | off : « start » inscrit aussi le front à l'ouverture de ta session
#                    (launchd sur macOS, unit systemd utilisateur sous Linux) ; il repart seul
#                    après un redémarrage, jusqu'à « stop » (on)
# Ce script n'ajoute et ne retire que SA publication Tailscale ; il ne touche jamais aux autres.
set -euo pipefail
BIN="$(cd "$(dirname "$0")" && pwd)"
FRONT="${HELIE_DATA:-${ORBITE_DATA:-$HOME/.claude-coord/_front}}"  # ORBITE_DATA : ancien nom, encore lu
mkdir -p "$FRONT"
if [ -f "$FRONT/config.env" ]; then
  # shellcheck source=/dev/null
  source "$FRONT/config.env"
fi
# Messages in Helie's language, as in the coord scripts (i18n.sh next to this script; without it, in English).
I18N_CATALOG="$BIN/locales/fr.json"
# shellcheck source=/dev/null
. "$BIN/i18n.sh" 2>/dev/null || t() { local f="$1"; shift; printf -- "$f\n" "$@"; }
PORT="${FRONT_PORT:-8765}"
TS_PORT="${FRONT_TS_PORT:-8443}"
USE_TS="${FRONT_TAILSCALE:-on}"
AUTO="${FRONT_AUTOSTART:-on}"
export FRONT_ACTIONS="${FRONT_ACTIONS:-on}"
LABEL="com.claude-coord.front"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
UNIT="$LABEL.service"
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
UNITFILE="$UNIT_DIR/$UNIT"
# Priorité normale : en « Background », macOS bride le front et tout ce qu'il lance (claude agents passait
# de 0,2 s à 2 à 20 s sur un Mac chargé). Une inscription plus ancienne est refaite par « restart », ou par
# « start » quand le front ne répond pas ; sinon « start » la corrige sur disque, sans interrompre le front.
PROCESS_TYPE="Standard"
DOMAIN="gui/$(id -u)"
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

running() { [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; }
has_launchd() { [ "$(uname)" = "Darwin" ] && command -v launchctl >/dev/null 2>&1; }
has_systemd() { [ "$(uname)" = "Linux" ] && command -v systemctl >/dev/null 2>&1; }
# The registration at login is shared by every front of this user (same label). Only the real front, on the data
# folder of the system's user directory (not HOME, which a test can change), registers or touches it. A front on
# another folder (HELIE_DATA: a test, a sandbox) runs as a plain process: what it launches inherits HELIE_DATA, and
# it can neither restart nor stop the real one. Same rule as the accounts (accounts.unsafe_for_writes).
REAL_FRONT="$(python3 -c 'import os, pwd; print(pwd.getpwuid(os.getuid()).pw_dir)' 2>/dev/null || true)/.claude-coord/_front"
own_data() { [ "$(cd "$FRONT" 2>/dev/null && pwd -P)" = "$(cd "$REAL_FRONT" 2>/dev/null && pwd -P)" ]; }
can_autostart() { [ "$AUTO" = "on" ] && { has_launchd || has_systemd; } && own_data; }
agent_loaded() {
  if has_launchd; then
    launchctl print "$DOMAIN/$LABEL" >/dev/null 2>&1
  elif has_systemd; then
    systemctl --user is-active "$UNIT" >/dev/null 2>&1
  else
    return 1
  fi
}
# L'inscription existante lance-t-elle bien CE script ? On ne touche jamais à celle d'une autre installation.
# Les chemins sont comparés une fois résolus : le script est souvent appelé par un lien (~/.claude-coord/_bin
# vers le dépôt) alors que l'inscription nomme le dépôt, ou l'inverse. Inscription illisible : comparaison du texte.
agent_ours() {
  own_data || return 1
  if has_systemd; then
    [ -f "$UNITFILE" ] || return 1
    local rc=0
    python3 - "$UNITFILE" "$BIN/front.sh" <<'__PY__' || rc=$?
import os, shlex, sys
try:
    args = []
    with open(sys.argv[1], encoding="utf-8") as f:
        for line in f:
            if line.startswith("ExecStart="):
                args = shlex.split(line.split("=", 1)[1])
                break
except Exception:
    sys.exit(2)
me = os.path.realpath(sys.argv[2])
sys.exit(0 if any(os.path.realpath(a) == me for a in args) else 1)
__PY__
    if [ "$rc" = 2 ]; then grep -q -F "$BIN/front.sh" "$UNITFILE"; return; fi
    return "$rc"
  fi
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
  if has_systemd; then [ -f "$UNITFILE" ] && ! agent_ours
  else [ -f "$PLIST" ] && ! agent_ours; fi
}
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
write_unit_to() { # $1 : le fichier de l'unit à écrire (l'inscription systemd, pendant de la plist)
  mkdir -p "$(dirname "$1")"
  python3 - "$1" "$BIN" "$LOG" "$PATH" "${LANG:-en_US.UTF-8}" <<'__PY__'
import os, sys
target, bindir, log, path, lang = sys.argv[1:6]

def esc(v):  # « % » ouvre un spécificateur systemd : il s'écrit doublé
    return v.replace("%", "%%")

def arg(v):
    v = esc(v)
    if any(c in v for c in ' \t"'):
        return '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return v

lines = [
    "[Unit]",
    "Description=Helie tracking front",
    "After=network.target",
    "",
    "[Service]",
    "ExecStart=" + " ".join(arg(a) for a in ("/bin/bash", bindir + "/front.sh", "run")),
    "Environment=PATH=" + esc(path),
    "Environment=LANG=" + esc(lang),
    "Environment=PYTHONIOENCODING=utf-8",
    "Restart=always",
    "RestartSec=30",
    "StandardOutput=append:" + esc(log),
    "StandardError=append:" + esc(log),
    "",
    "[Install]",
    "WantedBy=default.target",
    "",
]
tmp = target + ".tmp"
with open(tmp, "w", encoding="utf-8") as f:
    f.write("\n".join(lines))
os.replace(tmp, target)
__PY__
}
write_unit() { write_unit_to "$UNITFILE"; }
write_registration() {
  if has_systemd; then write_unit; else write_plist; fi
}
registration_current() { # l'inscription sur disque est-elle déjà celle de cette version ?
  if has_systemd; then
    # Comme fix_plist garde le PATH retenu, la comparaison ignore les lignes Environment= : seul
    # le reste (ExecStart, redémarrage, journal) dit si l'inscription est de cette version.
    local tmp
    tmp="$(mktemp)"
    if write_unit_to "$tmp"; then
      python3 - "$tmp" "$UNITFILE" <<'__PY__'
import sys
def kept(path):
    try:
        with open(path, encoding="utf-8") as f:
            return [l for l in f if not l.startswith("Environment=")]
    except OSError:
        return None
sys.exit(0 if kept(sys.argv[1]) == kept(sys.argv[2]) else 1)
__PY__
      local rc=$?
      rm -f "$tmp"
      return "$rc"
    fi
    rm -f "$tmp"
    return 1
  fi
  plist_current
}
fix_registration() { # met l'inscription sur disque à jour, sans redémarrer le front en cours
  if has_systemd; then
    write_unit || return 1
    systemctl --user daemon-reload >/dev/null 2>&1 || true
    return 0
  fi
  fix_plist
}
load_agent() { # charge l'inscription et démarre le front avec elle
  if has_launchd; then
    local _try
    for _try in 1 2 3 4; do
      if launchctl bootstrap "$DOMAIN" "$PLIST" 2>/dev/null || agent_loaded; then return 0; fi
      sleep 2
    done
    return 1
  elif has_systemd; then
    systemctl --user daemon-reload >/dev/null 2>&1 || return 1
    systemctl --user enable --now "$UNIT" >/dev/null 2>&1 || systemctl --user start "$UNIT" >/dev/null 2>&1 || return 1
    agent_loaded
    return $?
  fi
  return 1
}
unload_agent() {
  if has_launchd; then
    launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
  elif has_systemd; then
    systemctl --user disable --now "$UNIT" >/dev/null 2>&1 || true
  fi
}
remove_registration() { # retire l'inscription (le front ne repartira plus seul)
  unload_agent
  rm -f "$PLIST" "$UNITFILE"
  if has_systemd; then systemctl --user daemon-reload >/dev/null 2>&1 || true; fi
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
  if has_systemd; then
    # Relancé par le front lui-même, ce restart le tue en route : le travail est déjà confié au
    # gestionnaire systemd, qui le mène à bout ; l'échec du client ici ne veut rien dire.
    systemctl --user daemon-reload >/dev/null 2>&1 || true
    systemctl --user restart "$UNIT" >/dev/null 2>&1 || true
    return 0
  fi
  if plist_current || ! fix_plist; then
    launchctl kickstart -k "$DOMAIN/$LABEL" >/dev/null 2>&1 || true
  elif reload_agent; then
    t "Startup registration updated: the front now runs at normal priority."
  else
    t "Updating the startup registration failed." >&2
  fi
}
answers() { curl -sS -m 2 -D - -o /dev/null "$LOCAL/healthz" 2>/dev/null | grep -qi '^x-coord-front'; }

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

publish() { # publie sur Tailscale si son port est libre ; échoue seulement si Tailscale n'est pas encore connecté
  if [ "$USE_TS" != "on" ] || [ -z "$TS" ]; then return 0; fi
  read -r state _url < <(ts_info)
  case "$state" in
    libre)      ts_run serve --bg --https="$TS_PORT" "$LOCAL" || true ;;
    hors-ligne) return 1 ;;
  esac
  return 0
}

show() {
  if answers; then t "Front running on this machine: %s/" "$LOCAL"; else t "Front stopped."; fi
  if agent_loaded && agent_ours; then t "Automatic restart: active."; else t "Automatic restart: inactive."; fi
  if [ "$USE_TS" != "on" ]; then t "Tailscale publication turned off (FRONT_TAILSCALE)."; return; fi
  read -r state url < <(ts_info)
  case "$state" in
    nous)       t "From your Tailscale devices: %s" "$url" ;;
    libre)      t "Not published on Tailscale yet (front.sh start does it)." ;;
    autre)      t "Tailscale port %s is already used for something else: change FRONT_TS_PORT in %s/config.env." "$TS_PORT" "$FRONT" ;;
    hors-ligne) t "Tailscale isn't connected: the front can only be read on this machine." ;;
    absent)     t "Tailscale not found: the front can only be read on this machine." ;;
  esac
}

case "${1:-status}" in
  run)
    # Mode au premier plan, pour le lancement à l'ouverture de session.
    echo $$ > "$PIDFILE"
    # Au démarrage du Mac, Tailscale peut ne pas être encore connecté : on réessaie quelques minutes.
    ( for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do
        if publish; then write_identity || true; break; fi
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
        elif ! registration_current; then
          fix_registration || true
        fi
      fi
      if ! agent_loaded || ! agent_ours; then
        # Pas (ou plus) inscrit : on arrête une éventuelle instance simple, puis on inscrit.
        if running; then kill "$(cat "$PIDFILE")" 2>/dev/null || true; sleep 1; fi
        write_registration
        if load_agent; then
          wait_answers_long || true
        else
          t "Startup registration failed: plain start, without automatic restart." >&2
          remove_registration
        fi
      fi
    fi
    if ! answers; then
      if agent_loaded && agent_ours; then
        t "The front is registered but not answering: port %s may be taken. See %s." "$PORT" "$LOG" >&2
        exit 1
      fi
      if running; then kill "$(cat "$PIDFILE")" 2>/dev/null || true; sleep 1; fi
      nohup python3 "$BIN/front.py" "$PORT" >> "$LOG" 2>&1 &
      echo $! > "$PIDFILE"
      if ! wait_answers; then
        t "The front doesn't start: port %s may be taken. See %s, or change FRONT_PORT in %s/config.env." "$PORT" "$LOG" "$FRONT" >&2
        exit 1
      fi
    fi
    publish || true
    write_identity || true
    show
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
      remove_registration
    fi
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
    if running; then kill "$(cat "$PIDFILE")" 2>/dev/null || true; fi
    rm -f "$PIDFILE"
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
