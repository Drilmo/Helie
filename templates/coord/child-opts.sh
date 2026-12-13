# Options de lancement d'un enfant. Fichier lu (source) par spawn-child.sh et relaunch-child.sh,
# après coord/config.env. Il définit MODEL, EFFORT, ULTRA (on|off), SETTINGS_FILE, ULTRA_NOTE
# et le tableau EXTRA (options de plus pour claude).
# Pour un lancement précis : MODEL=, EFFORT=, ULTRACODE=on|off en variables d'environnement.
MODEL="${MODEL:-${CHILD_MODEL:-opus}}"
EFFORT="${EFFORT:-${CHILD_EFFORT:-high}}"
ULTRA="${ULTRACODE:-${CHILD_ULTRACODE:-off}}"
# Ancienne écriture : l'effort « ultracode » voulait dire effort très élevé, ultracode activé.
if [ "$EFFORT" = "ultracode" ]; then EFFORT="xhigh"; ULTRA="on"; fi
SETTINGS_FILE="$ROOT/coord/child-settings.json"
EXTRA=()
ULTRA_NOTE=""
if [ "$ULTRA" = "on" ]; then
  # Ultracode est un réglage de Claude Code, distinct du niveau d'effort : il s'active par le fichier
  # de réglages de la session. Ce fichier est dérivé de child-settings.json à chaque lancement, pour
  # suivre tes règles ; il autorise en plus les workflows que l'enfant écrit lui-même.
  SETTINGS_FILE="$ROOT/coord/child-settings.ultracode.json"
  python3 - "$ROOT/coord/child-settings.json" "$SETTINGS_FILE" <<'__PY__'
import json, os, sys
src, dst = sys.argv[1], sys.argv[2]
with open(src, encoding="utf-8") as f:
    data = json.load(f)
data["ultracode"] = True
allow = data.setdefault("permissions", {}).setdefault("allow", [])
if "Workflow" not in allow:
    allow.insert(0, "Workflow")
tmp = dst + ".tmp"
with open(tmp, "w", encoding="utf-8") as f:
    json.dump(data, f, ensure_ascii=False, indent=2)
    f.write("\n")
os.replace(tmp, dst)
__PY__
  # La consigne de workflows du projet (facultative) est ajoutée aux instructions système de l'enfant.
  WF_FILE="$COORD_DIR/project/WORKFLOW_PROMPT.md"
  if [ -f "$WF_FILE" ] && grep -q '[^[:space:]]' "$WF_FILE"; then
    EXTRA+=(--append-system-prompt "Project instruction for the workflows you design. It sets the model and the effort of each agent (model and effort options of each agent()):
$(head -c 16000 "$WF_FILE")")
  fi
  ULTRA_NOTE=" Ultracode is enabled for this session: instead of launching /ship-task, design and launch your own workflows (Workflow tool) to carry out the task, in the order understand, plan, edit, check, applying the workflow instruction given at the end of your system instructions if there is one. Your agents neither commit nor push, follow your rules on commands and give their result to you alone; you are the one who commits, pushes, opens the PR and talks to the coordinator. The rest of your instructions does not change: worktree, plan validation if the task asks for it, report to the coordinator."
fi
