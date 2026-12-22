"""Le nom d'un projet et son dossier de coordination : un par projet, jamais deux projets dans le même.

Le nom vient du dossier du projet. Deux dossiers du même nom (~/work/app et ~/clients/app) partageaient donc plan,
mémoire et superviseur, et le premier disparaissait du front. L'installeur demande ici le nom et le dossier à prendre ;
le front, un nom libre à proposer et à qui appartient celui qu'on lui donne.

À qui est un dossier de coordination : la liste du front (projects.tsv) le dit, et le fichier PROJECT_ROOT qu'il
contient aussi, qui reste quand le projet est retiré de cette liste. Rien n'est écrit ni déplacé ici.
"""
import argparse
import json
import os
import re
import sys

OWNER = "PROJECT_ROOT"  # dans le dossier de coordination : le dossier du projet à qui il appartient
RESERVED = ("_bin", "_front", "_corbeille")  # i18n-ok : dossiers d'Helie dans ~/.claude-coord


def key(name):
    """Deux noms de même clé se confondraient : le disque du Mac ignore la casse, et le nom des sessions, l'étiquette du
    superviseur et l'adresse dans le front remplacent les autres caractères par un tiret."""
    return re.sub(r"[^a-z0-9._-]+", "-", str(name).casefold()).strip("-")


def same(a, b):
    """Le même dossier, liens et casse du disque compris. Disparus : comparés sans la casse, par prudence."""
    if not a or not b:
        return False
    try:
        return os.path.samefile(a, b)
    except OSError:
        return os.path.realpath(a).casefold() == os.path.realpath(b).casefold()


def config(root):
    """Les réglages d'un projet installé ({} sinon) : coord/config.env, la première ligne de chaque clé, lue comme bash la
    lirait (elle a pu être écrite à la main). Une valeur que l'on ne sait pas lire est laissée de côté."""
    out = {}
    try:
        with open(os.path.join(root, "coord", "config.env"), encoding="utf-8", errors="replace") as f:
            for line in f:
                m = re.match(r"""^([A-Z_]+)=(?:'([^']*)'|"([^"]*)"|([^\s'"]*))\s*(?:\s#.*)?$""", line)
                if not m:
                    continue
                name, value = m.group(1), next((v for v in m.groups()[1:] if v is not None), "")
                if m.group(2) is None:
                    value = re.sub(r"\$(?:HOME\b|\{HOME\})", lambda _m: os.path.expanduser("~"), value)
                    if m.group(4) is not None:
                        value = os.path.expanduser(value)
                if name == "COORD_DIR" and (not os.path.isabs(value) or "$" in value):
                    continue
                out.setdefault(name, value)
    except (OSError, ValueError):
        pass
    return out


def known(front, base):
    """Les projets connus : [(nom, dossier de coordination, dossier du projet)], ceux du front d'abord."""
    out = []
    try:
        with open(os.path.join(front, "projects.tsv"), encoding="utf-8", errors="replace") as f:
            for line in f.read().splitlines():
                p = line.split("\t")
                if len(p) >= 3 and p[0] and p[1] and p[2] and (os.path.isdir(p[1]) or os.path.isdir(p[2])):
                    out.append((p[0], p[1], p[2]))  # projet et coordination supprimés : le nom est libre
    except OSError:
        pass
    try:
        folders = sorted(os.listdir(base))
    except OSError:
        folders = []
    for name in folders:
        try:
            with open(os.path.join(base, name, OWNER), encoding="utf-8", errors="replace") as f:
                root = f.readline().rstrip("\n")
        except OSError:
            continue
        if root:
            out.append((name, os.path.join(base, name), root))
    return out


def uses(root, coord):
    """Vrai si le projet installé dans ce dossier se sert bien de ce dossier de coordination."""
    return same(config(root).get("COORD_DIR"), coord)


def sharing(root, coord, projects):
    """Un autre projet, toujours là, qui se sert du même dossier de coordination ; None sinon."""
    return next((p for p in projects if same(p[1], coord) and not same(p[2], root) and uses(p[2], coord)), None)


def guests(root, coord, projects):
    """Les dossiers, inconnus du front, qui se servent de la coordination de ce projet : une version précédente laissait
    deux projets du même nom la partager et n'inscrivait que le dernier. Cherchés parmi ceux où Claude Code a été ouvert."""
    folder = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~")
    try:
        with open(os.path.join(folder, ".claude.json"), encoding="utf-8") as f:
            opened = list((json.load(f).get("projects") or {}))
    except (OSError, ValueError, AttributeError, TypeError):
        return []
    out = []
    for path in opened:
        if (not os.path.isabs(path) or same(path, root) or any(same(p[2], path) for p in projects)
                or os.path.isfile(os.path.join(path, ".git"))):  # copie de travail git d'un projet : la même coordination
            continue
        if uses(path, coord):
            out.append(path)
    return out


def abroad(coord, base):
    """Vrai si ce dossier est celui, disparu, d'un autre dossier personnel : le tien a changé de nom, ou le projet vient
    d'un autre ordinateur. Un dossier choisi ailleurs, sur un disque débranché par exemple, n'en est pas un."""
    there = os.path.dirname(coord)
    home = os.path.dirname(there)
    return (os.path.basename(there) == os.path.basename(base) and not same(there, base) and not os.path.isdir(there)
            and (home == "/root" or os.path.dirname(home) in ("/Users", "/home", os.path.dirname(os.path.dirname(base)))))


def holder(name, root, base, projects):
    """Le projet d'un autre dossier à qui ce nom appartient déjà, son dossier disparu compris ; None s'il est libre."""
    for p in projects:
        if same(p[2], root):
            continue
        names = [p[0], os.path.basename(p[1]), config(p[2]).get("PROJECT_NAME") or p[0]]
        if key(name) in [key(n) for n in names] or same(p[1], os.path.join(base, name)):
            return p
    return None


def foreign(folder):
    """Vrai si ce dossier est occupé par autre chose qu'une coordination."""
    try:
        return bool(os.listdir(folder)) and not os.path.isdir(os.path.join(folder, "project"))
    except NotADirectoryError:
        return True
    except OSError:
        return False


def free_name(name, root, base, projects, fresh=False):
    """name, sinon name-2, name-3… : le premier que personne n'a. Le nom tel quel reprend un dossier de coordination sans
    propriétaire connu (un projet retiré, puis remis), sauf si fresh ; un nom numéroté en veut toujours un neuf."""
    n, tried = 1, name
    while True:
        folder = os.path.join(base, tried)
        if any(same(p[1], folder) and same(p[2], root) for p in projects) and not sharing(root, folder, projects):
            return tried  # déjà le sien, et à personne d'autre
        if (tried.casefold() not in RESERVED and not holder(tried, root, base, projects) and not foreign(folder)
                and not ((fresh or n > 1) and os.path.isdir(folder) and os.listdir(folder))):
            return tried
        n += 1
        tried = "%s-%d" % (name, n)


def resolve(root, base, front, name="", coord=""):
    """(ce qui se passe, nom, dossier de coordination, l'autre projet en cause ou None). name, coord : ceux qu'on impose.

    keep     déjà installé, ou dossier imposé que personne d'autre n'a : rien ne change
    new      premier projet de ce nom
    renamed  son nom était pris : il en reçoit un autre
    home     sa coordination était dans un dossier personnel qui n'existe plus : elle est reprise dans celui-ci
    gone     son nom est celui d'un projet dont le dossier a disparu : le même, déplacé, ou un autre ? À toi de le dire
    split    il se servait du dossier d'un autre projet : il reçoit le sien
    shared   comme split, mais pour helie refresh, qui ne sépare rien tout seul : à signaler
    taken    le nom imposé est pris
    held     le dossier imposé est celui d'un autre projet
    et, dit par main, guest : comme keep, mais d'autres dossiers, inconnus du front, se servent de sa coordination"""
    projects, saved = known(front, base), config(root)
    natural, before = os.path.basename(root), saved.get("COORD_DIR", "")
    mine = [p for p in projects if same(p[2], root)]
    said = name or saved.get("PROJECT_NAME") or ""
    rival = sharing(root, before, projects)
    if coord:
        registered = any(same(p[1], coord) for p in mine)  # c'est helie refresh qui l'impose, d'après la liste du front
        other = sharing(root, coord, projects) or (rival if registered else None)
        if other:
            return "shared" if registered else "held", said or natural, coord, other
        if rival:
            return "split", name or free_name(natural, root, base, projects, fresh=True), coord, rival
        owner = next((p for p in projects if same(p[1], coord)), None)  # le même projet, déplacé
        return "home" if before and abroad(before, base) else "keep", said or (owner[0] if owner else free_name(natural, root, base, projects)), coord, None
    if before and abroad(before, base) and name in ("", saved.get("PROJECT_NAME")):
        folder = os.path.join(base, os.path.basename(before))
        if not any(same(p[1], folder) and not same(p[2], root) and os.path.isdir(p[2]) for p in projects):
            return "home", said or os.path.basename(before), folder, None
        chosen = free_name(natural, root, base, projects, fresh=True)
        return "home", chosen, os.path.join(base, chosen), None
    if before and not rival and not abroad(before, base):
        return "keep", said or natural, before, None
    if name:
        other, folder = holder(name, root, base, projects), os.path.join(base, name)
        if other or name.casefold() in RESERVED or foreign(folder):
            return "taken", name, folder, other
        return "split" if rival else "home" if before else "new", name, folder, rival
    if not rival:
        again = next((p for p in mine if os.path.isdir(p[1])), None)
        if again:  # son dossier coord/ a été effacé : il retrouve sa coordination
            return "keep", again[0], again[1], None
    chosen = free_name(natural, root, base, projects, fresh=bool(rival))
    folder = os.path.join(base, chosen)
    if rival:
        return "split", chosen, folder, rival
    other = holder(natural, root, base, projects)
    if other and not os.path.isdir(other[2]):
        return "gone", chosen, folder, other
    return "new" if chosen == natural else "renamed", chosen, folder, other


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--front", required=True)
    p.add_argument("--base", required=True)
    p.add_argument("--name", default="")
    p.add_argument("--coord", default="")
    p.add_argument("root")
    a = p.parse_args()
    what, name, coord, other = resolve(a.root, a.base, a.front, a.name, a.coord)
    others = guests(a.root, coord, known(a.front, a.base)) if what == "keep" else []
    if others:
        what, other = "guest", ("", coord, ", ".join(others))
    # Une valeur par ligne, pour « read » de l'installeur ; la dernière, sans elle, « $( ) » ôterait les lignes vides.
    for line in (what, name, coord) + (other or ("", "", "")) + (config(a.root).get("COORD_DIR", ""), "end"):
        sys.stdout.buffer.write(os.fsencode(line) + b"\n")


if __name__ == "__main__":
    main()
