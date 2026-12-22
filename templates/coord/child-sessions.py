#!/usr/bin/env python3
# Sessions en arrière-plan des enfants de ce projet, une par ligne :
# <id> <état> <activité> <id de conversation> <nom>, avec le numéro du processus (ou -) avant le nom si --pid est donné.
# Usage : claude agents --json --all | child-sessions.py <COORD_DIR> <ROOT> [nom] [--pid]
import json, os, sys

pids = "--pid" in sys.argv
if pids:
    sys.argv.remove("--pid")
coord, root = sys.argv[1], os.path.realpath(sys.argv[2])
only = sys.argv[3] if len(sys.argv) > 3 else None
raw = sys.stdin.read()
start = raw.find("[")
try:
    data = json.loads(raw[start:]) if start >= 0 else []
except ValueError:
    data = []
cdir = os.path.join(coord, "children")
names = {d for d in os.listdir(cdir) if d != "_template"} if os.path.isdir(cdir) else set()
latest = {}
for s in data:
    if not isinstance(s, dict) or s.get("kind") != "background" or not s.get("id"):
        continue
    name = s.get("name")
    if name not in names or (only and name != only):
        continue
    cwd = os.path.realpath(s.get("cwd") or "")
    if not (cwd == root or cwd.startswith(root + os.sep)):
        continue
    if name not in latest or (s.get("startedAt") or 0) >= (latest[name].get("startedAt") or 0):
        latest[name] = s
for name in sorted(latest):
    s = latest[name]
    print(s["id"], s.get("state") or "?", s.get("status") or "-", s.get("sessionId") or "-",
          *([s.get("pid") or "-"] if pids else []), name)
