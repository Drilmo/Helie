#!/usr/bin/env python3
"""Hook « PermissionRequest » : passe au front une demande d'autorisation et attend ta réponse.

Claude Code lance ce programme quand une session s'apprête à te demander une autorisation.
Il écrit la demande dans le dossier du front, que les sessions n'ont pas le droit de lire ni
d'écrire, puis attend. Le front te la montre ; ta réponse (autoriser ou refuser) revient ici
et Claude Code l'applique. Ce programme ne décide jamais rien lui-même :
  - sans réponse avant la fin du délai, il se tait et Claude Code affiche son dialogue habituel ;
  - si le front ne tourne pas, ou si le projet n'y est pas inscrit, il se tait tout de suite ;
  - une règle d'interdiction du projet l'emporte toujours sur un accord donné ici.
"""
import json
import os
import re
import secrets
import socket
import sys
import time

WAIT = 43200 - 120  # un peu moins que le délai du hook dans les réglages de la session
SKIP = {"AskUserQuestion", "ExitPlanMode"}  # questions posées à toi : elles gardent leur dialogue


def config(path):
    cfg = {}
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if "=" in line and not line.startswith("#"):
                    k, v = line.split("=", 1)
                    cfg[k] = v.split("#", 1)[0].strip().strip("'")
    except OSError:
        pass
    return cfg


def main():
    try:
        req = json.load(sys.stdin)
    except ValueError:
        return 0
    sid = str(req.get("session_id") or "")
    if req.get("tool_name") in SKIP or not re.match(r"^[A-Za-z0-9-]{8,64}$", sid):
        return 0
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cfg = config(os.path.join(root, "coord", "config.env"))
    front_sh = cfg.get("FRONT_SH") or ""
    if cfg.get("FRONT") != "on" or not front_sh:
        return 0
    front = cfg.get("FRONT_DIR") or os.path.join(os.path.dirname(os.path.dirname(front_sh)), "_front")
    slug = ""
    try:
        with open(os.path.join(front, "projects.tsv"), encoding="utf-8") as f:
            for line in f:
                parts = line.rstrip("\n").split("\t")
                if len(parts) >= 3 and os.path.realpath(parts[2]) == os.path.realpath(root):
                    slug = parts[0]
                    break
    except OSError:
        return 0
    if not re.match(r"^[A-Za-z0-9._-]+$", slug):
        return 0
    port = config(os.path.join(front, "config.env")).get("FRONT_PORT") or "8765"
    try:  # personne ne répondra si le front ne tourne pas
        socket.create_connection(("127.0.0.1", int(port)), timeout=1).close()
    except (OSError, ValueError):
        return 0

    folder = os.path.join(front, "asks", slug)
    ask = secrets.token_hex(8)
    request = os.path.join(folder, "%s.%s.json" % (sid, ask))
    answer = os.path.join(folder, "%s.%s.answer" % (sid, ask))
    try:
        os.makedirs(folder, mode=0o700, exist_ok=True)
        tmp = request + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"id": ask, "session_id": sid, "cwd": req.get("cwd"), "tool": req.get("tool_name"),
                       "input": req.get("tool_input"), "mode": req.get("permission_mode"),
                       "asked_at": time.time()}, f, ensure_ascii=False)
        os.replace(tmp, request)
    except OSError:
        return 0
    decision = None
    try:
        end, beat = time.time() + WAIT, 0.0
        while time.time() < end and os.path.exists(request):
            time.sleep(1.5)
            try:
                with open(answer, encoding="utf-8") as f:
                    got = json.load(f)
            except (OSError, ValueError):
                got = None
            if isinstance(got, dict) and got.get("id") == ask and got.get("behavior") in ("allow", "deny"):
                decision = {"behavior": got["behavior"]}
                if got["behavior"] == "deny":
                    decision["message"] = str(got.get("message") or "Denied from the tracking front.")[:1000]
                break
            if time.time() - beat > 15:  # signe de vie : le front ignore une demande que plus personne n'attend
                beat = time.time()
                try:
                    os.utime(request)
                except OSError:
                    pass
    finally:
        for path in (request, answer):
            try:
                os.remove(path)
            except OSError:
                pass
    if decision:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": decision}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
