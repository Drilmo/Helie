"""Les réglages des sessions d'un projet (coord/child-settings.json, coord/coordinator-settings.json), à la réinstallation.

Ces fichiers sont à toi : l'installeur les complète, sans jamais retirer ni changer ce que tu y as mis. La nouvelle
version n'est posée à côté (.new) que si elle apporte quelque chose qui manque encore à la tienne ; tes propres ajouts
(commandes de test, connecteurs, règles) ne suffisent pas.

  session_settings.py nothing-new <nouvelle version> <en place>   0 si elle n'apporte rien
  session_settings.py merge <en place> <nouvelle version>         complète, retire la nouvelle version si elle n'apporte plus rien
  session_settings.py move <en place> <projet> [<ancien dossier> <nouveau>]...        remet les chemins à jour
  session_settings.py own-commands <en place> <nouvelle version>  0 si le projet autorise déjà des commandes à lui

merge lit deux listes de règles, une par ligne, dans l'environnement : FRONT_DENY_LIST (interdites) et TOOL_ALLOW_LIST
(autorisées : les commandes d'Helie, et celles d'ALLOW_CMDS). merge et move sortent avec 0 s'ils ont changé le fichier, 3 sinon.
"""
import json
import os
import re
import sys

# Posés une fois ; ton choix reste ensuite (page Connecteurs du front).
CHOICES = ("disableClaudeAiConnectors", "allowedMcpServers", "autoMemoryEnabled")


def read(path):
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    if not isinstance(doc, dict):
        raise ValueError(path)
    return doc


def write(path, doc):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
        f.write("\n")


def ours(entry):
    """Ce hook est-il celui de l'outil ?"""
    return isinstance(entry, dict) and any("coord/session-context.py" in str(h.get("command"))
                                           for h in (entry.get("hooks") or []) if isinstance(h, dict))


def nothing_new(new, cur):
    """Vrai si cur a déjà tout ce que new apporte. Ce que cur a en plus est à toi, ou reste d'une version précédente
    (l'ancien nom d'Helie, un ancien port du front) : une règle qu'une version d'Helie n'autoriserait plus est donc à
    retirer ici, explicitement."""
    def has(mine, theirs):
        return isinstance(mine, list) and all(x in mine for x in theirs)

    for name, value in new.items():
        have = cur.get(name)
        if name in ("permissions", "hooks") and isinstance(value, dict):
            have = have if isinstance(have, dict) else {}
            for sub, wanted in value.items():
                if not (has(have.get(sub) or [], wanted) if isinstance(wanted, list) else have.get(sub) == wanted):
                    return False
        elif name == "allowedMcpServers" and isinstance(value, list):
            if not has(have, value):
                return False
        elif name not in cur or (name not in CHOICES and have != value):
            return False
    return True


def merge(cur, new, deny_rules, allow_rules):
    """Complète cur avec ce que l'outil y tient : ses hooks, les interdits autour du front, ses commandes. Vrai si cur a
    changé."""
    changed = False
    # les hooks de l'outil : contexte du projet, agents tenus à leur place, forme de la mémoire, demandes d'autorisation
    for event in ("SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "PermissionRequest"):
        if event in (new.get("hooks") or {}) and event not in (cur.get("hooks") or {}):
            cur.setdefault("hooks", {})[event] = new["hooks"][event]
            changed = True
    for name in CHOICES:  # contexte allégé
        if name in new and name not in cur:
            cur[name] = new[name]
            changed = True
    # L'outil de plan s'appelait « orbite » (l'ancien nom d'Helie) ; coord/mcp.json le nomme désormais « helie ». Le
    # nouveau nom s'ajoute à la liste d'autorisés ; l'ancien y reste pour les sessions lancées avant la réinstallation.
    servers = cur.get("allowedMcpServers")
    names = [e.get("serverName") for e in servers if isinstance(e, dict)] if isinstance(servers, list) else []
    if "orbite" in names and "helie" not in names:
        servers.insert(0, {"serverName": "helie"})
        changed = True
    for event in ("PreToolUse", "PostToolUse"):  # ces hooks suivent la version de l'outil ; tes propres hooks restent
        mine = [x for x in ((new.get("hooks") or {}).get(event) or []) if ours(x)]
        have = (cur.get("hooks") or {}).get(event)
        if mine and isinstance(have, list) and [x for x in have if ours(x)] != mine:
            cur["hooks"][event] = [x for x in have if not ours(x)] + mine
            changed = True
    permissions = cur.setdefault("permissions", {})
    for name, rules in (("deny", deny_rules), ("allow", allow_rules)):
        have = permissions.setdefault(name, [])
        for rule in rules:
            if rule.strip() and rule not in have:
                have.append(rule)
                changed = True
    return changed


def moved(text, old, new):
    """text, où le dossier old devient new ; un autre dossier dont le nom commence pareil n'est pas touché. Une espace ne
    finit un chemin que dans une commande : « Read(//projets/app 2/**) » est un voisin, pas « app »."""
    end = r"(?=[/'\")]|$)" if re.match(r"/|(?!Bash\()\w+\(", text) else r"(?=[/'\"\s)]|$)"
    return re.sub(r"(?<![^\s'\"(/=:*])" + re.escape(old) + end, lambda _m: new, text)


def move(doc, pairs):
    if isinstance(doc, dict):
        return {k: move(v, pairs) for k, v in doc.items()}
    if isinstance(doc, list):
        return [move(v, pairs) for v in doc]
    if isinstance(doc, str):
        for old, new in pairs:
            doc = moved(doc, old, new)
    return doc


def former_root(doc):
    """Le dossier du projet pour lequel ces réglages ont été écrits, lu dans les hooks de l'outil ; "" si inconnu."""
    for entries in (doc.get("hooks") or {}).values():
        for entry in entries if isinstance(entries, list) else ():
            for h in (entry.get("hooks") or []) if isinstance(entry, dict) else ():
                m = re.search(r"'(/.*)/coord/session-context\.py'", str(h.get("command")) if isinstance(h, dict) else "")
                if m:
                    return m.group(1)
    return ""


def main(argv):
    rules = [os.environ.get(name, "").splitlines() for name in ("FRONT_DENY_LIST", "TOOL_ALLOW_LIST")]
    try:
        what, first = argv[0], read(argv[1])
        if what == "nothing-new":
            return 0 if nothing_new(first, read(argv[2])) else 1
        if what == "own-commands":
            known = (read(argv[2]).get("permissions") or {}).get("allow") or []
            return 0 if any(r not in known for r in (first.get("permissions") or {}).get("allow") or []
                            if str(r).startswith("Bash(")) else 1
        if what == "merge":
            new = read(argv[2])
            changed = merge(first, new, *rules)
            if changed:
                write(argv[1], first)
            if nothing_new(new, first):
                os.remove(argv[2])
            return 0 if changed else 3
        if what == "move":
            root, pairs = argv[2], list(zip(argv[3::2], argv[4::2]))
            old = former_root(first)
            if old and old != root:
                pairs.append((old, root))
            after = move(first, pairs)
            if after == first:
                return 3
            write(argv[1], after)
            return 0
    except (OSError, ValueError, AttributeError, TypeError, IndexError):
        pass  # réglages illisibles : on n'y touche pas, la nouvelle version reste à côté
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
