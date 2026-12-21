# Linux : démarrage automatique par les unités « systemd --user », et blocage de la mise en veille. Chargé par front.sh
# et coord/watch.sh, à côté de i18n.sh (la fonction t vient d'eux) ; sous macOS, svc_ok répond non et rien ne change.
#   svc_ok                        « systemctl --user » répond-il ici ?
#   svc_ours U SCRIPT             l'unité U que connaît systemd lance-t-elle SCRIPT ?   svc_known U : systemd la connaît-il ?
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
      # Sans session (su, docker exec, cron), la variable manque alors que le bus existe.
      if [ -z "${XDG_RUNTIME_DIR:-}" ] && [ -S "/run/user/$(id -u)/bus" ]; then
        export XDG_RUNTIME_DIR="/run/user/$(id -u)"
      fi
      if timeout 5 systemctl --user show -p Version >/dev/null 2>&1; then SVC_OK=yes; fi
    fi
  fi
  [ "$SVC_OK" = "yes" ]
}
# Le fichier de l'unité selon systemd, et non selon HOME : on ne touche jamais à celle d'une autre installation.
svc_file() { systemctl --user show -p FragmentPath --value "$1.service" 2>/dev/null || true; }
svc_known() { [ -f "$(svc_file "$1")" ]; }
svc_ours() {
  local file script
  file="$(svc_file "$1")"
  [ -f "$file" ] || return 1
  script="$(sed -n 's/^# script: //p' "$file")"
  [ "$script" = "$2" ] || [ "$script" -ef "$2" ]  # -ef : le même fichier, liens résolus
}
svc_live() {
  case "$(systemctl --user is-active "$1.service" 2>/dev/null || true)" in active|activating|reloading) return 0 ;; esac
  return 1
}
# L'unité, et à part son environnement (un « drop-in ») : PATH, proxy, certificats, agent SSH et langue du terminal.
# Ce second fichier n'est récrit que depuis un terminal : relancé par le front ou par une unité, ce script n'a
# qu'un environnement appauvri, qui ne doit pas remplacer celui retenu. Il peut contenir le mot de passe d'un proxy.
svc_write() { # svc_write <unité> <script> <journal>
  local typed=0
  if [ -t 0 ]; then typed=1; fi
  python3 - "$SVC_DIR/$1.service" "$2" "$3" "$typed" <<'__PY__'
import os, sys
unit, script, log, typed = sys.argv[1:5]


def percent(s):  # « % » introduit un raccourci de systemd
    return s.replace("%", "%%")


def quoted(s):
    return '"%s"' % percent(s).replace("\\", "\\\\").replace('"', '\\"')


def write(path, text, mode):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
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
""" % (script, quoted(script).replace("$", "$$"), percent(log), percent(log)), 0o644)

env = unit + ".d/environment.conf"
if typed == "1" or not os.path.exists(env):
    names = ["PATH", "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy",
             "NODE_EXTRA_CA_CERTS", "SSL_CERT_FILE", "SSH_AUTH_SOCK", "LANG", "LANGUAGE", "LC_ALL", "LC_MESSAGES"]
    lines = ["[Service]"]
    for name in names:
        value = os.environ.get(name, "")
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
