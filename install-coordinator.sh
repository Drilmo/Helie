#!/usr/bin/env bash
# install-coordinator.sh
# Installs a personal, local version of Claude Code "Projects":
# a coordinator, background child sessions, project instructions and memory,
# a knowledge base with search, on one or several repositories.
#
# It reads the files it installs from its own folder, the Helie folder: keep that folder whole.
#
# Usage, from the project folder:
#   - either the root of a git repository (single-repository project),
#   - or a folder whose direct subfolders are git repositories (multi-repository project).
#
#   bash ~/Helie/install-coordinator.sh          # single repository: agents and workflow in .claude/ (to commit)
#   bash ~/Helie/install-coordinator.sh --user   # agents and workflow in your personal Claude folder
#                                                # (automatic for a multi-repository project)
#
# Install settings (environment variables):
#   PROFILE=eco|max|test
#       eco (default): children at high effort, reviewer xhigh, editor high, scout low, 2 children at a time
#       max          : children in ultracode, all sub-agents at xhigh, 3 children at a time (very costly)
#       test         : everything at medium effort, 1 child at a time (to try the installation at a lower cost)
#   ALLOW_CMDS="npm test,npm run lint"
#       test and lint commands that children may run without asking you for permission
#   PERMISSION_MODE=auto|acceptEdits
#       auto (default): sessions work without routine prompts; an automatic check in Claude Code
#                       blocks the actions it judges risky. It reduces prompts, it does not
#                       guarantee safety: the bans in coord/child-settings.json stay active.
#       acceptEdits   : any command outside the list in coord/child-settings.json asks for your approval,
#                       and the child waits until you open its session.
#       This mode can later be changed for the whole project with coord/set-mode.sh, or from the front.
#       coord/set-mode.sh bypassPermissions removes every prompt and every check: at your own risk.
#   AUTO_CLEAN=on|off
#       on (default): when a child's PR is merged, the supervisor deletes its session and its
#                     working folder. Claude Code refuses by itself if uncommitted or unpushed work
#                     remains, and the conversation stays on disk.
#   AUTO_MERGE=on|off
#       off (default): you merge the PRs yourself.
#       on           : when a child has finished and the CI of its PR is green, the supervisor merges it
#                      itself, without tokens; in a repository without CI on its PRs, as soon as the child
#                      has finished. Nothing is merged if changes are requested, if the PR has a conflict,
#                      or if its branch is not the child's. The coordinator and the children never merge.
#                      Can also be set from the front.
#   MERGE_METHOD=squash|merge|rebase
#       how the supervisor merges (default: squash). It is a project rule: if the repository refuses this
#       method, nothing is merged another way. Can also be set from the front, with automatic merging.
#   MAX_CHILDREN=2     number of children in parallel
#   COORD_MODEL=opus   coordinator model: fable, opus, sonnet or haiku
#   CHILD_MODEL=opus   children model
#   COORD_EFFORT=...   coordinator effort: low, medium, high, xhigh or max (default depends on the profile)
#   CHILD_EFFORT=...   children effort
#   ULTRACODE=on|off   on: each child organizes its own work into multi-agent workflows.
#                      Safer on hard tasks, noticeably more tokens. The text of
#                      <COORD_DIR>/project/WORKFLOW_PROMPT.md then serves as its instruction for its workflows.
#       These five settings and MAX_CHILDREN can later be changed from the front (project page, "Settings")
#       or in coord/config.env. They apply to sessions launched afterwards; an update keeps them.
#   AUTOSTART=on|off   macOS and Linux (systemd): the supervisor and the front register at login
#                      when you start them: they restart by themselves after a Mac restart,
#                      until you stop them (default: on)
#   FRONT=on|off       tracking front shared by all your projects, published on your Tailscale network
#                      if it is installed (default: on). Commands: coord/front.sh start|stop|status
#                      It also carries the project's scheduled tasks (coord/schedule.sh: an instruction sent
#                      to the coordinator at a fixed time) and its custom view (coord/view.sh: a progress
#                      page kept up to date by the coordinator, the children and the supervisor).
#                      The project's sessions run without the claude.ai connectors and without Claude Code's
#                      automatic memory (5,000 tokens fewer per call). The connectors a project keeps are
#                      chosen in its Settings, from the front, and can be changed at any time.
#                      In a thread, the "+" attaches images and files to your message (stored in
#                      <COORD_DIR>/inbox/, which the session reads); the microphone dictates your message if
#                      macparakeet-cli is installed on the Mac: it transcribes locally, nothing leaves the machine.
#                      The project memory (<COORD_DIR>/project/) is shared by the coordinator and the children,
#                      in the form of Claude's projects; coord/memory.sh creates and checks it.
#   HELIE_LANG=fr|en  Helie's language: pages, messages and session instructions (default: the one already
#                      chosen, otherwise the system's). It can later be changed from the front.
#   PROJECT_NAME=...   project name in the tracking pages (default: the folder name, followed by -2, -3… if another
#                      project already has it; letters, digits, dot, dash and underscore)
#   COORD_DIR=...      coordination folder (default: ~/.claude-coord/<project name>)
#   KB_BIN=...         location of the search tool (default: ~/.claude-coord/_bin/kb)
#
# Running this script again updates the installation:
#   - the tool's programs (coord/ scripts, search, front) are replaced by their new version;
#   - your settings, the agents and the workflow are never overwritten: if they differ, the new
#     version is written next to them (.new) for you to compare;
#   - the files you fill in yourself (instructions, memory, task templates) are never touched.
set -euo pipefail

# The files this script installs (the tool's programs, the coord/ scripts, the agents and the workflow) sit next to
# it, in the Helie folder: SRC. The front keeps a copy of this script and of these files next to it (FRONT_BIN_DIR,
# see the end of the script), and runs that copy when you add a project from the front.
# The real place of this script, through any symbolic link to it (the bash of macOS has no readlink -f); CDPATH is
# emptied so that cd prints nothing.
helie_self="$0"
while [ -L "$helie_self" ]; do
  helie_link="$(readlink "$helie_self")"
  case "$helie_link" in
    /*) helie_self="$helie_link" ;;
    *) helie_self="$(dirname "$helie_self")/$helie_link" ;;
  esac
done
SRC="$(CDPATH= cd -- "$(dirname -- "$helie_self")" >/dev/null && pwd -P)"
HELIE_FILES=(
  VERSION i18n.sh service.sh i18n.py locales/fr.json kb front.py ui.py planning.py webpush.py customview.py memfile.py planmcp.py
  accounts.py autoswitch.py stats.py codestats.py naming.py session_settings.py front.sh
  templates/agents/coordinator.md templates/agents/child-lead.md templates/agents/planner-reviewer.md
  templates/agents/editor.md templates/agents/scout.md templates/workflows/ship-task.js
  templates/coord/statusline.sh templates/coord/list-repos.sh templates/coord/session-context.py
  templates/coord/ask-permission.py templates/coord/child-opts.sh templates/coord/spawn-child.sh
  templates/coord/start-coordinator.sh templates/coord/status.sh templates/coord/kb.sh templates/coord/schedule.sh
  templates/coord/memory.sh templates/coord/view.sh templates/coord/graph.sh templates/coord/overview.py
  templates/coord/watch.sh templates/coord/events.sh templates/coord/pause.sh templates/coord/resume.sh
  templates/coord/accounts.sh templates/coord/front.sh templates/coord/clean-children.sh
  templates/coord/child-sessions.py templates/coord/resume-child.sh templates/coord/relaunch-child.sh
  templates/coord/set-mode.sh templates/coord/child-log.sh
)
if [ ! -f "$SRC/i18n.sh" ]; then
  printf 'Helie: the files of the Helie folder are missing next to this script (%s).\nInstall Helie with uv tool install helie (or pipx install helie), then run helie init in your project'"'"'s folder.\n' "$SRC" >&2
  exit 1
fi

# Shell messages in Helie's language. One definition: evaluated here, written to coord/i18n.sh further down.
IFS= read -r -d '' I18N_SH < "$SRC/i18n.sh" || true
eval "$I18N_SH"
I18N_TSV=""
TARGET_TMP=""  # le fichier en cours d'écriture par put ou tool : un arrêt en route ne le laisse pas
trap 'rm -f "${I18N_TSV:-}" "${TARGET_TMP:-}"' EXIT
i18n_tsv() { # the catalog next to this script (else the installed one), flattened for t(): "English<TAB>French" lines
  [ "$I18N_LANG" = "fr" ] || return 0
  rm -f "${I18N_TSV:-}"
  I18N_TSV="$(mktemp)"
  python3 -I - "$SRC/locales/fr.json" "$I18N_CATALOG" "$I18N_TSV" <<'__PY__' 2>/dev/null || true
import json, sys
carried, installed, out = sys.argv[1:4]
try:
    cat = json.load(open(carried, encoding="utf-8"))
except (OSError, ValueError):
    try:
        cat = json.load(open(installed, encoding="utf-8"))
    except (OSError, ValueError):
        cat = {}
with open(out, "w", encoding="utf-8") as f:
    for k, v in cat.items():
        if isinstance(v, str) and v.strip() and "\t" not in k and "\n" not in k:
            f.write("%s\t%s\n" % (k, v.replace("\\", "\\\\").replace("\t", " ").replace("\n", "\\n")))
__PY__
}
i18n_tsv
for helie_file in "${HELIE_FILES[@]}"; do
  if [ ! -f "$SRC/$helie_file" ]; then
    t "%s is missing next to the installer, in %s. Install Helie with uv tool install helie (or pipx install helie), then run helie init in your project's folder." "$helie_file" "$SRC" >&2
    exit 1
  fi
done

# Les outils sans lesquels l'installation s'arrêterait en route ou se tromperait de message : vérifiés avant de
# rien écrire.
how_to_install() { # how_to_install <outil> : la commande qui l'installe ici, selon le gestionnaire présent
  local tool="$1" pm managers="apt-get dnf pacman apk brew"
  if [ "$(uname -s)" = "Darwin" ]; then managers="brew"; fi
  if [ "$tool" = "awk" ]; then tool=gawk; fi
  for pm in $managers; do
    command -v "$pm" >/dev/null 2>&1 || continue
    case "$pm" in
      apt-get) echo "sudo apt install $tool" ;;
      dnf) echo "sudo dnf install $tool" ;;
      pacman) if [ "$tool" = "python3" ]; then tool=python; fi; echo "sudo pacman -S $tool" ;;
      apk) echo "sudo apk add $tool" ;;
      brew) if [ "$tool" = "python3" ]; then tool=python; fi; echo "brew install $tool" ;;
    esac
    return 0
  done
}
for helie_tool in git python3 awk; do
  if ! command -v "$helie_tool" >/dev/null 2>&1; then
    helie_cmd="$(how_to_install "$helie_tool")"
    if [ -n "$helie_cmd" ]; then
      t "The command '%s' is required and cannot be found: install it (%s), then run this again." "$helie_tool" "$helie_cmd" >&2
    else
      t "The command '%s' is required and cannot be found: install it, then run this again." "$helie_tool" >&2
    fi
    exit 1
  fi
done
if ! python3 -I -c pass; then  # pyenv dont la version demandée manque, par exemple : il a dit pourquoi lui-même
  t "The command 'python3' does not work here (see above): repair it, then run this again." >&2
  exit 1
fi

USER_LEVEL=0
if [ "${1:-}" = "--user" ]; then USER_LEVEL=1; fi

# --------------------------------------------------------------------------
# Où sommes-nous : un dépôt, ou un dossier de dépôts ?
# --------------------------------------------------------------------------
ROOT="$(pwd -P)"
TOP="$(git rev-parse --show-toplevel 2>/dev/null || true)"
PROJECT_MODE=""
if [ -n "$TOP" ]; then
  if [ "$(cd "$TOP" && pwd -P)" = "$ROOT" ]; then
    PROJECT_MODE=single
  else
    t "You are inside a git repository. Run this script from its root, or from the folder that holds your repositories." >&2
    exit 1
  fi
else
  for d in */; do
    if [ -e "${d%/}/.git" ]; then PROJECT_MODE=multi; break; fi
  done
  if [ -z "$PROJECT_MODE" ]; then
    t "Run this script from the root of a git repository, or from a folder whose direct subfolders are git repositories." >&2
    exit 1
  fi
fi
if [ "$PROJECT_MODE" = "multi" ] && [ "$USER_LEVEL" = "0" ]; then
  USER_LEVEL=1
  t "Multi-repository project: agents and workflow go in your personal Claude folder, to be visible from every repository."
fi

if [ -n "${PROJECT_NAME:-}" ]; then
  case "$PROJECT_NAME" in
    *[!A-Za-z0-9._-]*) t "PROJECT_NAME: letters, digits, dot, dash and underscore only." >&2; exit 1 ;;
  esac
fi
KB_BIN="${KB_BIN:-$HOME/.claude-coord/_bin/kb}"
# Le front de suivi est commun à tous les projets : il vit à côté de l'outil de recherche.
FRONT_BIN_DIR="$(dirname "$KB_BIN")"
# Ses données (comptes, projets, journal) vivent hors du dossier du code, qui peut être un dépôt git :
# ~/.claude-coord/_front, ou le dossier donné par HELIE_DATA.
FRONT_DIR="${HELIE_DATA:-$HOME/.claude-coord/_front}"
FRONT_SH="$FRONT_BIN_DIR/front.sh"
# Le nom et le dossier de coordination de ce projet, jamais ceux d'un autre (naming.py).
NAMED="$(python3 "$SRC/naming.py" --base "$HOME/.claude-coord" --front "$FRONT_DIR" --name="${PROJECT_NAME:-}" --coord="${COORD_DIR:-}" "$ROOT")"
{ IFS= read -r NAMING; IFS= read -r PROJECT; IFS= read -r COORD_DIR; IFS= read -r OTHER_NAME; IFS= read -r OTHER_COORD; IFS= read -r OTHER_ROOT; IFS= read -r FORMER; } <<__NAMED__
$NAMED
__NAMED__
case "$NAMING" in
  gone)
    t "The name %s belongs to a project whose folder is no longer there: %s" "$OTHER_NAME" "$OTHER_ROOT" >&2
    t "If this is the same project, moved here, give it back its coordination: COORD_DIR='%s' helie init" "$OTHER_COORD" >&2
    t "If it is another project, give it its own name: PROJECT_NAME='%s' helie init" "$PROJECT" >&2
    exit 1 ;;
  taken)
    if [ -n "$OTHER_ROOT" ]; then t "The name %s already belongs to another project (%s). Pick another one." "$PROJECT" "$OTHER_ROOT" >&2
    else t "The name %s cannot be used: %s already exists and is not a coordination folder." "$PROJECT" "$COORD_DIR" >&2; fi
    exit 1 ;;
  held)
    t "The coordination folder %s belongs to another project (%s)." "$COORD_DIR" "$OTHER_ROOT" >&2
    exit 1 ;;
  renamed)
    if [ -n "$OTHER_ROOT" ]; then t "The name %s already belongs to another project (%s): this one is called %s." "$(basename "$ROOT")" "$OTHER_ROOT" "$PROJECT"
    else t "The name %s cannot be used here: this project is called %s." "$(basename "$ROOT")" "$PROJECT"; fi ;;
  shared)
    t "Warning: this project and %s use the same coordination folder. Run helie init in the one that should get its own." "$OTHER_ROOT" ;;
  guest)
    t "Warning: another folder uses the coordination of this project: %s. Run helie init there: it will get its own." "$OTHER_ROOT" ;;
esac
# Dossier personnel renommé : helie refresh transmet encore l'outil de l'ancien.
if [ "$NAMING" = "home" ]; then
  case "$KB_BIN" in
    "$(dirname "$FORMER")"/*)
      KB_BIN="$HOME/.claude-coord/_bin/kb"
      FRONT_BIN_DIR="$(dirname "$KB_BIN")"
      FRONT_SH="$FRONT_BIN_DIR/front.sh" ;;
  esac
fi
# La vue personnalisée d'un projet se met à jour par cette commande, depuis le coordinateur et les enfants.
VIEW_BIN="$FRONT_BIN_DIR/customview.py"
# La mémoire du projet se tient par cette commande : fichiers à la forme convenue, index, vérification.
MEMORY_BIN="$FRONT_BIN_DIR/memfile.py"
# L'outil de plan des sessions : un petit serveur MCP, le même pour le coordinateur et les enfants.
PLAN_BIN="$FRONT_BIN_DIR/planmcp.py"
PLAN_TOOL="mcp__helie__plan"
prev() { # prev CLÉ : valeur actuelle dans coord/config.env, s'il existe
  if [ -f coord/config.env ]; then
    sed -n "s/^$1='\\(.*\\)'\$/\\1/p" coord/config.env | sed -n '1p'
  fi
}
FRONT_ON="${FRONT:-$(prev FRONT)}"; FRONT_ON="${FRONT_ON:-on}"
AUTOSTART_ON="${AUTOSTART:-$(prev AUTOSTART)}"; AUTOSTART_ON="${AUTOSTART_ON:-on}"
case "$AUTOSTART_ON" in
  on|off) ;;
  *) t "AUTOSTART must be on or off." >&2; exit 1 ;;
esac
case "$FRONT_ON" in
  on|off) ;;
  *) t "FRONT must be on or off." >&2; exit 1 ;;
esac

for p in "$ROOT" "$COORD_DIR" "$KB_BIN"; do
  case "$p" in
    *\'*|*\"*|*\\*|*\$*|*\`*)
      t "Unsupported path (quote, backslash, dollar sign or backtick): %s" "$p" >&2
      exit 1 ;;
  esac
  if ! python3 -I -c 'import os, sys; os.fsencode(sys.argv[1]).decode("utf-8")' "$p" 2>/dev/null; then
    t "Unsupported path (its name is not UTF-8): %s" "$p" >&2
    exit 1
  fi
done
case "$ROOT" in
  *\ *) t "Warning: the project path contains a space; a shell command that quotes this path triggers a permission request and blocks the child. Prefer a folder without a space." >&2 ;;
esac
case "$KB_BIN" in
  *\ *) t "Warning: your home folder contains a space; children will have to ask for permission to search the knowledge base." >&2 ;;
esac

PROFILE_GIVEN="${PROFILE:+1}"
PROFILE="${PROFILE:-eco}"
case "$PROFILE" in
  eco) P_CHILD_EFFORT=high;    P_COORD_EFFORT=high;   P_ULTRA=off; EFFORT_PLANNER=xhigh;  EFFORT_EDITOR=high;   EFFORT_SCOUT=low;    DEFAULT_MAX=2 ;;
  max) P_CHILD_EFFORT=xhigh;   P_COORD_EFFORT=high;   P_ULTRA=on;  EFFORT_PLANNER=xhigh;  EFFORT_EDITOR=xhigh;  EFFORT_SCOUT=xhigh;  DEFAULT_MAX=3 ;;
  test) P_CHILD_EFFORT=medium; P_COORD_EFFORT=medium; P_ULTRA=off; EFFORT_PLANNER=medium; EFFORT_EDITOR=medium; EFFORT_SCOUT=medium; DEFAULT_MAX=1 ;;
  *) t "PROFILE must be eco, max or test." >&2; exit 1 ;;
esac

# Modèle, effort, ultracode, nombre d'enfants : dans l'ordre, la variable passée à ce script, puis
# (sans PROFILE explicite) ce que le projet a déjà dans coord/config.env, puis la valeur du profil.
# Une mise à jour ne défait donc pas un réglage choisi depuis le front.
pick() { # pick <valeur passée> <clé> <valeur du profil>
  local old=""
  if [ -n "$1" ]; then printf '%s' "$1"; return 0; fi
  if [ -z "$PROFILE_GIVEN" ]; then old="$(prev "$2")"; fi
  if [ -n "$old" ]; then printf '%s' "$old"; else printf '%s' "$3"; fi
}
IN_ULTRA="${ULTRACODE:-}"
CHILD_EFFORT="$(pick "${CHILD_EFFORT:-}" CHILD_EFFORT "$P_CHILD_EFFORT")"
COORD_EFFORT="$(pick "${COORD_EFFORT:-}" COORD_EFFORT "$P_COORD_EFFORT")"
CHILD_MODEL="$(pick "${CHILD_MODEL:-}" CHILD_MODEL opus)"
COORD_MODEL="$(pick "${COORD_MODEL:-}" COORD_MODEL opus)"
CHILD_ULTRACODE="$(pick "$IN_ULTRA" CHILD_ULTRACODE "$P_ULTRA")"
MAX_CHILDREN="$(pick "${MAX_CHILDREN:-}" MAX_CHILDREN "$DEFAULT_MAX")"
# Ancienne écriture : l'effort « ultracode » voulait dire effort très élevé, ultracode activé.
if [ "$CHILD_EFFORT" = "ultracode" ]; then
  CHILD_EFFORT=xhigh
  if [ -z "$IN_ULTRA" ]; then CHILD_ULTRACODE=on; fi
fi
for pair in "COORD_MODEL:$COORD_MODEL" "CHILD_MODEL:$CHILD_MODEL"; do
  case "${pair#*:}" in
    fable|opus|sonnet|haiku) ;;
    *) t "%s must be fable, opus, sonnet or haiku." "${pair%%:*}" >&2; exit 1 ;;
  esac
done
for pair in "COORD_EFFORT:$COORD_EFFORT" "CHILD_EFFORT:$CHILD_EFFORT"; do
  case "${pair#*:}" in
    low|medium|high|xhigh|max) ;;
    *) t "%s must be low, medium, high, xhigh or max." "${pair%%:*}" >&2; exit 1 ;;
  esac
done
case "$CHILD_ULTRACODE" in
  on|off) ;;
  *) t "ULTRACODE must be on or off." >&2; exit 1 ;;
esac
AUTO_MERGE="$(pick "${AUTO_MERGE:-}" AUTO_MERGE off)"
case "$AUTO_MERGE" in
  on|off) ;;
  *) t "AUTO_MERGE must be on or off." >&2; exit 1 ;;
esac
MERGE_METHOD="$(pick "${MERGE_METHOD:-}" MERGE_METHOD squash)"
case "$MERGE_METHOD" in
  squash|merge|rebase) ;;
  *) t "MERGE_METHOD must be squash, merge or rebase." >&2; exit 1 ;;
esac
AUTO_CLEAN="$(pick "${AUTO_CLEAN:-}" AUTO_CLEAN on)"
case "$AUTO_CLEAN" in
  on|off) ;;
  *) t "AUTO_CLEAN must be on or off." >&2; exit 1 ;;
esac
# Sans PERMISSION_MODE, un projet déjà installé garde son mode (coord/config.env), y compris « sans garde-fous »
# choisi depuis le front ou coord/set-mode.sh ; à l'installation, seuls auto et acceptEdits se donnent.
PERM_PREV="$(prev CHILD_PERMISSION_MODE)"
PERM_MODE="${PERMISSION_MODE:-${PERM_PREV:-auto}}"
if [ "$PERM_MODE" = "bypassPermissions" ] && [ "$(id -u)" = "0" ]; then
  t "Claude Code refuses the bypassPermissions mode for root. Use Helie from an ordinary account, or choose another mode (PERMISSION_MODE=auto)." >&2
  exit 1
fi
case "$PERM_MODE" in
  auto) COORD_PERM_MODE=auto ;;
  acceptEdits) COORD_PERM_MODE=default ;;
  bypassPermissions)
    if [ "$PERM_PREV" != "bypassPermissions" ]; then t "PERMISSION_MODE must be auto or acceptEdits." >&2; exit 1; fi
    COORD_PERM_MODE=bypassPermissions ;;
  *) t "PERMISSION_MODE must be auto or acceptEdits." >&2; exit 1 ;;
esac
case "$MAX_CHILDREN" in
  ''|*[!0-9]*) t "MAX_CHILDREN must be a number." >&2; exit 1 ;;
esac

for tool in claude gh; do
  if ! command -v "$tool" >/dev/null 2>&1; then
    if [ "$tool" = "claude" ] && [ -x "$HOME/.local/bin/claude" ]; then
      t "Warning: claude is installed in ~/.local/bin, which is not in your PATH. Add this line to your shell's startup file, then open a new terminal: %s" 'export PATH="$HOME/.local/bin:$PATH"' >&2
    else
      t "Warning: the command '%s' cannot be found on this machine." "$tool" >&2
      if [ "$tool" = "claude" ]; then
        t "Install it with its official installer: %s" "https://docs.claude.com/en/docs/claude-code/setup" >&2
      elif [ "$(uname -s)" = "Linux" ]; then
        t "Install it from %s, not from the Ubuntu or Debian package, which is too old or broken." "https://cli.github.com" >&2
      else
        t "Install it from %s." "https://cli.github.com" >&2
      fi
    fi
  fi
done

CLAUDE_HOME="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
if [ "$USER_LEVEL" = "1" ]; then
  AGENTS_DIR="$CLAUDE_HOME/agents"
  WORKFLOWS_DIR="$CLAUDE_HOME/workflows"
else
  AGENTS_DIR=".claude/agents"
  WORKFLOWS_DIR=".claude/workflows"
fi

USER_RULES=""
if [ -n "${ALLOW_CMDS:-}" ]; then
  OLDIFS="$IFS"
  IFS=','
  set -f
  for cmd in $ALLOW_CMDS; do
    cmd="$(printf '%s' "$cmd" | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//')"
    if [ -z "$cmd" ]; then continue; fi
    case "$cmd" in
      *\"*|*\\*)
        set +f; IFS="$OLDIFS"
        t "ALLOW_CMDS: double quotes and backslashes are not supported (%s)." "$cmd" >&2
        exit 1 ;;
    esac
    USER_RULES="$USER_RULES
Bash($cmd *)"
  done
  set +f
  IFS="$OLDIFS"
fi

case "${HELIE_LANG:-en}" in
  fr|en) ;;
  *) t "HELIE_LANG must be fr or en." >&2; exit 1 ;;
esac

# Ce dossier se servait de la coordination d'un autre projet (même nom de dossier, ou copie d'un projet installé) : il
# reçoit la sienne. Ce qu'ils partageaient reste à l'autre, rien n'y est touché.
FORMER_BASE=""  # avec FORMER, l'ancien dossier de coordination : ce que ses réglages nomment encore
if [ "$NAMING" = "home" ]; then
  FORMER_BASE="$(dirname "$FORMER")"
  t "The coordination folder of this project was in a home folder that no longer exists (%s). It is now %s." "$FORMER" "$COORD_DIR"
elif [ "$NAMING" = "split" ]; then
  # Son superviseur, inscrit ou non, écrirait encore dans l'ancien dossier. Pas par « coord/watch.sh stop » : celui d'une
  # version précédente arrêterait le programme noté dans l'ancien dossier, qui est peut-être celui de l'autre projet.
  if [ "$(uname -s)" = "Darwin" ]; then
    in_plist="$(printf '%s' "$ROOT" | sed 's/&/\&amp;/g;s/</\&lt;/g;s/>/\&gt;/g')"
    for plist in "$HOME/Library/LaunchAgents"/com.claude-coord.watch.*.plist; do
      if [ -f "$plist" ] && grep -q -F ">$in_plist/coord/watch.sh<" "$plist"; then
        launchctl bootout "gui/$(id -u)/$(basename "$plist" .plist)" 2>/dev/null || true
        rm -f "$plist"
      fi
    done
  else
    # shellcheck source=/dev/null
    ( . "$SRC/service.sh"; if svc_ok; then svc_others "$ROOT/coord/watch.sh" ""; fi ) || true
  fi
  LC_ALL=en_US.UTF-8 ps -axww -o pid= -o command= 2>/dev/null | while read -r pid cmd; do
    case "$cmd" in *" $ROOT/coord/watch.sh run") kill "$pid" 2>/dev/null || true ;; esac
  done
  t "This folder was using the coordination of another project (%s). It now has its own, under the name %s: %s" "$OTHER_ROOT" "$PROJECT" "$COORD_DIR"
  t "What they shared stays with the other project (%s): nothing was moved or deleted." "$FORMER"
  t "Warning: the sessions already open in this folder (coordinator, children) keep using the former coordination. Stop them, then run coord/start-coordinator.sh."
else
  FORMER=""
fi

mkdir -p "$AGENTS_DIR" "$WORKFLOWS_DIR" coord "$(dirname "$KB_BIN")" "$FRONT_DIR" \
  "$COORD_DIR/project" "$COORD_DIR/children/_template" \
  "$COORD_DIR/knowledge" "$COORD_DIR/outputs" "$COORD_DIR/kb" "$COORD_DIR/graph"
printf '%s\n' "$ROOT" > "$COORD_DIR/PROJECT_ROOT"  # à qui est ce dossier (naming.py)

# Projet déplacé, copié ou séparé d'un autre : ses réglages nomment encore les anciens dossiers. coord/config.env vient en
# dernier : c'est lui qui dit quel est l'ancien, si l'installation s'arrête en route et qu'on la relance.
for settings in coord/child-settings.json coord/coordinator-settings.json; do
  if [ -f "$settings" ] && python3 "$SRC/session_settings.py" move "$settings" "$ROOT" ${FORMER:+"$FORMER" "$COORD_DIR"} ${FORMER_BASE:+"$FORMER_BASE" "$HOME/.claude-coord"}; then
    t "completed: %s (paths of this project)" "$settings"
  fi
done
set_config() { # set_config <clé> <valeur> : change cette ligne de coord/config.env, à sa place
  local kept
  kept="$(mktemp)"
  K="$1" V="$2" awk 'index($0, ENVIRON["K"] "=") == 1 { if (!n++) print ENVIRON["K"] "=\047" ENVIRON["V"] "\047"; next } { print }' coord/config.env > "$kept"
  cat "$kept" > coord/config.env
  rm -f "$kept"
}
if [ -n "$FORMER" ]; then
  if [ "$PROJECT" != "$(prev PROJECT_NAME)" ]; then
    set_config PROJECT_NAME "$PROJECT"
    set_config COORD_NAME "coordinator-$(printf '%s' "$PROJECT" | tr -c 'A-Za-z0-9._-' '-')"
  fi
  if [ -n "$FORMER_BASE" ]; then
    set_config KB_BIN "$KB_BIN"
    set_config FRONT_SH "$FRONT_SH"
    set_config FRONT_DIR "$FRONT_DIR"
  fi
  set_config COORD_DIR "$COORD_DIR"
fi
# Journaux, mémoire et liste des projets ne sont pas pour les autres comptes de la machine. Seulement notre
# dossier : pas un autre choisi avec COORD_DIR ou HELIE_DATA, ni celui qu'un lien désigne.
if [ -d "$HOME/.claude-coord" ] && [ ! -L "$HOME/.claude-coord" ] && [ -O "$HOME/.claude-coord" ]; then
  chmod 700 "$HOME/.claude-coord"
fi

# La langue d'Helie (fr ou en), commune à tous les projets : HELIE_LANG si tu la donnes, sinon celle déjà
# choisie (fichier lang des données du front, que le front change aussi), sinon celle du système.
if [ -n "${HELIE_LANG:-}" ]; then
  printf '%s\n' "$HELIE_LANG" > "$FRONT_DIR/lang"
elif [ ! -s "$FRONT_DIR/lang" ]; then
  helie_system_lang > "$FRONT_DIR/lang"
fi
HELIE_LANG="$(head -n 1 "$FRONT_DIR/lang")"
# Pas exportée : le fichier lang suffit à ce que l'installeur lance, et le front, le superviseur et les sessions
# lancés d'ici le relisent quand le front change de langue (une variable héritée resterait figée).
export -n HELIE_LANG ORBITE_LANG  # ORBITE_LANG : l'ancien nom d'Helie, pas exporté non plus
# La langue choisie ici (variable, fichier lang ou système) est celle de t pour la suite.
if [ "$I18N_LANG" != "$HELIE_LANG" ]; then I18N_LANG="$HELIE_LANG"; i18n_tsv; fi

render() { # remplace les réglages du profil dans le texte lu sur stdin
  sed -e "s/@@EFFORT_PLANNER@@/$EFFORT_PLANNER/g" \
      -e "s/@@EFFORT_EDITOR@@/$EFFORT_EDITOR/g" \
      -e "s/@@EFFORT_SCOUT@@/$EFFORT_SCOUT/g" \
      -e "s/@@MAX_CHILDREN@@/$MAX_CHILDREN/g"
}

nothing_new() { # nothing_new <nouvelle version> <en place> : vrai si un de tes fichiers de réglages a déjà tout ce qu'elle apporte
  case "$2" in
    *settings.json) python3 "$SRC/session_settings.py" nothing-new "$1" "$2" ;;
    */config.env) ! grep -q -v -x -F -f "$2" "$1" ;;
    *) return 1 ;;
  esac
}

stale_new() { # stale_new <fichier> : vrai si <fichier>.new, laissé par une installation précédente, n'a plus rien à apporter
  case "$1" in
    *settings.json) return 0 ;;  # refait à chaque installation ; un ancien peut nommer d'anciens dossiers
    # Ces cinq réglages y étaient proposés à leur valeur d'origine, même quand tu avais choisi l'autre.
    */config.env) ! grep -v -E "^(PR_WATCH='on'|WATCH_INTERVAL='60'|AUTO_CLEAN='on'|AUTOSTART='on'|FRONT='on')\$" "$1.new" | grep -q -v -x -F -f "$1" ;;
    *) same_file "$1.new" "$1" ;;  # un autre profil, demandé puis pas encore comparé, reste proposé
  esac
}

same_file() { # same_file <a> <b> : vrai si le contenu est le même ; cmp (diffutils) manque sur certaines machines
  if command -v cmp >/dev/null 2>&1; then cmp -s "$1" "$2"; return; fi
  python3 -I -c 'import filecmp, sys
sys.exit(0 if filecmp.cmp(sys.argv[1], sys.argv[2], shallow=False) else 1)' "$1" "$2" 2>/dev/null
}

put() { # put <chemin> : écrit stdin dans <chemin> sans écraser
  local target="$1" tmp
  # À côté de la cible : mv reste atomique même quand /tmp est un autre système de fichiers.
  TARGET_TMP="$(mktemp "$target.XXXXXX")"; tmp="$TARGET_TMP"
  render > "$tmp"
  chmod 644 "$tmp"
  # Helie s'appelait Orbite. Dans les consignes des agents déjà en place, les phrases d'origine qui portent l'ancien
  # nom prennent le nouveau ; le reste de ta version n'est pas touché. Le nom complet de l'outil de plan cite les
  # deux : ~/.claude/agents sert aussi aux projets pas encore réinstallés, dont l'outil s'appelle encore ainsi.
  case "$target" in
    *.md|*.js)
      if [ -f "$target" ] && grep -qF -e "Orbite's language" -e '(full name `mcp__orbite__plan`)' "$target"; then
        local renamed
        renamed="$(mktemp)"
        perl -pe 's/\Q(full name `mcp__orbite__plan`)\E/(full name `mcp__helie__plan`; `mcp__orbite__plan` in a project not reinstalled since Orbite became Helie)/g; s/Orbite\x27s language/Helie\x27s language/g' "$target" > "$renamed" \
          && cat "$renamed" > "$target"  # cat > : un lien symbolique reste un lien, les droits restent
        rm -f "$renamed"
        t "new name (Orbite is now Helie) in: %s" "$target"
      fi ;;
  esac
  if [ ! -e "$target" ]; then
    mv "$tmp" "$target"
    t "created: %s" "$target"
  elif same_file "$tmp" "$target" || nothing_new "$tmp" "$target"; then
    rm -f "$tmp"
    if [ -f "$target.new" ] && stale_new "$target"; then rm -f "$target.new"; fi
    t "unchanged: %s" "$target"
  else
    mv "$tmp" "$target.new"
    # merge_settings, juste après, peut encore retirer celle des réglages : c'est lui qui le dit.
    case "$target" in *settings.json) ;; *) t "already exists and differs -> new version in %s" "$target.new" ;; esac
  fi
}

tool() { # tool <chemin> : programme de l'outil lui-même (script, serveur) ; toujours remis à jour
  local target="$1" tmp
  TARGET_TMP="$(mktemp "$target.XXXXXX")"; tmp="$TARGET_TMP"  # à côté de la cible, comme dans put
  render > "$tmp"
  chmod 644 "$tmp"
  if [ ! -e "$target" ]; then
    mv "$tmp" "$target"
    t "created: %s" "$target"
  elif same_file "$tmp" "$target"; then
    rm -f "$tmp"
    t "unchanged: %s" "$target"
  else
    mv "$tmp" "$target"
    t "updated: %s" "$target"
    case "$target" in "$FRONT_BIN_DIR"/front.*|"$FRONT_BIN_DIR"/service.sh|"$FRONT_BIN_DIR"/accounts.py|"$FRONT_BIN_DIR"/autoswitch.py|"$FRONT_BIN_DIR"/stats.py|"$FRONT_BIN_DIR"/codestats.py|"$FRONT_BIN_DIR"/naming.py|"$FRONT_BIN_DIR"/ui.py|"$FRONT_BIN_DIR"/planning.py|"$FRONT_BIN_DIR"/customview.py|"$FRONT_BIN_DIR"/webpush.py|"$FRONT_BIN_DIR"/memfile.py|"$FRONT_BIN_DIR"/i18n.py|"$FRONT_BIN_DIR"/locales/*) FRONT_CHANGED=1 ;; esac
  fi
}

keep() { # keep <chemin> : comme put, mais pour un fichier que tu remplis toi-même ; s'il existe, on n'y touche pas
  if [ -e "$1" ]; then
    cat > /dev/null
    t "kept: %s" "$1"
  else
    put "$1"
  fi
}

merge_settings() { # merge_settings <fichier> [règles] : complète un fichier de réglages déjà en place, sans toucher à tes règles
  # Le hook d'autorisation, les interdits autour du front et les commandes propres à l'outil (une par ligne
  # dans le second argument) en font partie : un projet installé avant eux les reçoit ici. Si le fichier
  # a alors tout ce que la nouvelle version apporte, celle-ci n'est pas gardée à côté.
  if [ ! -f "$1.new" ]; then return 0; fi
  if FRONT_DENY_LIST="$FRONT_DENY" TOOL_ALLOW_LIST="${2:-}" python3 "$SRC/session_settings.py" merge "$1" "$1.new"; then
    t "completed: %s (tool hooks, deny rules around the front, tool commands)" "$1"
  fi
  if [ -f "$1.new" ]; then t "already exists and differs -> new version in %s" "$1.new"; fi
}

json_array() { # une règle par ligne sur stdin -> éléments d'un tableau JSON
  awk 'NF { if (n++) printf ",\n"; printf "      \"%s\"", $0 } END { if (n) printf "\n" }'
}

# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------
CONFIG_NEW="$(mktemp)"
{
  printf "COORD_DIR='%s'\n" "$COORD_DIR"
  printf "PROJECT_NAME='%s'\n" "$PROJECT"
  # Un nom par projet : deux coordinateurs du même nom ne pourraient pas être joints par leurs enfants.
  printf "COORD_NAME='coordinator-%s'\n" "$(printf '%s' "$PROJECT" | tr -c 'A-Za-z0-9._-' '-')"
  printf "PROJECT_MODE='%s'\n" "$PROJECT_MODE"
  printf "MAX_CHILDREN='%s'\n" "$MAX_CHILDREN"
  printf "COORD_MODEL='%s'\n" "$COORD_MODEL"
  printf "COORD_EFFORT='%s'\n" "$COORD_EFFORT"
  printf "CHILD_MODEL='%s'\n" "$CHILD_MODEL"
  printf "CHILD_EFFORT='%s'\n" "$CHILD_EFFORT"
  printf "CHILD_ULTRACODE='%s'\n" "$CHILD_ULTRACODE"
  printf "CHILD_PERMISSION_MODE='%s'\n" "$PERM_MODE"
  printf "COORD_PERMISSION_MODE='%s'\n" "$COORD_PERM_MODE"
  printf "KB_BIN='%s'\n" "$KB_BIN"
  printf "PR_WATCH='%s'\n" "$(pick "" PR_WATCH on)"
  printf "AUTO_CLEAN='%s'\n" "$AUTO_CLEAN"
  printf "AUTO_MERGE='%s'\n" "$AUTO_MERGE"
  printf "MERGE_METHOD='%s'\n" "$MERGE_METHOD"
  printf "WATCH_INTERVAL='%s'\n" "$(pick "" WATCH_INTERVAL 60)"
  printf "AUTOSTART='%s'\n" "$AUTOSTART_ON"
  printf "FRONT='%s'\n" "$FRONT_ON"
  printf "FRONT_SH='%s'\n" "$FRONT_SH"
  printf "FRONT_DIR='%s'\n" "$FRONT_DIR"
} > "$CONFIG_NEW"
# Un projet déjà installé garde ses réglages : on y ajoute seulement ceux qui sont apparus depuis,
# dans l'ordre où ce script les écrit. S'il reste une différence, la nouvelle version est posée à côté.
if [ -f coord/config.env ]; then
  ADDED=""
  while IFS= read -r line; do
    key="${line%%=*}"
    if ! grep -q "^$key=" coord/config.env; then ADDED="$ADDED $key"; fi
  done < "$CONFIG_NEW"
  if [ -n "$ADDED" ]; then
    MERGED="$(mktemp)"
    while IFS= read -r line; do
      key="${line%%=*}"
      if grep -q "^$key=" coord/config.env; then
        grep "^$key=" coord/config.env | sed -n '1p'
      else
        printf '%s\n' "$line"
      fi
    done < "$CONFIG_NEW" > "$MERGED"
    # Les lignes que ce script ne connaît pas (ajoutées à la main) sont gardées à la fin.
    while IFS= read -r line || [ -n "$line" ]; do  # la dernière, même sans saut de ligne
      key="${line%%=*}"
      if ! grep -q "^$key=" "$CONFIG_NEW"; then printf '%s\n' "$line"; fi
    done < coord/config.env >> "$MERGED"
    cat "$MERGED" > coord/config.env
    rm -f "$MERGED"
    t "settings added to coord/config.env:%s" "$ADDED"
  fi
fi
put coord/config.env < "$CONFIG_NEW"
rm -f "$CONFIG_NEW"

# Ce que les enfants peuvent faire sans te demander. Sans ces règles, une session
# en arrière-plan s'arrête à la première demande d'autorisation et attend que tu l'ouvres.
# Le dossier de coordination est ouvert par deux règles de lecture et d'écriture, et non par
# l'ajout de dossier au lancement : depuis Claude Code 2.1.326, un dossier ajouté doit avoir
# été approuvé à la main, sinon la session refuse de démarrer.
ALLOW_RULES="Workflow(ship-task)
Read(/$ROOT/**)
Read(/$COORD_DIR/**)
Edit(/$COORD_DIR/**)
Bash($KB_BIN *)
Bash($VIEW_BIN *)
Bash($MEMORY_BIN *)
$PLAN_TOOL
Bash(grep *)
Bash(sleep *)
Bash(ls *)
Bash(graphify query *)
Bash(graphify path *)
Bash(graphify explain *)
Bash(git status *)
Bash(git diff *)
Bash(git log *)
Bash(git show *)
Bash(git rev-parse *)
Bash(git branch *)
Bash(git switch *)
Bash(git checkout *)
Bash(git add *)
Bash(git commit *)
Bash(git fetch origin)
Bash(git merge origin/*)
Bash(git merge --abort)
Bash(git push -u origin *)
Bash(git push origin *)
Bash(gh pr create *)
Bash(gh pr view *)
Bash(gh pr list *)"

# Garde-fous. Ce sont des motifs de texte, donc un filet et non une garantie :
# la vraie protection de main reste la protection de branche côté GitHub.
DENY_RULES='Bash(git push * main)
Bash(git push * master)
Bash(git push *:main)
Bash(git push *:master)
Bash(git push --force *)
Bash(git push -f *)
Bash(git push * --force)
Bash(git push * -f)
Bash(git push * --force-with-lease*)
Bash(git fetch *upload-pack*)
Bash(git merge *upload-pack*)
Bash(gh pr merge *)
Bash(cswap *)
Bash(claude-swap *)
Bash(coord/accounts.sh switch *)
Bash(coord/set-mode.sh *)
Bash(coord/relaunch-child.sh *)'
# Le front agit en ton nom (changer de compte, de mode, répondre à une demande d'autorisation) : les
# sessions n'y touchent pas. Ni à son dossier, où arrivent tes réponses, ni à son port local.
FRONT_PORT_NOW=""
if [ -f "$FRONT_DIR/config.env" ]; then
  # Lu comme front.sh le lit (guillemets libres, la dernière ligne l'emporte) : sinon on interdirait un autre port.
  FRONT_PORT_NOW="$(set +eu; unset FRONT_PORT; . "$FRONT_DIR/config.env" >/dev/null 2>&1; echo "${FRONT_PORT:-}")"
fi
case "$FRONT_PORT_NOW" in ''|*[!0-9]*) FRONT_PORT_NOW=8765 ;; esac
FRONT_DENY="Read(/$FRONT_DIR/**)
Edit(/$FRONT_DIR/**)
Bash(*$FRONT_DIR*)
Bash(*127.0.0.1:$FRONT_PORT_NOW*)
Bash(*localhost:$FRONT_PORT_NOW*)
Bash(helie *)"
DENY_RULES="$DENY_RULES
$FRONT_DENY"

# Demandes d'autorisation : au lieu de rester bloquée devant un dialogue que personne ne voit, la session
# passe la demande au front par un hook, et attend ta réponse. Sans réponse au bout de 12 heures, ou si le
# front ne tourne pas, Claude Code reprend son dialogue habituel.
SQ="'"
# Contexte du projet, comme dans les projets de Claude : Claude Code appelle coord/session-context.py et ajoute au
# contexte de la session ce qu'il écrit. Au démarrage (et à chaque reprise ou résumé de conversation) : les
# instructions du projet et l'index de sa mémoire. À chaque message reçu : les passages de la mémoire en rapport
# avec ce message. Sans ces hooks, la session devait penser à lire ces fichiers elle-même, et pouvait l'oublier.
HOOK_START="$(printf '    "SessionStart": [\n      { "hooks": [ { "type": "command", "command": "python3 %s%s/coord/session-context.py%s", "timeout": 20 } ] }\n    ],\n    "UserPromptSubmit": [\n      { "hooks": [ { "type": "command", "command": "python3 %s%s/coord/session-context.py%s", "timeout": 30 } ] }\n    ],\n    "PreToolUse": [\n      { "matcher": "SendMessage|mcp__helie__plan", "hooks": [ { "type": "command", "command": "python3 %s%s/coord/session-context.py%s", "timeout": 10 } ] }\n    ],\n    "PostToolUse": [\n      { "matcher": "Write|Edit|MultiEdit|Bash|mcp__helie__plan", "hooks": [ { "type": "command", "command": "python3 %s%s/coord/session-context.py%s", "timeout": 20 } ] }\n    ]' "$SQ" "$ROOT" "$SQ" "$SQ" "$ROOT" "$SQ" "$SQ" "$ROOT" "$SQ" "$SQ" "$ROOT" "$SQ")"
HOOK_ASK=""
if [ "$FRONT_ON" = "on" ]; then
  HOOK_ASK="$(printf ',\n    "PermissionRequest": [\n      { "hooks": [ { "type": "command", "command": "python3 %s%s/coord/ask-permission.py%s", "timeout": 43200 } ] }\n    ]' "$SQ" "$ROOT" "$SQ")"
fi
HOOKS_JSON="$(printf '  "hooks": {\n%s%s\n  },' "$HOOK_START" "$HOOK_ASK")"

# Contexte allégé : une session de projet n'a pas besoin des connecteurs claude.ai (Gmail, Drive…) ni de la mémoire
# automatique de Claude Code, que la mémoire du projet remplace. Mesuré : environ 5 000 tokens de moins relus à
# chaque appel (9 % du socle d'un enfant). Les connecteurs qu'un projet garde se choisissent depuis le front,
# page du projet, « Réglages », « Connecteurs » : la liste d'autorisés (allowedMcpServers) porte l'outil de plan et
# ce que tu y actives. Une mise à jour ne touche pas à ce choix.
LIGHT_JSON='  "disableClaudeAiConnectors": true,
  "allowedMcpServers": [ { "serverName": "helie" } ],
  "autoMemoryEnabled": false,'

CHILD_NEW="$(mktemp)"
{
  printf '{\n  "crossSessionInbound": "accept",\n'
  printf '%s\n' "$LIGHT_JSON"
  if [ -n "$HOOKS_JSON" ]; then printf '%s\n' "$HOOKS_JSON"; fi
  printf '  "permissions": {\n    "allow": [\n'
  printf '%s\n%s\n' "$ALLOW_RULES" "$USER_RULES" | json_array
  printf '    ],\n    "deny": [\n'
  printf '%s\n' "$DENY_RULES" | json_array
  printf '    ]\n  }\n}\n'
} > "$CHILD_NEW"
# Des commandes de test déjà autorisées (ALLOW_CMDS donné une autre fois, ou ajoutées à la main) : rien à conseiller.
OWN_COMMANDS="$USER_RULES"
if python3 "$SRC/session_settings.py" own-commands coord/child-settings.json "$CHILD_NEW"; then OWN_COMMANDS=1; fi
put coord/child-settings.json < "$CHILD_NEW"
rm -f "$CHILD_NEW"
merge_settings coord/child-settings.json "$USER_RULES
Bash($VIEW_BIN *)
Bash($MEMORY_BIN *)
Bash(grep *)
Bash(sleep *)
Bash(ls *)
Bash(git fetch origin)
Bash(git merge origin/*)
Bash(git merge --abort)
$PLAN_TOOL"

# Ce que le coordinateur peut faire sans te demander : ses propres scripts et le dossier
# de coordination. Sans cela, le suivi automatique s'arrête sur une demande d'autorisation
# quand tu n'es pas devant l'écran.
COORD_RULES="Bash($KB_BIN *)
Bash(grep *)
Bash(sleep *)
Bash(ls *)
Bash(graphify query *)
Bash(graphify path *)
Bash(graphify explain *)
Bash(coord/events.sh)
Bash(coord/spawn-child.sh *)
Bash(coord/list-repos.sh)
Bash(coord/status.sh)
Bash(coord/accounts.sh list)
Bash(coord/front.sh status)
Bash(coord/front.sh url)
Bash(coord/pause.sh)
Bash(coord/resume.sh)
Bash(coord/resume-child.sh *)
Bash(coord/clean-children.sh)
Bash(coord/child-log.sh *)
Bash(coord/graph.sh *)
Bash(coord/kb.sh *)
Bash(coord/schedule.sh *)
Bash(coord/view.sh *)
Bash(coord/memory.sh *)
$PLAN_TOOL
Bash(claude agents *)
Bash(claude logs *)
Read(/$COORD_DIR/**)
Edit(/$COORD_DIR/**)"

{
  printf '{\n  "crossSessionInbound": "accept",\n  "statusLine": {\n    "type": "command",\n'
  printf '    "command": "bash %s%s/coord/statusline.sh%s"\n  },\n' "$SQ" "$ROOT" "$SQ"
  printf '%s\n' "$LIGHT_JSON"
  if [ -n "$HOOKS_JSON" ]; then printf '%s\n' "$HOOKS_JSON"; fi
  printf '  "permissions": {\n    "allow": [\n'
  printf '%s\n' "$COORD_RULES" | json_array
  printf '    ],\n    "deny": [\n'
  printf 'Bash(cswap *)\nBash(claude-swap *)\nBash(coord/accounts.sh switch *)\nBash(coord/set-mode.sh *)\nBash(coord/relaunch-child.sh *)\nBash(gh pr merge *)\n%s\n' "$FRONT_DENY" | json_array
  printf '    ]\n  }\n}\n'
} | put coord/coordinator-settings.json
merge_settings coord/coordinator-settings.json "Bash(coord/schedule.sh *)
Bash(coord/view.sh *)
Bash(coord/memory.sh *)
$PLAN_TOOL"

# --------------------------------------------------------------------------
# Agents
# --------------------------------------------------------------------------
# Le modèle et l'effort du coordinateur et des enfants sont donnés au lancement
# (variables MODEL et EFFORT des scripts), pas dans ces deux fichiers.
put "$AGENTS_DIR/coordinator.md" < "$SRC/templates/agents/coordinator.md"

put "$AGENTS_DIR/child-lead.md" < "$SRC/templates/agents/child-lead.md"

put "$AGENTS_DIR/planner-reviewer.md" < "$SRC/templates/agents/planner-reviewer.md"

put "$AGENTS_DIR/editor.md" < "$SRC/templates/agents/editor.md"

put "$AGENTS_DIR/scout.md" < "$SRC/templates/agents/scout.md"

# --------------------------------------------------------------------------
# Workflow ship-task (livré directement, plus besoin de le faire écrire à la main)
# --------------------------------------------------------------------------
put "$WORKFLOWS_DIR/ship-task.js" < "$SRC/templates/workflows/ship-task.js"

# --------------------------------------------------------------------------
# Langue d'Helie : le module de traduction et ses catalogues, communs à tous les programmes
# --------------------------------------------------------------------------
mkdir -p "$FRONT_BIN_DIR/locales"
tool "$FRONT_BIN_DIR/i18n.py" < "$SRC/i18n.py"

tool "$FRONT_BIN_DIR/locales/fr.json" < "$SRC/locales/fr.json"
tool "$FRONT_BIN_DIR/VERSION" < "$SRC/VERSION"
# Avant kb, qui l'importe : un nouveau kb ne doit jamais trouver l'ancien memfile.py.
tool "$FRONT_BIN_DIR/memfile.py" < "$SRC/memfile.py"
chmod +x "$MEMORY_BIN"

# --------------------------------------------------------------------------
# Base de connaissances : recherche locale (équivalent du RAG des projets)
# --------------------------------------------------------------------------
tool "$KB_BIN" < "$SRC/kb"
chmod +x "$KB_BIN"

# --------------------------------------------------------------------------
# Front de suivi : un petit serveur local, commun à tous les projets
# --------------------------------------------------------------------------
tool "$FRONT_BIN_DIR/front.py" < "$SRC/front.py"

tool "$FRONT_BIN_DIR/ui.py" < "$SRC/ui.py"

tool "$FRONT_BIN_DIR/planning.py" < "$SRC/planning.py"

tool "$FRONT_BIN_DIR/webpush.py" < "$SRC/webpush.py"

tool "$FRONT_BIN_DIR/customview.py" < "$SRC/customview.py"
chmod +x "$VIEW_BIN"

tool "$FRONT_BIN_DIR/planmcp.py" < "$SRC/planmcp.py"
chmod +x "$PLAN_BIN"
# Ce fichier dit à Claude Code de lancer l'outil de plan pour chaque session du projet (option --mcp-config),
# et de le charger d'emblée : la session s'en sert sans avoir à le chercher.
# L'outil de plan y est toujours remis à jour ; les programmes que tu as activés depuis le front (extensions de l'app
# Claude) y restent.
python3 - "$PLAN_BIN" coord/mcp.json <<'__PY__' | tool coord/mcp.json
import json, sys
plan, path = sys.argv[1], sys.argv[2]
try:
    with open(path, encoding="utf-8") as f:
        config = json.load(f)
    servers = config.get("mcpServers") if isinstance(config, dict) else None
    if not isinstance(servers, dict):
        servers = {}
except (OSError, ValueError):
    servers = {}
merged = {"helie": {"command": "python3", "args": [plan], "alwaysLoad": True}}
merged.update({k: v for k, v in servers.items() if k not in ("helie", "orbite")})  # « orbite » : l'ancien nom d'Helie
print(json.dumps({"mcpServers": merged}, ensure_ascii=False))
__PY__

tool "$FRONT_BIN_DIR/accounts.py" < "$SRC/accounts.py"
tool "$FRONT_BIN_DIR/autoswitch.py" < "$SRC/autoswitch.py"

tool "$FRONT_BIN_DIR/stats.py" < "$SRC/stats.py"

tool "$FRONT_BIN_DIR/codestats.py" < "$SRC/codestats.py"

tool "$FRONT_BIN_DIR/naming.py" < "$SRC/naming.py"

# Avant front.sh et la relance du front : il charge ce fichier (démarrage automatique sous Linux).
tool "$FRONT_BIN_DIR/service.sh" < "$SRC/service.sh"
tool "$FRONT_SH" < "$SRC/front.sh"
chmod +x "$FRONT_SH"

{
  printf '# %s\n' "$(t "Settings of the tracking front (shared by all projects).")"
  printf "FRONT_PORT='8765'       # %s\n" "$(t "local port, on this computer only")"
  printf "FRONT_TS_PORT='8443'    # %s\n" "$(t "port published on your Tailscale network")"
  printf "FRONT_TAILSCALE='on'    # %s\n" "$(t "off: the front stays readable on this computer only")"
  printf "FRONT_AUTOSTART='on'    # %s\n" "$(t "on: once started, the front restarts by itself when you log in (macOS, or Linux with systemd --user)")"
  printf "FRONT_ACTIONS='on'      # %s\n" "$(t "off: read-only, the front no longer offers to switch account")"
  printf "FRONT_UPDATE_CHECK='on' # %s\n" "$(t "off: the front no longer looks on pypi.org for a new version of Helie")"
} | keep "$FRONT_DIR/config.env"

# Inscrit ce projet dans la liste du front (une ligne : nom, dossier de coordination, dossier du projet).
FRONT_NAME="$(python3 - "$FRONT_DIR/projects.tsv" "$PROJECT" "$COORD_DIR" "$ROOT" <<'__PY__'
import os, re, sys
path, name, coord, root = sys.argv[1:5]
rows = []
try:
    with open(path, encoding="utf-8") as f:
        for line in f.read().splitlines():
            p = line.split("\t")
            if len(p) >= 2 and p[1] != coord and p[2:3] != [root]:  # ni ce projet sous un autre dossier
                rows.append(p)
except OSError:
    pass
slug = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-") or "projet"  # i18n-ok : identifiant du projet dans le front, gardé tel quel
rows = [p for p in rows if p[0] != slug or any(os.path.isdir(d) for d in p[1:3])]  # projet et coordination disparus : nom libre
used = {p[0] for p in rows}
base, n = slug, 2
while slug in used:
    slug = "%s-%d" % (base, n)
    n += 1
rows.append([slug, coord, root])
with open(path, "w", encoding="utf-8") as f:
    for p in rows:
        f.write("\t".join(p) + "\n")
print(slug)
__PY__
)"
t "front: project registered under the name %s" "$FRONT_NAME"

# Le dossier coord/ contient des chemins propres à ce Mac : on le tient hors de git, sans rien committer.
if [ "$PROJECT_MODE" = "single" ] && [ -d .git/info ]; then
  grep -qxF 'coord/' .git/info/exclude 2>/dev/null || printf 'coord/\n' >> .git/info/exclude
fi
# Si le front de cette installation tourne et que son programme vient de changer, on le recharge. « De cette
# installation » : son fichier pid, dans FRONT_DIR, désigne un processus vivant. Un autre front qui répondrait sur le
# même port (celui d'un autre HOME, sur le même Mac) n'est pas le nôtre : on n'y touche pas.
front_here() {
  local pid
  pid="$(cat "$FRONT_DIR/front.pid" 2>/dev/null)" || return 1
  case "$pid" in ''|*[!0-9]*) return 1 ;; esac
  kill -0 "$pid" 2>/dev/null || return 1
  local url
  url="http://127.0.0.1:$(. "$FRONT_DIR/config.env" 2>/dev/null; echo "${FRONT_PORT:-8765}")/healthz"
  if command -v curl >/dev/null 2>&1; then
    curl -s -m 2 -D - -o /dev/null "$url" 2>/dev/null | grep -qi '^x-coord-front'
    return
  fi
  python3 -I - "$url" <<'__PY__' 2>/dev/null
import sys, urllib.error, urllib.request
try:
    r = urllib.request.build_opener(urllib.request.ProxyHandler({})).open(sys.argv[1], timeout=2)
except urllib.error.HTTPError as exc:
    r = exc
sys.exit(0 if "x-coord-front" in r.headers else 1)
__PY__
}
if [ "${FRONT_CHANGED:-0}" = "1" ] && front_here; then
  RELOAD_OUT="$("$FRONT_SH" restart 2>&1)" || true
  t "front: reloaded with its new version"
  # i18n-ok : motifs lus dans la sortie de front.sh, dans les deux langues
  printf '%s\n' "$RELOAD_OUT" | grep -E 'Automatic restart|[Ss]tartup registration|failed|not answering|doesn.t start|Redémarrage automatique|Inscription au démarrage|échoué|ne répond pas|ne démarre pas' | sed 's/^/  /' || true
fi

# --------------------------------------------------------------------------
# Scripts
# --------------------------------------------------------------------------
# Les messages du shell dans la langue d'Helie : les scripts de coord/ chargent ce fichier.
printf '%s\n' "$I18N_SH" | tool coord/i18n.sh
printf '%s' "$I18N_SH" | tool "$FRONT_BIN_DIR/i18n.sh"  # pour front.sh ; même contenu que i18n.sh du dépôt

# A copy of this script and of its files stays next to the front: the front runs it when you add a project from it.
# It comes after the last file installed next to the front (i18n.sh above). The script itself is copied last, and
# only once all its files are there: a copy that fails half way leaves the previous script in place.
if ! [ "$SRC" -ef "$FRONT_BIN_DIR" ]; then
  helie_failed=""
  for helie_file in "${HELIE_FILES[@]}" install-coordinator.sh; do
    helie_from="$SRC/$helie_file"
    if [ "$helie_file" = install-coordinator.sh ]; then helie_from="$SRC/$(basename "$helie_self")"; fi
    helie_to="$FRONT_BIN_DIR/$helie_file"
    if ! same_file "$helie_from" "$helie_to"; then
      if ! { mkdir -p "$(dirname "$helie_to")" && cp "$helie_from" "$helie_to.tmp" && mv "$helie_to.tmp" "$helie_to"; } 2>/dev/null; then
        rm -f "$helie_to.tmp" 2>/dev/null || true
        helie_failed="$helie_file"
        break
      fi
    fi
  done
  if [ -n "$helie_failed" ]; then
    t "Warning: %s could not be copied next to the front, in %s. Run this installer again before adding a project from the front." "$helie_failed" "$FRONT_BIN_DIR" >&2
  fi
fi

tool coord/statusline.sh < "$SRC/templates/coord/statusline.sh"

tool coord/list-repos.sh < "$SRC/templates/coord/list-repos.sh"

tool coord/session-context.py < "$SRC/templates/coord/session-context.py"

tool coord/ask-permission.py < "$SRC/templates/coord/ask-permission.py"

tool coord/child-opts.sh < "$SRC/templates/coord/child-opts.sh"

tool coord/spawn-child.sh < "$SRC/templates/coord/spawn-child.sh"

tool coord/start-coordinator.sh < "$SRC/templates/coord/start-coordinator.sh"

tool coord/status.sh < "$SRC/templates/coord/status.sh"

tool coord/kb.sh < "$SRC/templates/coord/kb.sh"

tool coord/schedule.sh < "$SRC/templates/coord/schedule.sh"

tool coord/memory.sh < "$SRC/templates/coord/memory.sh"

tool coord/view.sh < "$SRC/templates/coord/view.sh"

tool coord/graph.sh < "$SRC/templates/coord/graph.sh"

tool coord/overview.py < "$SRC/templates/coord/overview.py"

tool coord/service.sh < "$SRC/service.sh"

tool coord/watch.sh < "$SRC/templates/coord/watch.sh"

tool coord/events.sh < "$SRC/templates/coord/events.sh"

tool coord/pause.sh < "$SRC/templates/coord/pause.sh"

tool coord/resume.sh < "$SRC/templates/coord/resume.sh"

tool coord/accounts.sh < "$SRC/templates/coord/accounts.sh"

tool coord/front.sh < "$SRC/templates/coord/front.sh"

tool coord/clean-children.sh < "$SRC/templates/coord/clean-children.sh"

tool coord/child-sessions.py < "$SRC/templates/coord/child-sessions.py"

tool coord/resume-child.sh < "$SRC/templates/coord/resume-child.sh"

tool coord/relaunch-child.sh < "$SRC/templates/coord/relaunch-child.sh"

tool coord/set-mode.sh < "$SRC/templates/coord/set-mode.sh"

tool coord/child-log.sh < "$SRC/templates/coord/child-log.sh"

chmod +x coord/*.sh

# --------------------------------------------------------------------------
# Instructions, mémoire, connaissances
# --------------------------------------------------------------------------
{
  t "# Project instructions"
  echo
  t "Standing rules, read by the coordinator and by every child at startup."
  t "Stay under 16,000 characters. Rules specific to a repository go in its CLAUDE.md."
  echo
  t "## What this project is for"
  echo
  t "## Where the work happens"
  t "- Repositories concerned:"
  t "- Starting branch:"
  t "- Branch and PR naming:"
  echo
  t "## How a child checks its work before saying it has finished"
  echo
  t "## What to do when something is missing"
  t "- If a repository, a secret, an API or a tool is unreachable: say exactly what is missing and stop. Do not substitute, do not simulate, do not guess."
  echo
  t "## What needs my agreement first"
  t "- Merging, force-pushing, changing the CI configuration."
} | keep "$COORD_DIR/project/INSTRUCTIONS.md"

t "Note: for your workflows, optimize tokens. Use opus xhigh when you need to check things and think with a lot of intelligence, sonnet xhigh to apply very precise changes given by opus, and haiku xhigh for quick exploration or ultra-precise tasks given by sonnet." | keep "$COORD_DIR/project/WORKFLOW_PROMPT.md"

{
  t "# Project memory (index)"
  echo
  printf '## %s\n' "$(t "Where things stand")"
  echo
  printf '## %s\n' "$(t "My rules")"
  echo
  printf '## %s\n' "$(t "Reference")"
} | keep "$COORD_DIR/project/MEMORY.md"

{
  t "# Task: <short title, a few words>"
  echo
  printf '## %s\n' "$(t "Repository")"
  echo
  printf '## %s\n' "$(t "Goal")"
  echo
  t "## Files involved"
  echo
  t "## Acceptance criteria"
  echo
  t "## Forbidden"
  echo
  t "## Plan validation by the coordinator before the edits? (yes/no)"
} | keep "$COORD_DIR/children/_template/TASK.md"

{
  t "# Extra folders or files to index in place, one path per line."
  t "# Example: ~/Git/my-project/api/docs"
} | keep "$COORD_DIR/kb/sources.txt"

# Les fichiers de mémoire écrits avant que leur date soit tenue reçoivent celle de leur dernière écriture.
if [ -f "$MEMORY_BIN" ]; then python3 "$MEMORY_BIN" --dir "$COORD_DIR" dates 2>/dev/null || true; fi
# La mémoire d'une tâche vit désormais dans la mémoire commune du projet. Ce qu'un enfant lancé avant
# avait noté dans son propre dossier y est repris, une fois ; son ancien fichier reste où il est.
if [ -d "$COORD_DIR/children" ] && [ -f "$MEMORY_BIN" ]; then
  for old in "$COORD_DIR"/children/*/MEMORY.md; do
    [ -f "$old" ] || continue
    child="$(basename "$(dirname "$old")")"
    case "$child" in _*) continue ;; esac
    if grep -qv -e '^[[:space:]]*#' -e '^[[:space:]]*$' "$old"; then
      # i18n-ok : memfile répond « Créé : <chemin> » en français, « <chemin> » puis « (created) » en anglais
      made="$(python3 "$MEMORY_BIN" --dir "$COORD_DIR" task "$child" 2>/dev/null | sed -n -e 's/^Créé : //p' -e '/^(created)$/{x;p;}' -e h || true)"
      if [ -n "$made" ]; then t "task memory carried over into the project memory: %s" "$made"; fi
    fi
  done
fi

# --------------------------------------------------------------------------
# Suite
# --------------------------------------------------------------------------
# Le système sait-il relancer le superviseur et le front à la connexion, et retenir la mise en veille ? launchd sur
# macOS, les unités « systemd --user » sous Linux quand elles répondent (service.sh).
# shellcheck source=/dev/null
. "$SRC/service.sh"
starts_by_itself() { [ "$(uname -s)" = "Darwin" ] || svc_ok; }
NEW_FILES="$(find "$AGENTS_DIR" "$WORKFLOWS_DIR" coord -maxdepth 1 -name '*.new' 2>/dev/null | sort || true)"
if [ -n "$NEW_FILES" ]; then
  echo
  t "These files already existed and differ: their new version is next to them, to compare and then rename."
  printf '%s\n' "$NEW_FILES" | sed 's/^/  - /'
fi
echo
if [ "$MAX_CHILDREN" = "1" ]; then CHILDREN_TXT="$(t "1 child at a time")"; else CHILDREN_TXT="$(t "%s children at a time" "$MAX_CHILDREN")"; fi
if [ "$PROJECT_MODE" = "multi" ]; then
  t "Installation complete: multi-repository project (profile %s, %s)." "$PROFILE" "$CHILDREN_TXT"
  t "Repositories detected:"
  coord/list-repos.sh | sed 's/^/  - /'
else
  t "Installation complete: single-repository project (profile %s, %s)." "$PROFILE" "$CHILDREN_TXT"
fi
t "Coordination folder: %s" "$COORD_DIR"
echo
t "Next steps:"
if [ "$USER_LEVEL" = "1" ]; then
  t "1. Nothing to commit: agents and workflow are in %s." "$CLAUDE_HOME"
else
  t "1. Commit .claude/agents and .claude/workflows: children work in"
  t "   worktrees, which only see what is committed."
fi
t "2. Fill in %s/project/INSTRUCTIONS.md (the project's standing rules)." "$COORD_DIR"
t "3. Drop your documents in %s/knowledge, then check with: coord/kb.sh status" "$COORD_DIR"
t "4. Read coord/child-settings.json again: it is the list of what children do without asking you."
if [ -z "$OWN_COMMANDS" ]; then
  t "   No test command declared: add them (or run again with ALLOW_CMDS='npm test,npm run lint'),"
  t "   otherwise each child will stop to ask you for permission to run the tests."
fi
t "5. For search by meaning, install the local model once: ollama pull bge-m3"
t "6. Open claude once in each repository of the project and accept the trust prompt."
t "   Without it the children do not start (“Workspace not trusted”); approving the parent folder is not enough."
# Vérification au mieux, en lecture seule : dépôts que Claude Code ne connaît pas encore comme approuvés.
UNTRUSTED="$(python3 - "$ROOT" "$PROJECT_MODE" <<'__PY__' 2>/dev/null || true
import json, os, sys
root, mode = sys.argv[1], sys.argv[2]
cfg_dir = os.environ.get("CLAUDE_CONFIG_DIR")
path = os.path.join(cfg_dir, ".claude.json") if cfg_dir else os.path.expanduser("~/.claude.json")
try:
    projects = json.load(open(path)).get("projects", {})
except Exception:
    sys.exit(0)
if mode == "multi":
    repos = sorted(os.path.join(root, d) for d in os.listdir(root)
                   if not d.startswith(".") and os.path.exists(os.path.join(root, d, ".git")))
else:
    repos = [root]
for r in repos:
    if not (projects.get(r) or {}).get("hasTrustDialogAccepted"):
        print(r)
__PY__
)"
if [ -n "$UNTRUSTED" ]; then
  t "   To do for these repositories, which do not seem approved yet:"
  printf '%s\n' "$UNTRUSTED" | sed 's/^/     - /'
fi
t "7. Start the coordinator: coord/start-coordinator.sh (it also starts the supervisor)"
t "8. Open the overview: %s/overview.html" "$COORD_DIR"
if [ "$FRONT_ON" = "on" ]; then
  t "   From your other devices: the tracking front starts with the supervisor; coord/front.sh url"
  t "   gives its address on your Tailscale network (this project appears there under the name %s)." "$FRONT_NAME"
fi
echo
t "Good to know:"
t "- Remote Control is enabled on the coordinator. For background children, the documentation does not guarantee it."
t "- At the usage limit, children stop. The coordinator relaunches them at the reset,"
t "  or right away if you tell it you switched account."
t "- Permission mode: %s (CHILD_PERMISSION_MODE and COORD_PERMISSION_MODE in coord/config.env)." "$PERM_MODE"
t "- Model and effort: coordinator %s / %s, children %s / %s, ultracode %s." "$COORD_MODEL" "$COORD_EFFORT" "$CHILD_MODEL" "$CHILD_EFFORT" "$CHILD_ULTRACODE"
t "  They can be changed from the front (project page, “Settings”) and apply to sessions launched afterwards."
t "  Workflow instruction for children in ultracode mode: %s/project/WORKFLOW_PROMPT.md" "$COORD_DIR"
t "- A blocked child triggers a notification; coord/child-log.sh <name> shows what it is waiting for,"
t "  claude attach <id> opens it, coord/resume-child.sh <name> relaunches it if it is stopped."
t "- PR merging: AUTO_MERGE='%s'. When on, the supervisor merges the PR of a finished child as soon as" "$AUTO_MERGE"
t "  its CI is green (method %s). Can be set from the front, project page, “Settings”." "$MERGE_METHOD"
t "- When a PR is merged, the supervisor deletes the child's session and working folder"
t "  (AUTO_CLEAN='%s' in coord/config.env). By hand: coord/clean-children.sh [name]." "$AUTO_CLEAN"
if [ "$(uname -s)" = "Darwin" ]; then
  t "- The supervisor prevents sleep as long as it runs. To stop it: coord/watch.sh stop"
elif starts_by_itself; then
  t "- The supervisor asks the system not to sleep as long as it runs (a machine without a desktop may refuse"
  t "  part of it). To stop it: coord/watch.sh stop"
fi
if [ "$FRONT_ON" = "on" ]; then
  t "- The front also lets you add a project and start its coordinator, without going through the terminal."
  t "- Switching account: the front lists your accounts and offers the switch (it relaunches the children on the new"
  t "  account, in the same sessions). It relies on claude-swap: install it (uv tool install claude-swap),"
  t "  then add your accounts from the front (“Add an account”): you sign in yourself on Claude's page"
  t "  and paste the code. The weekly limit shown is that of the active account, and each account has its own."
fi
if ! starts_by_itself; then
  t "- After a restart of this computer, start the front and the supervisor again: coord/start-coordinator.sh (then coord/resume-child.sh --all)."
elif [ "$AUTOSTART_ON" = "on" ]; then
  if [ "$(uname -s)" = "Darwin" ]; then
    t "- Once started, the supervisor and the front restart by themselves when you log in after a"
    t "  restart of this computer. The coordinator and the children, however, do not restart by themselves: run"
    t "  coord/start-coordinator.sh again, then coord/resume-child.sh --all."
  else
    t "- Once started, the supervisor and the front restart by themselves when you log in after a restart"
    t "  of this computer. The coordinator and the children, however, do not restart by themselves: run"
    t "  coord/start-coordinator.sh again, then coord/resume-child.sh --all."
  fi
elif [ "$(uname -s)" != "Darwin" ]; then
  t "- After a restart of this computer, start the front and the supervisor again: coord/start-coordinator.sh (then coord/resume-child.sh --all)."
fi
t "- Without the Ollama model, knowledge search works by keywords only."
