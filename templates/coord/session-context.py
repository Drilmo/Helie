#!/usr/bin/env python3
"""Donne à une session le contexte du projet, sans qu'elle ait à penser à le lire.

Branché sur trois hooks de Claude Code dans les réglages des sessions du projet (coordinateur et enfants) ; ce
que ce programme écrit est ajouté au contexte de la session.
  - SessionStart (démarrage, reprise, résumé de conversation) : les instructions du projet et l'index de sa mémoire.
  - UserPromptSubmit (chaque message reçu) : les passages de la mémoire en rapport avec ce message, retrouvés
    par la recherche locale, sans tokens. Pour un enfant, c'est le texte de sa tâche qui sert de question.
  - PostToolUse après l'outil de plan : le plan que la session vient de donner est gardé dans <COORD_DIR>/plans/,
    où le front le lit ; tant qu'il n'est pas fini, il lui est rappelé à chaque tour et après une reprise.
  - PostToolUse (après chaque fichier écrit ou modifié, et après chaque commande) : si un fichier de la mémoire du
    projet vient d'être écrit, sa date et sa ligne d'index sont tenues, et la session apprend aussitôt ce qui
    s'écarte de la forme convenue.
Les autres fichiers de mémoire restent lisibles à la demande, et cherchables.
"""
import json
import os
import re
import subprocess
import sys
import time

PARTS = (
    ("INSTRUCTIONS.md", 16000, "Project instructions: permanent rules that apply to you."),
    ("MEMORY.md", 16000, "Project memory (index). The other memory files it cites are in the same folder: "
                         "read the ones you need, or search them with the knowledge search."),
)

# La langue d'Helie, annoncée aux sessions (en anglais seul : la consigne n'est pas traduite).
LANG_NAMES = {"en": "English", "fr": "French"}
LANG_NOTE = ("Helie's language is %(name)s. Write in %(name)s everything the user may read: your replies and "
             "reports, the project memory (MEMORY.md and its files), task files (TASK.md: first line "
             "“# Task: …” in English, “# Tâche : …” in French), TOI files, the custom view, scheduled "  # i18n-ok : titre français d'une TASK.md, cité
             "instructions and your messages to other sessions. Keep identifiers as they are: file names (TOI, "
             "WAIT, RESOLVED, PR, tache-<name>.md), event names, states (a-faire, en-cours, fait, attend), "
             "overview.json groups, commands and their options. Commits, branches and pull requests follow the "
             "repository's own conventions. Program outputs may come in either language.")
LANG_CHANGED = "Helie's language has just changed. "

_I18N = {"mod": None}


def use_i18n(cfg):
    """i18n.py, installed next to kb (KB_BIN in coord/config.env). Without it, texts stay in English."""
    front = cfg.get("FRONT_DIR") or ""
    default = os.path.expanduser("~/.claude-coord/_front")
    given = os.environ.get("HELIE_DATA") or os.environ.get("ORBITE_DATA")  # ORBITE_DATA : l'ancien nom d'Helie
    if front and not given and os.path.realpath(front) != os.path.realpath(default):
        os.environ["HELIE_DATA"] = front  # the project's data folder (HELIE_DATA at install): its "lang" file
    folder = os.path.dirname(cfg.get("KB_BIN") or "")
    try:
        if folder and folder not in sys.path:
            sys.path.insert(0, folder)
        import i18n
        _I18N["mod"] = i18n
    except Exception:
        _I18N["mod"] = None
    return _I18N["mod"]


def lang_code(cfg):
    """Le code de la langue d'Helie : i18n.py s'il est là ; sinon HELIE_LANG, le fichier « lang », puis « en »."""
    mod = _I18N["mod"]
    if mod:
        try:
            code = mod.lang()
            if code in LANG_NAMES:
                return code
        except Exception:
            pass
    code = (os.environ.get("HELIE_LANG") or os.environ.get("ORBITE_LANG") or "").strip().lower()
    if code in LANG_NAMES:
        return code
    folder = os.environ.get("HELIE_DATA") or os.environ.get("ORBITE_DATA") or cfg.get("FRONT_DIR") or os.path.expanduser("~/.claude-coord/_front")
    try:
        with open(os.path.join(folder, "lang"), encoding="utf-8") as f:
            code = f.read().strip().lower()
    except OSError:
        code = ""
    return code if code in LANG_NAMES else "en"


def lang_file(coord, session_id):
    """Où est rangée la dernière langue annoncée à la session (même nettoyage de l'identifiant que le plan)."""
    sid = re.sub(r"[^A-Za-z0-9-]", "", str(session_id or ""))
    return os.path.join(coord, "plans", sid + ".lang") if sid else ""


def lang_note(coord, cfg, event, name):
    """La note de langue : toujours au démarrage d'une session ; à un message seulement si la langue a changé
    depuis la dernière annonce (pas d'annonce enregistrée : elle a changé)."""
    if name not in ("SessionStart", "UserPromptSubmit"):
        return ""
    code = lang_code(cfg)
    path = lang_file(coord, event.get("session_id"))
    if name == "UserPromptSubmit":
        if not path:
            return ""
        try:
            with open(path, encoding="utf-8") as f:
                if f.read().strip() == code:
                    return ""
        except OSError:
            pass
    if path:
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path + ".tmp", "w", encoding="utf-8") as f:
                f.write(code + "\n")
            os.replace(path + ".tmp", path)
        except OSError:
            pass
    note = LANG_NOTE % {"name": LANG_NAMES[code]}
    return (LANG_CHANGED + note) if name == "UserPromptSubmit" else note


def config(root):
    cfg = {}
    try:
        with open(os.path.join(root, "coord", "config.env"), encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if "=" in line and not line.startswith("#"):
                    k, v = line.split("=", 1)
                    cfg[k] = v.strip().strip("'")
    except OSError:
        pass
    return cfg


def at_start(coord):
    out = []
    for name, limit, title in PARTS:
        path = os.path.join(coord, "project", name)
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                text = f.read(limit + 1)
        except OSError:
            continue
        if not text.strip():
            continue
        cut = " [cut at %d characters: read the file for the rest]" % limit if len(text) > limit else ""
        out.append("=== %s\nFile: %s%s\n\n%s" % (title, path, cut, text[:limit].strip()))
    tasks = task_memories(coord)
    if tasks:
        out.append("=== Old task memories, kept by children launched before the memory became shared "
                   "(most recent first): open the one you need, or search them.\n" + "\n".join(tasks))
    if not out:
        return ""
    return ("Project context, provided automatically at the start of the session: you do not have to read the first "
            "two files, unless you are told they have changed since.\n\n" + "\n\n".join(out))


def task_memories(coord, limit=25):
    """Les mémoires que des enfants d'avant tenaient dans leur propre dossier, tant qu'elles n'ont pas été reprises
    dans la mémoire commune (project/tache-<nom>.md, citée par l'index) : son fichier, sa tâche, sa date."""
    base, rows = os.path.join(coord, "children"), []
    try:
        names = [n for n in os.listdir(base) if not n.startswith(("_", "."))]
    except OSError:
        return []
    for name in names:
        path = os.path.join(base, name, "MEMORY.md")
        try:
            st = os.stat(path)
            with open(path, encoding="utf-8", errors="replace") as f:
                if not [ln for ln in f.read(4000).splitlines() if ln.strip() and not ln.lstrip().startswith("#")]:
                    continue  # rien d'écrit
        except OSError:
            continue
        shared = os.path.join(coord, "project", "tache-%s.md" % re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-"))
        try:
            if os.path.getmtime(shared) >= st.st_mtime:
                continue  # reprise depuis dans la mémoire commune
        except OSError:
            pass
        title = name
        try:
            with open(os.path.join(base, name, "TASK.md"), encoding="utf-8", errors="replace") as f:
                first = f.readline().strip()
            m = re.match(r"^#\s*(?:(?:Tâche|Task)\s*:)?\s*(.+)$", first)  # i18n-ok : titre français d'une TASK.md, lu
            title = m.group(1)[:120] if m else name
        except OSError:
            pass
        rows.append((st.st_mtime, "- %s — %s (written on %s)" % (path, title, time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime)))))
    return [line for _t, line in sorted(rows, reverse=True)[:limit]]


def on_prompt(coord, kb, prompt):
    text = " ".join(str(prompt or "").split())
    task = re.search(r"(\S*/children/[A-Za-z0-9._-]+/TASK\.md)", text)
    if task and os.path.realpath(task.group(1)).startswith(os.path.realpath(coord) + os.sep):
        try:  # un enfant qui démarre : sa tâche dit mieux que son prompt de quoi il va s'agir
            with open(task.group(1), encoding="utf-8", errors="replace") as f:
                text = " ".join(f.read(2500).split())
        except OSError:
            pass
    if len(text) < 15 or not kb or not os.path.isfile(kb):
        return ""
    try:
        r = subprocess.run([sys.executable, kb, "--dir", coord, "recall", text[:1500], "-k", "3"],
                           capture_output=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return r.stdout.decode("utf-8", "replace").strip() if r.returncode == 0 else ""


PLAN_TOOL = "mcp__helie__plan"
PLAN_TOOLS = (PLAN_TOOL, "mcp__orbite__plan")  # « orbite » : l'ancien nom d'Helie, celui des sessions lancées avant


def plan_file(coord, session_id):
    sid = re.sub(r"[^A-Za-z0-9-]", "", str(session_id or ""))
    return os.path.join(coord, "plans", sid + ".json") if sid else ""


def plan_save(coord, kb, event):
    """La session vient de donner son plan : il est gardé dans <COORD_DIR>/plans/, où le front le lit et d'où il
    lui est rappelé. La vérification est celle de l'outil lui-même (planmcp.py)."""
    path = plan_file(coord, event.get("session_id"))
    if not path:
        return
    sys.path.insert(0, os.path.dirname(kb or ""))
    try:
        import planmcp
        steps = planmcp.clean(event.get("tool_input"))
    except (ImportError, ValueError):
        return  # liste refusée par l'outil : l'ancien plan reste
    folder = os.path.dirname(path)
    try:
        os.makedirs(folder, exist_ok=True)
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump({"session": event.get("session_id"), "at": time.time(), "steps": steps, "tool": event.get("tool_name")}, f,
                      ensure_ascii=False)
        os.replace(path + ".tmp", path)
        for name in os.listdir(folder):  # les plans de sessions disparues depuis un mois
            old = os.path.join(folder, name)
            if name.endswith((".json", ".lang")) and time.time() - os.stat(old).st_mtime > 30 * 86400:
                os.remove(old)
    except OSError:
        pass


def plan_reminder(coord, session_id):
    """Tant que le plan de la session n'est pas fini, une ligne le lui remet sous les yeux : au début de chaque
    tour, et après une reprise ou un résumé de conversation."""
    try:
        with open(plan_file(coord, session_id), encoding="utf-8") as f:
            saved = json.load(f)
        steps = saved.get("steps") or []
    except (OSError, ValueError, AttributeError):
        return ""
    # Le nom de l'outil qu'a cette session : un plan gardé sans lui l'a été avant qu'Orbite devienne Helie.
    tool = saved.get("tool") if saved.get("tool") in PLAN_TOOLS else PLAN_TOOL if "tool" in saved else "mcp__orbite__plan"
    done = [s["texte"] for s in steps if s.get("etat") == "fait"]
    if not steps or len(done) == len(steps):
        return ""
    said = lambda s: s["texte"] + (" (%s)" % s["note"] if s.get("note") else "")
    doing = [said(s) for s in steps if s.get("etat") == "en-cours"]
    todo = [s["texte"] for s in steps if s.get("etat") == "a-faire"]
    out = "Your current plan (“plan” tool, %s): %d of %d." % (tool, len(done), len(steps))
    if doing:
        out += " In progress: %s." % "; ".join(doing)
    if todo:
        out += " Coming up: %s." % "; ".join(todo)
    return out + " Send back the whole list with updated states as soon as a step starts or finishes."


def after_write(coord, kb, event):
    """Une session vient d'écrire un fichier. S'il est dans la mémoire du projet : (texte à lui dire, forme à corriger)."""
    path = str((event.get("tool_input") or {}).get("file_path") or "")
    memory = os.path.realpath(os.path.join(coord, "project"))
    tool = os.path.join(os.path.dirname(kb or ""), "memfile.py")
    if not os.path.isfile(tool):
        return "", False
    if event.get("tool_name") == "Bash":
        # Une commande a pu écrire dans la mémoire sans passer par les outils d'écriture : on ne regarde de près
        # que si un de ses fichiers vient de changer.
        try:
            recent = any(time.time() - os.stat(os.path.join(memory, n)).st_mtime < 45
                         for n in os.listdir(memory) if n.endswith(".md"))
        except OSError:
            recent = False
        if not recent:
            return "", False
        args = ["sweep"]
    elif path and os.path.dirname(os.path.realpath(path)) == memory:
        args = ["touched", path]
    else:
        return "", False
    try:
        r = subprocess.run([sys.executable, tool, "--dir", coord] + args, capture_output=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return "", False
    return r.stdout.decode("utf-8", "replace").strip(), r.returncode == 3


def main():
    try:
        event = json.load(sys.stdin)
    except ValueError:
        event = {}
    cfg = config(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    use_i18n(cfg)
    coord = cfg.get("COORD_DIR") or ""
    if not os.path.isdir(coord):
        return 0
    name = event.get("hook_event_name") or "SessionStart"
    if name == "PreToolUse":
        # agent_id : l'appel vient d'un agent lancé par la session (workflow, sous-agent), pas de la session elle-même.
        # Claude Code relaie à chaque agent le message qui a lancé la session (« rends compte au coordinateur ») :
        # sans ce refus, chaque agent écrit au coordinateur et remplace le plan de la session par le sien.
        if event.get("agent_id"):
            what = ("The plan is that of the session that launched you: do not touch it." if event.get("tool_name") in PLAN_TOOLS
                    else "You are an agent launched by a session: you write neither to the coordinator nor to another session.")
            print(json.dumps({"hookSpecificOutput": {
                "hookEventName": "PreToolUse", "permissionDecision": "deny",
                "permissionDecisionReason": what + " Give your result in your final reply: the session that launched you will read it."}},
                ensure_ascii=False))
        return 0
    if name == "PostToolUse" and event.get("tool_name") in PLAN_TOOLS:
        if not event.get("agent_id"):
            plan_save(coord, cfg.get("KB_BIN"), event)
        return 0
    if name == "PostToolUse":
        said, wrong = after_write(coord, cfg.get("KB_BIN"), event)
        if said and wrong:  # la forme n'est pas respectée : la session doit corriger avant de continuer
            print(json.dumps({"decision": "block", "reason": said}, ensure_ascii=False))
        elif said:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": name, "additionalContext": said}}, ensure_ascii=False))
        return 0
    context = on_prompt(coord, cfg.get("KB_BIN"), event.get("prompt")) if name == "UserPromptSubmit" else at_start(coord)
    context = "\n\n".join(x for x in (lang_note(coord, cfg, event, name), context,
                                       plan_reminder(coord, event.get("session_id"))) if x)
    if context:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": name, "additionalContext": context}}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
