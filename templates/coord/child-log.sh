#!/usr/bin/env bash
# Montre où en est un enfant, en texte simple : ses dernières actions (lues dans sa
# conversation enregistrée), puis la fin de son écran si sa session est ouverte
# (c'est là qu'apparaît une demande d'autorisation en attente).
# Usage : coord/child-log.sh <nom> [nombre de caractères d'écran, 1500 par défaut]
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
# shellcheck source=/dev/null
source coord/config.env
NAME="${1:?usage: coord/child-log.sh <name> [characters]}"
CHARS="${2:-1500}"
case "$CHARS" in ''|*[!0-9]*) echo "The number of characters must be a number." >&2; exit 1 ;; esac
LINE="$(claude agents --json --all 2>/dev/null | python3 coord/child-sessions.py "$COORD_DIR" "$ROOT" "$NAME" | head -1)"
if [ -z "$LINE" ]; then echo "No child session found for $NAME." >&2; exit 1; fi
read -r ID STATE _STATUS SID _NAME <<EOF
$LINE
EOF
echo "== $NAME: session $ID, state $STATE"
echo "== Latest actions"
python3 - "$SID" <<'__PY__'
import glob, json, os, sys
sid = sys.argv[1]
home = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
files = glob.glob(os.path.join(home, "projects", "*", sid + ".jsonl"))
if not files:
    print("(recorded conversation not found)")
    sys.exit(0)
rows = []
for line in open(files[0], errors="replace"):
    try:
        o = json.loads(line)
    except ValueError:
        continue
    m = o.get("message") or {}
    content = m.get("content")
    if o.get("type") == "assistant" and isinstance(content, list):
        for x in content:
            if not isinstance(x, dict):
                continue
            if x.get("type") == "text" and x.get("text", "").strip():
                rows.append("said: " + " ".join(x["text"].split())[:300])
            elif x.get("type") == "tool_use":
                i = x.get("input") or {}
                arg = i.get("command") or i.get("file_path") or i.get("name") or i.get("scriptPath") or i.get("to") or ""
                rows.append("tool: %s %s" % (x.get("name"), " ".join(str(arg).split())[-160:]))
    elif o.get("type") == "user" and isinstance(content, str) and content.strip():
        rows.append("received: " + " ".join(content.split())[:300])
for r in rows[-8:]:
    print("- " + r)
__PY__
case "$STATE" in
  working|blocked)
    echo "== End of the screen"
    claude logs "$ID" 2>&1 | python3 -c '
import re, sys
t = sys.stdin.read()
t = re.sub(r"\x1b\][^\x07\x1b]*(\x07|\x1b\\)", " ", t)
t = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", " ", t)
t = re.sub(r"\x1b.", " ", t)
t = re.sub(r"[─╌━▰▱]{3,}", "\n", t)
t = re.sub(r"[ \t]{2,}", " ", t)
t = re.sub(r"\n\s*\n+", "\n", t)
print(t[-int(sys.argv[1]):])
' "$CHARS" ;;
esac
