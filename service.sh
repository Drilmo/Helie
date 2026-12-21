# Linux : démarrage automatique par les unités « systemd --user », et blocage de la mise en veille. Chargé par front.sh
# et coord/watch.sh, à côté de i18n.sh (la fonction t vient d'eux) ; sous macOS, svc_ok répond non et rien ne change.
#   svc_ok                        « systemctl --user » répond-il ici ?
#   svc_ours U SCRIPT             l'unité U que connaît systemd lance-t-elle SCRIPT ?   svc_known U : systemd la connaît-il ?
#   svc_unreachable U SCRIPT      l'unité de SCRIPT est sur disque, mais « systemctl --user » ne répond pas
#   svc_others SCRIPT U           retire les autres unités qui lancent SCRIPT            svc_lock NOM, svc_unlock
#   svc_live U                    l'unité tourne, ou va être relancée
#   svc_refresh U SCRIPT LOG      (ré)écrit et inscrit l'unité, sans rien relancer      svc_start : puis la (re)lance
#   svc_stop U                    arrête, désinscrit et retire l'unité
#   svc_linger_hint               depuis une session SSH sans « linger » : le dit
#   svc_keep_awake PID            demande de ne pas mettre en veille tant que PID vit
SVC_DIR="$HOME/.config/systemd/user"
SVC_OK=""
svc_ok() {
  if [ -z "$SVC_OK" ]; then
    SVC_OK=no
    if [ "$(uname)" = "Linux" ] && command -v systemctl >/dev/null 2>&1; then
      # Sans session (su, docker exec, cron), la variable manque, ou reste celle d'un autre compte (su sans tiret),
      # alors que notre bus existe.
      local run="/run/user/$(id -u)"
      if ! [ -O "${XDG_RUNTIME_DIR:-}/bus" ] && [ -O "$run/bus" ]; then export XDG_RUNTIME_DIR="$run"; fi
      if timeout 5 systemctl --user show -p Version >/dev/null 2>&1; then SVC_OK=yes; fi
    fi
  fi
  [ "$SVC_OK" = "yes" ]
}
# Le fichier de l'unité selon systemd, et non selon HOME : on ne touche jamais à celle d'une autre installation.
svc_file() { systemctl --user show -p FragmentPath --value "$1.service" 2>/dev/null || true; }
svc_known() { [ -f "$(svc_file "$1")" ]; }
svc_script() { sed -n 's/^# script: //p' "$1" 2>/dev/null || true; }
# Le fichier d'unité lance SCRIPT, ou un script qui n'existe plus (projet déplacé) : il n'est alors à personne
# d'autre, « start » le reprend et « stop » le retire.
svc_names() { # svc_names <fichier d'unité> <script>
  local script
  script="$(svc_script "$1")"
  [ -n "$script" ] || return 1
  [ "$script" = "$2" ] || [ "$script" -ef "$2" ] || [ ! -e "$script" ]  # -ef : le même fichier, liens résolus
}
svc_ours() {
  local file
  file="$(svc_file "$1")"
  [ -f "$file" ] && svc_names "$file" "$2"
}
# Alors on ne touche à rien : une instance simple lancée à côté de l'unité ferait doublon. Sauf si systemd ne dirige
# pas cette machine (conteneur, WSL sans systemd) : aucune unité ne peut y tourner. (SVC_BOOTED : pour les tests.)
svc_unreachable() {
  [ "$(uname)" = "Linux" ] && [ -d "${SVC_BOOTED:-/run/systemd/system}" ] && ! svc_ok && svc_names "$SVC_DIR/$1.service" "$2"
}
svc_live() {
  case "$(systemctl --user is-active "$1.service" 2>/dev/null || true)" in active|activating|reloading) return 0 ;; esac
  return 1
}
# L'unité, et à part son environnement (un « drop-in ») : PATH, proxy, certificats, agent SSH et langue du terminal.
# Ce second fichier n'est récrit que depuis un terminal (et jamais pour perdre claude, plus bas) : relancé par le
# front ou par une unité, ce script n'a qu'un environnement appauvri, qui ne doit pas remplacer celui retenu. Il peut
# contenir le mot de passe d'un proxy.
svc_write() { # svc_write <unité> <script> <journal>
  local typed=0
  if [ -t 0 ]; then typed=1; fi
  python3 - "$SVC_DIR/$1.service" "$2" "$3" "$typed" <<'__PY__'
import os, shutil, sys
unit, script, log, typed = sys.argv[1:5]


def percent(s):  # « % » introduit un raccourci de systemd
    return s.replace("%", "%%")


def quoted(s):
    return '"%s"' % percent(s).replace("\\", "\\\\").replace('"', '\\"')


def write(path, text, mode):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.tmp.%d" % (path, os.getpid())  # propre à ce processus : deux écritures peuvent se croiser
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    os.fchmod(fd, mode)
    with os.fdopen(fd, "w", encoding="utf-8", errors="surrogateescape") as f:
        f.write(text)
    os.replace(tmp, path)


# KillMode=process est obligatoire : les sessions Claude que lancent le front et le superviseur vivent dans le même
# groupe (cgroup) qu'eux. Avec la valeur par défaut, chaque relance de l'unité, mise à jour comprise, les tuerait.
# Dans ExecStart, et là seulement, « $ » désigne aussi une variable.
write(unit, """# script: %s
[Unit]
Description=Helie
StartLimitIntervalSec=0

[Service]
# The script is not there (project moved, disk not mounted yet): look again every 30 seconds. 255 counts as a failure,
# so Restart= applies; any other code would stop the unit for good.
ExecCondition=/bin/sh -c 'test -f "$$0" || { sleep 30; exit 255; }' %s
ExecStart=/bin/bash %s run
Environment=LANG=C.UTF-8 PYTHONIOENCODING=utf-8
# Do not remove: a restart must not kill your Claude sessions, which live in this unit's cgroup.
KillMode=process
Restart=always
RestartSec=10
OOMPolicy=continue
StandardOutput=append:%s
StandardError=append:%s

[Install]
WantedBy=default.target
""" % (script, quoted(script).replace("$", "$$"), quoted(script).replace("$", "$$"), percent(log), percent(log)), 0o644)


def finds_claude(path):
    return bool(shutil.which("claude", path=path))


def kept_path(env):  # le PATH retenu, sans l'écriture de quoted()
    head = 'Environment="PATH='
    with open(env, encoding="utf-8", errors="surrogateescape") as f:
        for line in f.read().split("\n"):
            if line.startswith(head):
                return line[len(head):-1].replace('\\"', '"').replace("\\\\", "\\").replace("%%", "%")
    return ""


env = unit + ".d/environment.conf"
# Un terminal peut lui aussi être pauvre (« ssh -t hôte commande », session Claude) : un PATH qui ne trouve plus
# claude ne remplace pas un PATH qui le trouvait, et tout ce qui était retenu reste.
if not os.path.exists(env) or (typed == "1" and (finds_claude(os.environ.get("PATH", ""))
                                                 or not finds_claude(kept_path(env)))):
    names = ["PATH", "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy",
             "NODE_EXTRA_CA_CERTS", "SSL_CERT_FILE", "SSH_AUTH_SOCK", "LANG", "LANGUAGE", "LC_ALL", "LC_MESSAGES"]
    lines = ["[Service]"]
    local = os.path.expanduser("~/.local/bin")  # l'installeur de Claude Code le pose là ; « ssh hôte commande » l'ignore
    for name in names:
        value = os.environ.get(name, "")
        if name == "PATH" and not finds_claude(value) and finds_claude(local):
            value += os.pathsep + local
        if not value or "\n" in value:
            continue
        # L'agent SSH du bureau dure autant que la session ; celui d'une connexion SSH (dans /tmp) disparaît avec elle.
        if name == "SSH_AUTH_SOCK" and not value.startswith("/run/user/"):
            continue
        lines.append("Environment=" + quoted(name + "=" + value))
    write(env, "\n".join(lines) + "\n", 0o600)
__PY__
}
svc_forget() { rm -rf "$SVC_DIR/$1.service" "$SVC_DIR/$1.service.d"; }
svc_refresh() {
  svc_write "$1" "$2" "$3" || return 1
  systemctl --user daemon-reload 2>/dev/null || return 1
  # systemd doit lire le fichier qu'on vient d'écrire : sinon (autre HOME), on le retire et on ne touche à rien.
  if ! [ "$(svc_file "$1")" -ef "$SVC_DIR/$1.service" ]; then svc_forget "$1"; return 1; fi
  systemctl --user -q enable "$1.service" 2>/dev/null
}
# Les autres unités qui lancent ce même script (PROJECT_NAME changé, projet supprimé) : deux superviseurs, sinon.
svc_others() { # svc_others <script> <unité à garder>
  local file name script
  for file in "$SVC_DIR"/helie-*.service; do
    name="${file##*/}"; name="${name%.service}"
    script="$(svc_script "$file")"
    if [ "$name" != "$2" ] && { [ "$script" = "$1" ] || [ "$script" -ef "$1" ]; } && [ "$(svc_file "$name")" -ef "$file" ]; then
      svc_stop "$name"
    fi
  done
}
# Un seul start, stop ou restart à la fois : sinon deux « start » se croisent et le perdant retire l'unité de
# l'autre. Tenu par le descripteur 9 jusqu'à la fin du script : à fermer (9>&-) pour ce qu'on lance à part. Sans
# verrou possible, on continue sans lui.
svc_lock() { # svc_lock <unité>
  svc_ok && [ -n "${XDG_RUNTIME_DIR:-}" ] && command -v flock >/dev/null 2>&1 || return 0
  { exec 9>"$XDG_RUNTIME_DIR/$1.lock"; } 2>/dev/null || return 0
  flock -w 60 9 || true
}
svc_unlock() { exec 9>&-; }
svc_start() { svc_refresh "$1" "$2" "$3" && systemctl --user restart "$1.service" 2>/dev/null; }
svc_stop() {
  local file
  file="$(svc_file "$1")"
  systemctl --user -q disable --now "$1.service" 2>/dev/null || true
  if [ -n "$file" ]; then rm -rf "$file" "$file.d"; fi
  svc_forget "$1"
  systemctl --user daemon-reload 2>/dev/null || true
}
# Sans « linger », systemd arrête à la déconnexion tout ce qui tourne pour le compte. Sur un bureau, c'est ce que
# fait aussi macOS : on ne le dit qu'à qui est venu par SSH, et on ne l'active jamais à sa place.
svc_linger_hint() {
  svc_ok && [ -n "${SSH_CONNECTION:-}" ] || return 0
  case "$(loginctl show-user "$(id -u)" -p Linger 2>/dev/null || true)" in
    Linger=no) t "Everything started here stops when you log out. To keep it running: loginctl enable-linger %s (with sudo if refused)." '"$USER"' ;;
  esac
}
# Deux demandes séparées : hors d'un bureau, « sleep » est souvent refusé alors que « idle » passe, et une demande
# groupée échouerait en entier. Chacune dure tant que le processus vit, comme « caffeinate -w ».
svc_keep_awake() {
  local what
  [ "$(uname)" = "Linux" ] && command -v systemd-inhibit >/dev/null 2>&1 || return 0
  for what in idle sleep; do
    systemd-inhibit --what="$what" --who=Helie --why="Helie supervisor" \
      sh -c 'while kill -0 "$0" 2>/dev/null; do sleep 5; done' "$1" >/dev/null 2>&1 &
  done
}
