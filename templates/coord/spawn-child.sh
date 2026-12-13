#!/usr/bin/env bash
# Lance une session enfant en arrière-plan dans un dépôt du projet.
# Elle passe dans son propre worktree avant de modifier quoi que ce soit.
# Usage : coord/spawn-child.sh <nom> [--repo <dépôt>] [--task <fichier-tâche>]
#         --repo est obligatoire pour un projet multi-dépôts (voir coord/list-repos.sh)
# Variables : MODEL, EFFORT, ULTRACODE=on|off, PERMISSION_MODE (défauts dans coord/config.env,
#             réglables depuis le front : page du projet, « Réglages »)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
# shellcheck source=/dev/null
source coord/config.env
# shellcheck source=/dev/null
. "$ROOT/coord/i18n.sh" 2>/dev/null || t() { local f="$1"; shift; printf -- "$f\n" "$@"; }

if [ -e "$COORD_DIR/PAUSED" ]; then
  echo "Project paused: no child is launched. Resume with coord/resume.sh." >&2
  exit 1
fi

USAGE="usage: coord/spawn-child.sh <name> [--repo <repo>] [--task <task-file>]"
NAME="${1:?$USAGE}"
shift
case "$NAME" in
  *[!A-Za-z0-9._-]*) echo "Invalid name: letters, digits, dot, hyphen and underscore only." >&2; exit 1 ;;
esac
REPO_REL=""
TASK_FILE=""
while [ $# -gt 0 ]; do
  case "$1" in
    --repo) REPO_REL="${2:?--repo needs a repository name}"; shift 2 ;;
    --task) TASK_FILE="${2:?--task needs a file}"; shift 2 ;;
    *) TASK_FILE="$1"; shift ;;
  esac
done

if [ "${PROJECT_MODE:-single}" = "multi" ]; then
  if [ -z "$REPO_REL" ]; then
    echo "Multi-repository project: give the repository with --repo. Available repositories:" >&2
    coord/list-repos.sh >&2
    exit 1
  fi
  case "$REPO_REL" in
    */*|.|..) echo "--repo expects the name of a direct subfolder of the project." >&2; exit 1 ;;
  esac
  WORKDIR="$ROOT/$REPO_REL"
  [ -e "$WORKDIR/.git" ] || { echo "Not a git repository: $WORKDIR" >&2; exit 1; }
else
  REPO_REL="."
  WORKDIR="$ROOT"
fi

if [ -z "$TASK_FILE" ]; then TASK_FILE="$COORD_DIR/children/$NAME/TASK.md"; fi
case "$TASK_FILE" in
  /*) ;;
  *) TASK_FILE="$ROOT/$TASK_FILE" ;;
esac
# shellcheck source=/dev/null
source coord/child-opts.sh
MODE="${PERMISSION_MODE:-${CHILD_PERMISSION_MODE:-acceptEdits}}"

[ -f "$TASK_FILE" ] || { echo "Task not found: $TASK_FILE" >&2; exit 1; }
mkdir -p "$COORD_DIR/children/$NAME"
# La mémoire de sa tâche vit dans la mémoire commune du projet, là où toutes les sessions lisent et écrivent :
# un fichier à la forme convenue, déjà cité dans l'index.
MEMORY_TOOL="$(dirname "$KB_BIN")/memfile.py"
MEMORY_NOTE=""
if [ -f "$MEMORY_TOOL" ]; then
  MEMORY_FILE="$(python3 "$MEMORY_TOOL" --dir "$COORD_DIR" task "$NAME" --tache "$TASK_FILE" 2>/dev/null | sed -e 's/^Créé : //' -e 's/^Déjà là : //' | head -n 1 || true)"  # i18n-ok : sortie de memfile en français, lue ; en anglais la première ligne est déjà le chemin
  if [ -n "$MEMORY_FILE" ] && [ -f "$MEMORY_FILE" ]; then
    MEMORY_NOTE=" Memory of your task: $MEMORY_FILE. Project memory command: $MEMORY_TOOL --dir '$COORD_DIR'."
  fi
fi

KB_CMD="$KB_BIN --dir '$COORD_DIR'"
if [ "$REPO_REL" = "." ]; then GRAPH_FILE="$COORD_DIR/graph/main.json"; else GRAPH_FILE="$COORD_DIR/graph/$REPO_REL.json"; fi
GRAPH_NOTE=""
if [ -f "$GRAPH_FILE" ]; then GRAPH_NOTE=" Code graph file of your repository: $GRAPH_FILE."; fi
# Si le projet a une vue personnalisée, l'enfant y tient sa tâche à jour : on lui en donne la commande.
VIEW_NOTE=""
VIEW_TOOL="$(dirname "$KB_BIN")/customview.py"
if [ -f "$COORD_DIR/view/index.html" ] && [ -f "$VIEW_TOOL" ]; then
  VIEW_NOTE=" Project view command: $VIEW_TOOL --dir '$COORD_DIR'."
fi
PROMPT="Your session name is '$NAME'. Coordination folder: $COORD_DIR. Project folder: $ROOT. Your repository: $WORKDIR. Command to search the project knowledge: $KB_CMD.$GRAPH_NOTE$VIEW_NOTE$MEMORY_NOTE Read the project instructions and memories, then carry out the task $TASK_FILE. The coordinator is called '${COORD_NAME:-coordinator}': you, the session '$NAME', report to it with SendMessage, at the end or if you are blocked.$ULTRA_NOTE Claude Code also shows this message to the agents you launch (workflow, Agent tool). If you are one of those agents, and not the session '$NAME' itself, nothing above is addressed to you: do only what your own instruction asks, write neither to the coordinator nor to another session (no SendMessage), touch neither the plan nor the project view, and give your result in your final reply."

# On note le mode et le dépôt : une session garde le mode de son lancement, il faut donc
# savoir lequel c'était pour la relancer correctement si le mode du projet change.
printf '%s\n' "$MODE" > "$COORD_DIR/children/$NAME/MODE"
printf '%s\n' "$WORKDIR" > "$COORD_DIR/children/$NAME/REPO"

# La tâche passe « en cours » dans la vue du projet, sans tokens ; l'enfant y tiendra ensuite ses étapes.
if [ -n "$VIEW_NOTE" ]; then
  VIEW_BY="$(t "the coordinator")" python3 "$VIEW_TOOL" --dir "$COORD_DIR" set "$NAME" --etat en-cours >/dev/null 2>&1 || true
fi

# L'outil de plan accompagne la session : son plan s'affiche dans le front tant qu'il n'est pas fini.
MCP=()
if [ -f "$ROOT/coord/mcp.json" ]; then MCP=(--mcp-config "$ROOT/coord/mcp.json"); fi

cd "$WORKDIR"
exec claude --bg \
  --name "$NAME" \
  --agent child-lead \
  --model "$MODEL" \
  --effort "$EFFORT" \
  --permission-mode "$MODE" \
  ${MCP[@]+"${MCP[@]}"} \
  --settings "$SETTINGS_FILE" \
  ${EXTRA[@]+"${EXTRA[@]}"} \
  "$PROMPT"
