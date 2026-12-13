#!/usr/bin/env python3
"""Outil de plan des sessions d'un projet : un petit serveur MCP, sans rien installer d'autre que Python.

Claude Code le lance pour chaque session du projet (coordinateur et enfants) et lui parle sur son entrée et sa
sortie standard. Il offre un seul outil, « plan » : la session y donne la liste entière de ses étapes, avec leur
état, à chaque changement. Ce programme vérifie la liste et répond où en est le plan. Il ne garde rien : c'est
le hook des sessions (coord/session-context.py) qui enregistre le plan dans <COORD_DIR>/plans/, où le front le
lit pour l'afficher en bas du fil, et d'où il est rappelé à la session à chaque tour.

Protocole : MCP sur stdio, un message JSON-RPC par ligne (initialize, tools/list, tools/call, ping).
"""
import json
import sys

import i18n  # noqa: E402,F401
from i18n import _, N_  # noqa: E402,F401  (le code s'écrit en anglais : voir docs/i18n.md)

STATES = ("a-faire", "en-cours", "fait")  # i18n-ok : les états du plan, rangés par le hook et lus par le front
MAX_STEPS = 12
TEXT_MAX = 160

DESCRIPTION = N_(('Keep your work plan. The person sees it live in their tracking front, pinned at the bottom of your thread until it is finished: that is where they read where you are, without asking you.\n'
         'When to use it: as soon as a job takes more than one step. Not for a question or a one-step action. Reserved for the session itself: an agent it launched (workflow, sub-agent) does not call it, it hands its result back to the session.\n'
         'How: send the WHOLE list of steps, in order, at every change. Each step is short, in the imperative (7 words at most), with its state: “a-faire”, “en-cours” or “fait”. Only one step “en-cours” at a time. Set a step to “fait” as soon as it is finished, and the next one to “en-cours” in the same call.\n'
         'A step that is waiting for someone (a child, a PR merge, an answer) stays “en-cours”: say what it is waiting for in “note”.\n'
         'To save time, call this tool in the same message as another tool call (the one that starts the step), never alone when you can avoid it. If the plan changes, send the new list again.'))  # i18n-ok : les états a-faire, en-cours, fait et le champ note sont des identifiants
STEPS_TEXT = N_('All the steps of the plan, in order. Replaces the previous list.')
STEP_TEXT = N_('The step, short, in the imperative.')
NOTE_TEXT = N_('Optional: what the step is waiting for, in a few words.')


def tool():
    """La description de l'outil, lue par Claude : dans la langue d'Helie. Les noms des champs et les états
    (etapes, texte, etat, note ; a-faire, en-cours, fait) sont des identifiants, ils ne changent pas."""
    return {
        "name": "plan",
        "_meta": {"anthropic/alwaysLoad": True},  # chargé d'emblée par Claude Code, sans recherche d'outil préalable
        "description": _(DESCRIPTION),  # i18n-ok : marqué par N_
        "inputSchema": {
            "type": "object",
            "properties": {
                "etapes": {
                    "type": "array", "minItems": 1, "maxItems": MAX_STEPS,
                    "description": _(STEPS_TEXT),  # i18n-ok : marqué par N_
                    "items": {
                        "type": "object",
                        "properties": {
                            "texte": {"type": "string", "description": _(STEP_TEXT)},  # i18n-ok : marqué par N_
                            "etat": {"type": "string", "enum": list(STATES)},
                            "note": {"type": "string", "description": _(NOTE_TEXT)},  # i18n-ok : marqué par N_
                        },
                        "required": ["texte", "etat"],
                    },
                },
            },
            "required": ["etapes"],
        },
    }


def clean(args):
    """Les étapes telles qu'elles seront gardées : [{texte, etat, note}]. Lève ValueError avec une phrase à dire."""
    steps = (args or {}).get("etapes")
    if not isinstance(steps, list) or not steps:
        raise ValueError(_("Give the list of steps in “etapes”: at least one."))
    if len(steps) > MAX_STEPS:
        raise ValueError(_("A plan holds %d steps at most: group them.") % MAX_STEPS)
    out = []
    for n, step in enumerate(steps, 1):
        if not isinstance(step, dict):
            raise ValueError(_("Step %d: expected an object with “texte” and “etat”.") % n)
        text = " ".join(str(step.get("texte") or "").split())
        state = str(step.get("etat") or "").strip().lower().replace("_", "-").replace(" ", "-")
        state = {"à-faire": "a-faire", "pending": "a-faire", "in-progress": "en-cours", "completed": "fait", "faite": "fait",  # i18n-ok : états acceptés aussi en anglais
                 "todo": "a-faire", "to-do": "a-faire", "doing": "en-cours", "done": "fait"}.get(state, state)
        if not text:
            raise ValueError(_("Step %d: the text is missing.") % n)
        if state not in STATES:
            raise ValueError(_("Step %d: the state must be a-faire, en-cours or fait.") % n)
        out.append({"texte": text[:TEXT_MAX], "etat": state, "note": " ".join(str(step.get("note") or "").split())[:TEXT_MAX]})
    return out


def summary(steps):
    """Ce que l'outil répond à la session : où en est son plan, et ce qui cloche s'il y a lieu."""
    done = [s for s in steps if s["etat"] == "fait"]
    doing = [s for s in steps if s["etat"] == "en-cours"]
    todo = [s for s in steps if s["etat"] == "a-faire"]
    if len(done) == len(steps):
        return _("Plan finished: %d of %d. It disappears from the front.") % (len(done), len(steps))
    text = _("Plan saved: %d of %d.") % (len(done), len(steps))
    if doing:
        text += _(" In progress: %s.") % doing[0]["texte"]
    if len(doing) > 1:
        text += _(" Warning: %d steps are “en-cours”, only one at a time.") % len(doing)
    if not doing and todo:
        text += _(" No step is “en-cours”: set to “en-cours” the one you are starting (%s).") % todo[0]["texte"]
    return text


def answer(req):
    """La réponse à une requête, ou None pour une notification."""
    method, rid = req.get("method"), req.get("id")
    if rid is None:
        return None
    if method == "initialize":
        version = (req.get("params") or {}).get("protocolVersion") or "2025-06-18"
        return {"jsonrpc": "2.0", "id": rid, "result": {
            "protocolVersion": version, "capabilities": {"tools": {}},
            "serverInfo": {"name": "helie", "version": "1"},
            "instructions": _("“plan” tool: the work plan of this session, shown in the project's tracking front.")}}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": rid, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": rid, "result": {"tools": [tool()]}}
    if method == "tools/call":
        params = req.get("params") or {}
        if params.get("name") != "plan":
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": _("Unknown tool.")}}
        try:
            text, bad = summary(clean(params.get("arguments"))), False
        except ValueError as exc:
            text, bad = str(exc), True
        return {"jsonrpc": "2.0", "id": rid, "result": {"content": [{"type": "text", "text": text}], "isError": bad}}
    if method in ("resources/list", "prompts/list"):
        return {"jsonrpc": "2.0", "id": rid, "result": {method.split("/")[0]: []}}
    return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": _("Unknown method: %s") % method}}


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except ValueError:
            continue
        for one in (req if isinstance(req, list) else [req]):
            if not isinstance(one, dict):
                continue
            out = answer(one)
            if out is not None:
                sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
                sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
