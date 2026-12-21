#!/usr/bin/env python3
"""Mémoire d'un projet : un fichier par sujet dans <COORD_DIR>/project/, à la forme des projets de Claude.

Tout le monde écrit au même endroit : le coordinateur, chaque enfant (la mémoire de sa tâche, les leçons
qu'il en tire) et toi depuis le front. Ce programme crée les fichiers à la bonne forme, vérifie qu'ils la
gardent, tient leur date et leur ligne dans l'index MEMORY.md. Il ne consomme aucun token.

  memfile.py --dir <COORD_DIR> new <nom> --type project|feedback|reference|user --description "…" [--titre "…"] [--section "…"]
  memfile.py --dir <COORD_DIR> task <enfant> [--titre "…"]      la mémoire de la tâche d'un enfant
  memfile.py --dir <COORD_DIR> close <enfant> "ce qui s'est passé"  note la fin d'une tâche dans sa mémoire (superviseur)
  memfile.py --dir <COORD_DIR> check [<nom> …]                   ce qui s'écarte de la forme
  memfile.py --dir <COORD_DIR> list                              les fichiers, leur type, leur sujet
  memfile.py --dir <COORD_DIR> dates                             pose la date des fichiers qui n'en ont pas encore
  memfile.py --dir <COORD_DIR> archive <nom> [<nom> …]           range des fichiers à la corbeille du projet, hors de l'index
  memfile.py --dir <COORD_DIR> format                            rappel de la forme

La forme d'un fichier :
  ---
  name: <le nom du fichier, sans .md>
  description: <une ligne : ce qu'on y trouve, pour décider de l'ouvrir>
  metadata:
    type: project | feedback | reference | user
    modified: <date de la dernière écriture, tenue automatiquement>
  ---
  <le fait>
Pour un retour (type feedback), le fait se dit ainsi : la règle en une phrase ; les mots exacts de la
personne, entre guillemets, avec leur date ; une ligne « Lecture : » (ce que le coordinateur en déduit) ;
une ligne « Why: » ; une ligne « How to apply: ». Les fichiers se renvoient les uns aux autres par [[nom]].
"""
import fcntl
import json
import os
import re
import sys
import time
import unicodedata

import i18n  # noqa: E402,F401
from i18n import _, N_  # noqa: E402,F401  (le code s'écrit en anglais : voir docs/i18n.md)

TYPES = ("project", "feedback", "reference", "user")
INDEX = "MEMORY.md"
NOT_MEMORY = ("INSTRUCTIONS.md", "WORKFLOW_PROMPT.md")  # rangés dans le même dossier, mais ce n'est pas de la mémoire
INDEX_LIMIT = 16000   # l'index est fourni à chaque session : au-delà, sa fin n'est plus lue
LONG = 8000           # un sujet par fichier : au-delà, il gagne à être découpé
# Les rubriques de l'index : N_() ici, _() à l'usage (section_name). Une ligne déjà écrite dans l'index se retrouve
# sous le titre d'une langue comme de l'autre (same_section).
SECTIONS = {"project": N_("Where things stand"), "feedback": N_("My rules"), "reference": N_("Reference"),
            "user": N_("Reference")}
TODOS = ("[à compléter", "[to complete")  # i18n-ok : ce que les modèles laissent à remplir, écrit dans les fichiers : lu dans les deux langues

USAGE = N_('Project memory: one file per subject in <COORD_DIR>/project/, in the shape of Claude\'s projects.\n\nEveryone writes to the same place: the coordinator, each child (the memory of its task, the lessons it draws\nfrom it) and you from the front. This program creates the files in the right shape, checks that they keep it,\nand maintains their date and their line in the MEMORY.md index. It uses no tokens.\n\n  memfile.py --dir <COORD_DIR> new <name> --type project|feedback|reference|user --description "…" [--titre "…"] [--section "…"]\n  memfile.py --dir <COORD_DIR> task <child> [--titre "…"]      the memory of a child\'s task\n  memfile.py --dir <COORD_DIR> close <child> "what happened"  notes the end of a task in its memory (supervisor)\n  memfile.py --dir <COORD_DIR> check [<name> …]                   what departs from the shape\n  memfile.py --dir <COORD_DIR> list                              the files, their type, their subject\n  memfile.py --dir <COORD_DIR> dates                             sets the date of files that have none yet\n  memfile.py --dir <COORD_DIR> format                            a reminder of the shape\n\nThe shape of a file:\n  ---\n  name: <the file name, without .md>\n  description: <one line: what you find in it, to decide whether to open it>\n  metadata:\n    type: project | feedback | reference | user\n    modified: <date of the last write, maintained automatically>\n  ---\n  <the fact>\nFor a piece of feedback (type feedback), the fact is written like this: the rule in one sentence; the person\'s\nexact words, in quotes, with their date; a "Reading:" line (what the coordinator draws from it); a "Why:" line;\na "How to apply:" line. Files refer to one another with [[name]].')
FORM_TEXT = N_("Shape of a memory file: a header between two “---” lines (name: the file name without .md; description: one line saying what you find in it; metadata, with below it, indented, type: project, feedback, reference or user, and modified: the date, maintained automatically), then the fact. For a piece of feedback (type feedback): the rule in one sentence, the person's exact words in quotes with their date, a “Reading:” line (what you draw from it to act), a “Why:” line, a “How to apply:” line. Refer to linked files with [[name]].")  # memfile.FORM le rend dans la langue d'Helie à chaque lecture (voir __getattr__)

MONTHS = "janvier|février|fevrier|mars|avril|mai|juin|juillet|août|aout|septembre|octobre|novembre|décembre|decembre"  # i18n-ok : dates écrites dans les fichiers
MONTHS_EN = "January|February|March|April|May|June|July|August|September|October|November|December"
RE_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}/\d{1,2}/\d{2,4}\b|\b\d{1,2}(?:er)?\s+(?:%s)\s+\d{4}\b"
                     r"|\b(?:%s)\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4}\b" % (MONTHS, MONTHS_EN), re.I)
RE_QUOTE = re.compile(r"«[^»]{3,}»|“[^”]{3,}”|\"[^\"\n]{3,}\"")
RE_READING = re.compile(r"^\W{0,4}(?:lecture|reading)\b", re.I | re.M)  # i18n-ok : la ligne « Lecture : » d'un retour, dans les deux langues
RE_WHY = re.compile(r"^\W{0,4}why\s*\W{0,2}:", re.I | re.M)
RE_HOW = re.compile(r"^\W{0,4}how to apply\s*\W{0,2}:", re.I | re.M)
RE_LINK = re.compile(r"\[\[([^\[\]|#\n]+)\]\]")
RE_STAMP = re.compile(r"^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?$")


def __getattr__(name):
    """memfile.FORM : le rappel de la forme, dans la langue d'Helie à chaque lecture (le front le lit ainsi)."""
    if name == "FORM":
        return _(FORM_TEXT)  # i18n-ok : marqué par N_ à sa définition
    raise AttributeError("module %r has no attribute %r" % (__name__, name))


def has_todo(text):
    return any(t in text for t in TODOS)


def starts_todo(text):
    return text.startswith(TODOS)


def section_name(kind):
    return _(SECTIONS[kind])  # i18n-ok : marqué par N_ à sa définition


def same_section(section):
    """Les titres sous lesquels une rubrique de l'index peut déjà être écrite : le sien et sa traduction."""
    out = {section.strip().lower()}
    for en, fr in i18n.catalog("fr").items():
        if section in (en, fr):
            out |= {en.strip().lower(), fr.strip().lower()}
    return out


def utf8_name(name):
    """Faux pour un nom de fichier qui n'est pas de l'UTF-8 (possible sous Linux) : il ne peut entrer ni dans une page
    ni dans SQLite, on le laisse de côté."""
    try:
        name.encode("utf-8")
        return True
    except UnicodeEncodeError:
        return False


def base(coord):
    return os.path.join(coord, "project")


def read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def write(path, text):
    tmp = os.path.join(os.path.dirname(path), "." + os.path.basename(path) + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def slug(text):
    """Un nom de fichier sûr : minuscules sans accents, chiffres et tirets."""
    text = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:60].strip("-")


def stamp_now(ts=None):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts or time.time()))


def names(coord):
    """Les fichiers de mémoire du projet, index compris."""
    try:
        found = [n for n in os.listdir(base(coord)) if utf8_name(n)]
    except OSError:
        return []
    return sorted(n for n in found if n.endswith(".md") and not n.startswith(".") and n not in NOT_MEMORY
                  and os.path.isfile(os.path.join(base(coord), n)))


def split(text):
    """(en-tête, corps) : l'en-tête est un dictionnaire (name, description, type, modified), ou None s'il manque."""
    text = text.lstrip("﻿")
    if not text.startswith("---"):
        return None, text
    lines = text.split("\n")
    if lines[0].strip() != "---":
        return None, text
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        return None, text
    head, inside = {}, False
    for line in lines[1:end]:
        m = re.match(r"^(\s*)([A-Za-z_][\w-]*)\s*:\s*(.*)$", line)
        if not m:
            continue
        indent, key, value = m.group(1), m.group(2).lower(), m.group(3).strip().strip("'\"")
        if not indent:
            inside = key == "metadata"
            if key in ("name", "description", "type", "modified") and value:
                head[key] = value
        elif inside and key in ("type", "modified"):
            head[key] = value
    return head, "\n".join(lines[end + 1:])


def header(name, description, kind, modified=None):
    return "---\nname: %s\ndescription: %s\nmetadata:\n  type: %s\n  modified: %s\n---\n" % (
        name, " ".join(str(description).split()), kind, modified or stamp_now())


def with_stamp(text, stamp):
    """Le texte avec sa date mise à jour dans l'en-tête ; inchangé s'il n'a pas d'en-tête."""
    head, _body = split(text)
    if head is None:
        return text
    lines = text.split("\n")
    end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    meta = None
    for i in range(1, end):
        if re.match(r"^\s*modified\s*:", lines[i]):
            lines[i] = re.match(r"^(\s*)", lines[i]).group(1) + "modified: " + stamp
            return "\n".join(lines)
        if re.match(r"^metadata\s*:\s*$", lines[i]):
            meta = i
    if meta is None:
        lines[end:end] = ["metadata:", "  modified: " + stamp]
    else:
        last = meta
        while last + 1 < end and lines[last + 1].startswith((" ", "\t")):
            last += 1
        lines.insert(last + 1, "  modified: " + stamp)
    return "\n".join(lines)


def stamp(path, keep_time=True):
    """Met la date d'un fichier à maintenant. Sa date de fichier est gardée : une session qui vient de
    l'écrire peut ainsi le modifier encore sans avoir à le relire."""
    try:
        st = os.stat(path)
    except OSError:
        return False
    text = read(path)
    new = with_stamp(text, stamp_now(st.st_mtime if keep_time else None))
    if new == text:
        return False
    write(path, new)
    if keep_time:
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
    return True


def fill_dates(coord):
    """Un en-tête sans date reçoit celle de la dernière écriture du fichier : la date se tient toute seule,
    personne n'a à l'écrire. Renvoie les fichiers complétés."""
    done = []
    for name in names(coord):
        path = os.path.join(base(coord), name)
        head, _body = split(read(path))
        if name != INDEX and head is not None and not head.get("modified") and stamp(path):
            done.append(name)
    return done


# ---------------------------------------------------------------------------
# Vérification
# ---------------------------------------------------------------------------
def cited(index_text, name):
    return re.search(r"(?<![\w.-])%s(?![\w-])" % re.escape(name), index_text) is not None or \
        "[[%s]]" % name[:-3] in index_text


def issues(coord, name, text=None, index_text=None, known=None):
    """Ce qui s'écarte de la forme dans un fichier : [(niveau, phrase)]. Niveau « forme » : à corriger ;
    « note » : à savoir. Liste vide : le fichier est en règle."""
    path = os.path.join(base(coord), name)
    text = read(path) if text is None else text
    if name == INDEX:
        return index_issues(coord, text, known)
    out = []  # niveaux « forme » (à corriger) et « note » (à savoir) : des identifiants, lus par le front i18n-ok
    head, body = split(text)
    stem = name[:-3] if name.endswith(".md") else name
    if head is None:
        out.append(("forme", _("no header: the file must start with a “---” line, then name, description "
                               "and metadata (type, modified), then a “---” line")))
        body = text
    else:
        if not head.get("name"):
            out.append(("forme", _("header: the “name:” line is missing")))
        elif head["name"] != stem:
            out.append(("forme", _("header: “name: %s” does not match the file name, expected “name: %s”")
                        % (head["name"], stem)))
        desc = head.get("description", "")
        if not desc or starts_todo(desc):
            out.append(("forme", _("header: the “description:” line is missing or still to write (one line saying what you find in it)")))
        elif len(desc) > 250:
            out.append(("forme", _("header: the description is %d characters long, one short line is enough (250 at most)") % len(desc)))
        if head.get("type") not in TYPES:
            out.append(("forme", _("header: under “metadata:”, “type:” must be project, feedback, reference or user")
                        + (_(" (found: %s)") % head["type"] if head.get("type") else "")))
        if not head.get("modified"):
            out.append(("forme", _("header: under “metadata:”, the “modified:” date is missing")))
        elif not RE_STAMP.match(head["modified"]):
            out.append(("forme", _("header: the date “modified: %s” is not readable (expected: %s)")
                        % (head["modified"], stamp_now())))
    plain = body.strip()
    if not plain:
        out.append(("forme", _("the fact is missing: nothing is written under the header")))
    if has_todo(body):
        out.append(("forme", _("some passages are still marked “to complete”: write them or remove them")))
    if head is not None and head.get("type") == "feedback" and plain:
        if not (RE_QUOTE.search(body) and RE_DATE.search(body)):
            out.append(("forme", _("feedback: the person's exact words are missing, in quotes, with their date")))
        if not RE_READING.search(body):
            out.append(("forme", _("feedback: the “Reading:” line is missing (what you draw from it to act)")))
        if not RE_WHY.search(body):
            out.append(("forme", _("feedback: the “Why:” line is missing (the reason)")))
        if not RE_HOW.search(body):
            out.append(("forme", _("feedback: the “How to apply:” line is missing (when and how to apply it)")))
    heads = [(len(lv), " ".join(h.split()).lower()) for lv, h in re.findall(r"^(#{2,3})\s+(.+?)\s*$", body, flags=re.M)]
    twice = sorted({h for lv, h in heads if heads.count((lv, h)) > 1})  # même titre au même niveau
    if twice:
        out.append(("forme", _("duplicate section: %s. Keep just one, with its content")
                    % ", ".join(_("“%s”") % h.capitalize() for h in twice)))
    known = names(coord) if known is None else known
    dead = sorted({m.strip() for ln in body.split("\n") if not has_todo(ln) for m in RE_LINK.findall(ln)
                   if m.strip() + ".md" not in known and m.strip() != "MEMORY"})
    if dead:
        out.append(("note", _("link to a file that does not exist: %s") % ", ".join("[[%s]]" % d for d in dead)))
    if len(text) > LONG:
        out.append(("note", _("long (%d characters): one subject per file, split it and link the pieces with [[name]]") % len(text)))
    index_text = read(os.path.join(base(coord), INDEX)) if index_text is None else index_text
    if not cited(index_text, name):
        out.append(("note", _("the MEMORY.md index does not cite it")))
    return out


def index_issues(coord, text=None, known=None):
    text = read(os.path.join(base(coord), INDEX)) if text is None else text
    known = names(coord) if known is None else known
    out = []
    if len(text) > INDEX_LIMIT:
        out.append(("forme", _("the index is %d characters long: beyond %d its end is no longer given to sessions. "
                               "Move the detail into a file and keep only the link") % (len(text), INDEX_LIMIT)))
    dead = sorted({m for m in re.findall(r"\]\(([^)\s]+\.md)\)", text) if "/" not in m and m not in known})
    if dead:
        out.append(("forme", _("link to a file that no longer exists: %s") % ", ".join(dead)))
    return out


def check(coord, only=None):
    """{fichier: [(niveau, phrase)]} pour les fichiers qui s'écartent de la forme."""
    known = names(coord)
    index_text = read(os.path.join(base(coord), INDEX))
    wanted = known if not only else [n if n.endswith(".md") else n + ".md" for n in only]
    found = {}
    for name in wanted:
        if name not in known:
            found[name] = [("forme", _("this file does not exist in the project memory"))]
            continue
        got = issues(coord, name, index_text=index_text, known=known)
        if got:
            found[name] = got
    return found


def overview(coord):
    """Pour le front : {fichier: {type, description, forme: [phrases], notes: [phrases]}}."""
    known = names(coord)
    index_text = read(os.path.join(base(coord), INDEX))
    out = {}
    for name in known:
        text = read(os.path.join(base(coord), name))
        head, _body = split(text)
        got = issues(coord, name, text=text, index_text=index_text, known=known)
        out[name] = {"type": (head or {}).get("type", ""), "description": (head or {}).get("description", ""),
                     "forme": [t for lv, t in got if lv == "forme"], "notes": [t for lv, t in got if lv == "note"]}
    return out


# ---------------------------------------------------------------------------
# Index
# ---------------------------------------------------------------------------
class locked:
    """Une seule écriture de l'index à la fois, quelle que soit la session qui la demande."""

    def __init__(self, coord):
        os.makedirs(base(coord), exist_ok=True)
        self.path = os.path.join(base(coord), ".memory.lock")

    def __enter__(self):
        self.f = open(self.path, "w")
        fcntl.flock(self.f, fcntl.LOCK_EX)

    def __exit__(self, *_exc):
        self.f.close()


def index_add(coord, name, title, description, section):
    """Ajoute la ligne d'un fichier à l'index, sous sa rubrique. Renvoie False s'il y était déjà."""
    path = os.path.join(base(coord), INDEX)
    with locked(coord):
        text = read(path) or _("# Project memory (index)\n")
        if cited(text, name):
            return False
        entry = "- [%s](%s) — %s" % (title, name, " ".join(str(description).split()) or _("to describe"))
        lines = text.rstrip("\n").split("\n")
        titles = "|".join(re.escape(t) for t in same_section(section))
        at = next((i for i, ln in enumerate(lines) if re.match(r"^##\s+(?:%s)\s*$" % titles, ln.strip(), re.I)), None)
        if at is None:
            lines += ["", "## " + section, entry]
        else:
            end = next((i for i in range(at + 1, len(lines)) if re.match(r"^#{1,2}\s", lines[i])), len(lines))
            while end - 1 > at and not lines[end - 1].strip():
                end -= 1
            lines[end:end] = [entry, ""] if end < len(lines) and lines[end].strip() else [entry]
        write(path, "\n".join(lines) + "\n")
    return True


def archive(coord, names_):
    """Range des fichiers de mémoire à la corbeille du projet (<COORD_DIR>/corbeille/), datés, et retire leurs lignes
    de l'index. Rien n'est effacé. Renvoie [(nom, chemin dans la corbeille)] ; lève ValueError pour un nom inconnu."""
    known = set(names(coord))
    wanted = []
    for raw in names_:
        name = os.path.basename(raw.strip())
        name = name if name.endswith(".md") else name + ".md"
        if name == INDEX:
            raise ValueError(_("The MEMORY.md index is not archived: rewrite it instead."))
        if name not in known:
            raise ValueError(_("Unknown memory file: %s") % name)
        if name not in wanted:
            wanted.append(name)
    trash = os.path.join(coord, "corbeille")  # i18n-ok : identifiant (nom de dossier rangé sur le disque, comme le front)
    os.makedirs(trash, exist_ok=True)
    day, done = time.strftime("%Y%m%d-%H%M%S-"), []
    path = os.path.join(base(coord), INDEX)
    with locked(coord):
        for name in wanted:
            target = os.path.join(trash, day + name)
            os.replace(os.path.join(base(coord), name), target)
            done.append((name, target))
        text = read(path)
        if text:
            gone = [n for n, __ in done]
            keep = [ln for ln in text.split("\n") if not (ln.lstrip().startswith(("-", "*")) and any(cited(ln, n) for n in gone))]
            if len(keep) != len(text.split("\n")):
                write(path, "\n".join(keep))
    return done


def index_line(coord, name):
    """Ajoute à l'index la ligne d'un fichier dont l'en-tête est en règle. Renvoie sa rubrique, ou '' si rien n'a changé."""
    head, _body = split(read(os.path.join(base(coord), name)))
    if not head or head.get("name") != name[:-3] or head.get("type") not in TYPES or not head.get("description") \
            or starts_todo(head["description"]):
        return ""
    section = section_name(head["type"])
    return section if index_add(coord, name, title_of(name[:-3]), head["description"], section) else ""


def title_of(stem):
    words = re.sub(r"^feedback[-_]", "", stem).replace("-", " ").replace("_", " ").strip()
    return words[:1].upper() + words[1:]


# ---------------------------------------------------------------------------
# Création
# ---------------------------------------------------------------------------
def body_of(kind):
    """Le canevas d'un fichier neuf, dans la langue d'Helie : {todo} ouvre chaque passage à écrire."""
    if kind == "feedback":
        return _("{todo} the rule, in one sentence]\n\n"
                 "On {day}, {who} said: “{todo} their exact words]”\n\n"
                 "Reading: {todo} what you draw from it to act]\n\n"
                 "Why: {todo} the reason]\n"
                 "How to apply: {todo} when and how to apply it]\n\n"
                 "See also: {todo} [[name]] of linked files, or remove this line]\n")
    if kind == "project":
        return _("{todo} the fact: what is decided or under way, why, and since when (date in plain words)]\n\n"
                 "See also: {todo} [[name]] of linked files, or remove this line]\n")
    if kind == "reference":
        return _("{todo} the fact: where it is, how it is used (command, path, address)]\n\n"
                 "See also: {todo} [[name]] of linked files, or remove this line]\n")
    return _("{todo} the fact: who this person is, their role, what they prefer]\n\n"
             "See also: {todo} [[name]] of linked files, or remove this line]\n")


def day_words(ts=None):
    """« 1er décembre 2026 à 9 h 04 » / « December 1, 2026 at 9:04 »."""
    t = time.localtime(ts or time.time())
    return _("%s at %s") % (i18n.date_text(time.mktime(t), year=True), i18n.clock(t.tm_hour, t.tm_min, True))


def new(coord, name, kind, description, title="", section="", who=None):
    """Crée un fichier de mémoire à la bonne forme, avec sa ligne dans l'index. Renvoie son chemin."""
    if kind not in TYPES:
        raise ValueError(_("Unknown type: project, feedback, reference or user."))
    stem = slug(name[:-3] if name.endswith(".md") else name)
    if not stem:
        raise ValueError(_("Give the file a name: a few words, in lowercase, separated by dashes."))
    if kind == "feedback" and not stem.startswith("feedback-"):
        stem = "feedback-" + stem
    description = " ".join(str(description or "").split())
    if not description:
        raise ValueError(_("Give a description: one line saying what you find in it."))
    if len(description) > 250:
        raise ValueError(_("The description is %d characters long: one short line is enough (250 at most).") % len(description))
    os.makedirs(base(coord), exist_ok=True)
    path = os.path.join(base(coord), stem + ".md")
    if stem + ".md" in NOT_MEMORY or stem.upper() == "MEMORY":
        raise ValueError(_("This name is reserved."))
    if os.path.exists(path):
        raise ValueError(_("%s already exists: update it rather than creating another one.") % path)
    body = body_of(kind).format(todo=_("[to complete:"), day=day_words(), who=who or _("the person"))
    write(path, header(stem, description, kind) + "\n" + body)
    index_add(coord, stem + ".md", title or title_of(stem), description, section or section_name(kind))
    return path


def task_title(coord, child, source=""):
    try:
        with open(source or os.path.join(coord, "children", child, "TASK.md"), encoding="utf-8", errors="replace") as f:
            first = f.readline().strip()
    except OSError:
        return ""
    m = re.match(r"^#\s*(?:(?:Tâche|Task)\s*:)?\s*(.+)$", first)  # i18n-ok : le titre d'une TASK.md écrite dans l'une ou l'autre langue
    return m.group(1).strip()[:120] if m and not m.group(1).startswith("<") else ""


def task_path(coord, child):
    return os.path.join(base(coord), "tache-%s.md" % slug(child))  # i18n-ok : nom de fichier, lu par l'installeur et le front


def task(coord, child, title="", source=""):
    """La mémoire de la tâche d'un enfant, dans la mémoire commune. Créée une fois ; renvoie (chemin, créée)."""
    stem = "tache-" + slug(child)  # i18n-ok : nom de fichier, lu par l'installeur et le front
    if stem == "tache-":  # i18n-ok : idem
        raise ValueError(_("Unreadable child name."))
    path = os.path.join(base(coord), stem + ".md")
    if os.path.exists(path):
        return path, False
    os.makedirs(base(coord), exist_ok=True)
    title = " ".join(str(title or task_title(coord, child, source) or child).split())
    stated = source or os.path.join(coord, "children", child, "TASK.md")
    if os.path.realpath(stated).startswith(os.path.realpath(coord) + os.sep):
        stated = os.path.relpath(os.path.realpath(stated), os.path.realpath(coord))
    description = _("Task “%s”, given to child %s: where it stands, its plan, its decisions, its pitfalls.") % (title[:120], child)
    body = (_("Task given to child `%s` on %s: %s. Statement: `%s`.\n\n") % (child, day_words(), title.rstrip("."), stated)
            + _("## State\nNot started yet.\n\n## Plan\n\n## Decisions and why\n\n## Pitfalls met\n\n"
                "## Lessons for the project\n"))
    old = read(os.path.join(coord, "children", child, "MEMORY.md"))
    if [ln for ln in old.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]:
        kept = [re.sub(r"^(#+)\s", lambda m: "#" + m.group(1) + " ", ln) for ln in old.strip().splitlines()
                if not re.match(r"^#\s", ln)]  # son titre tombe, ses rubriques descendent d'un cran
        body += _("\n## Notes carried over from this child's old memory\n\n%s\n") % "\n".join(kept).strip()
    write(path, header(stem, description[:250], "project") + "\n" + body)
    index_add(coord, stem + ".md", _("Task %s") % child, title, section_name("project"))
    return path, True


SEEN = ".memory.seen"  # ce que le contrôle a déjà regardé : fichier -> date de fichier


def seen_load(coord):
    try:
        with open(os.path.join(base(coord), SEEN), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def seen_mark(coord, marks):
    """Retient la date de fichier de ce qui vient d'être contrôlé, pour ne pas le redire à la commande suivante."""
    if not marks:
        return
    data = seen_load(coord)
    data.update(marks)
    try:
        write(os.path.join(base(coord), SEEN), json.dumps(data))
    except OSError:
        pass


def sweep(coord, window=45):
    """Après une commande d'une session : les fichiers de mémoire qu'elle vient d'écrire sans passer par les
    outils d'écriture reçoivent le même traitement (date, ligne d'index, contrôle de forme). Ne regarde que ce
    qui a changé depuis le dernier contrôle, dans les dernières secondes. Renvoie ce qu'il faut dire à la session."""
    seen, now, said, marks = seen_load(coord), time.time(), [], {}
    for name in names(coord):
        path = os.path.join(base(coord), name)
        try:
            st = os.stat(path)
        except OSError:
            continue
        if seen.get(name) == st.st_mtime_ns:
            continue
        if now - st.st_mtime <= window:
            text = touched(coord, path)
            if text:
                said.append(text)
        else:
            marks[name] = st.st_mtime_ns  # ancien, jamais vu : on le note sans rien dire
    seen_mark(coord, marks)
    return "\n".join(said)


CLOSED = "Tâche close."  # i18n-ok : la marque d'une mémoire de tâche close, posée une fois ; l'installeur la cherche telle quelle (memory_sync)


def close(coord, child, note):
    """Note dans la mémoire d'une tâche qu'elle est finie (PR fusionnée, résolue sans PR), sous « État ».
    L'enfant n'est plus là pour l'écrire : sans cela sa mémoire dirait encore « en attente de relecture ».
    Renvoie False si la mémoire n'existe pas ou porte déjà la marque."""
    path = task_path(coord, child)
    text = read(path)
    if not text or CLOSED in text:
        return False
    line = _("%s: %s %s") % (day_words(), " ".join(str(note).split()) or _("finished."), CLOSED)
    lines = text.rstrip("\n").split("\n")
    at = next((i for i, ln in enumerate(lines) if re.match(r"^##\s+(?:État|State)\s*$", ln.strip())), None)  # i18n-ok : rubrique d'une mémoire écrite dans l'une ou l'autre langue
    if at is None:
        lines += ["", _("## State"), line]
    else:
        end = next((i for i in range(at + 1, len(lines)) if re.match(r"^#{1,2}\s", lines[i])), len(lines))
        while end - 1 > at and not lines[end - 1].strip():
            end -= 1
        lines[end:end] = [line]
    write(path, with_stamp("\n".join(lines) + "\n", stamp_now()))
    return True


# ---------------------------------------------------------------------------
# Après une écriture par une session (hook) ou par le front
# ---------------------------------------------------------------------------
def touched(coord, path):
    """Un fichier de la mémoire vient d'être écrit : sa date est mise à jour, sa ligne d'index ajoutée si elle
    manque. Renvoie ce qu'il faut dire à la session quand la forme n'est pas respectée, sinon ''."""
    root = os.path.realpath(base(coord))
    full = os.path.realpath(path)
    name = os.path.basename(full)
    if os.path.dirname(full) != root or not name.endswith(".md") or name.startswith(".") or name in NOT_MEMORY \
            or not os.path.isfile(full):
        return ""
    said = []
    if name != INDEX:
        stamp(full)
        section = index_line(coord, name)
        if section:
            said.append(_("Its line was added to the MEMORY.md index, under “%s”.") % section)
    marks = {name: os.stat(full).st_mtime_ns}
    try:  # l'index a pu recevoir une ligne à l'instant : il est vu, lui aussi
        marks[INDEX] = os.stat(os.path.join(root, INDEX)).st_mtime_ns
    except OSError:
        pass
    seen_mark(coord, marks)
    wrong = [t for lv, t in issues(coord, name) if lv == "forme"]
    if wrong:
        said.insert(0, _("Project memory: %s is not in the agreed form. Fix it now:\n%s\n%s")
                    % (name, "\n".join("- " + t for t in wrong), "" if name == INDEX else _(FORM_TEXT)))  # i18n-ok : marqué par N_
    return "\n".join(s for s in said if s).strip()


# ---------------------------------------------------------------------------
# Commande
# ---------------------------------------------------------------------------
def bad_form(said):
    """Vrai si ce que dit touched() demande une correction (la commande répond alors 3, lu par le hook)."""
    return _("is not in the agreed form") in said


def options(args, known):
    """Sépare les arguments nommés (--type x) des autres."""
    plain, named, i = [], {}, 0
    while i < len(args):
        if args[i].startswith("--") and args[i][2:] in known:
            if i + 1 >= len(args):
                raise ValueError(_("A value is missing after %s.") % args[i])
            named[args[i][2:]] = args[i + 1]
            i += 2
        else:
            plain.append(args[i])
            i += 1
    return plain, named


def main(argv):
    if len(argv) < 3 or argv[0] != "--dir":
        print(_(USAGE), file=sys.stderr)  # i18n-ok : USAGE vient de N_()
        return 2
    coord, cmd, args = argv[1], argv[2], argv[3:]
    try:
        if cmd == "format":
            print(_(FORM_TEXT))  # i18n-ok : marqué par N_
            return 0
        if cmd == "new":
            plain, named = options(args, ("type", "description", "titre", "section", "qui"))
            if len(plain) != 1 or "type" not in named:
                raise ValueError(_('Usage: new <name> --type project|feedback|reference|user --description "…" [--titre "…"] [--section "…"]'))
            path = new(coord, plain[0], named["type"], named.get("description", ""), named.get("titre", ""),
                       named.get("section", ""), named.get("qui"))
            print(_("Created: %s\nIts line is in the MEMORY.md index. Now write the fact in place of the "
                    "“to complete” passages, without touching the header.") % path)
            return 0
        if cmd == "task":
            plain, named = options(args, ("titre", "tache"))
            if len(plain) != 1:
                raise ValueError(_('Usage: task <child> [--titre "…"] [--tache <task file>]'))
            path, made = task(coord, plain[0], named.get("titre", ""), named.get("tache", ""))
            if i18n.is_en():  # l'installeur lit la première ligne et en retire « Créé : » / « Déjà là : » : en anglais, le chemin seul
                print(path)
                print(_("(created)") if made else _("(already there)"))
            else:
                print((_("Created: %s") if made else _("Already there: %s")) % path)
            return 0
        if cmd == "sweep":  # appelé par le hook après une commande : 3 si la forme est à corriger
            said = sweep(coord)
            if said:
                print(said)
            return 3 if bad_form(said) else 0
        if cmd == "close" and len(args) >= 1:
            if close(coord, args[0], " ".join(args[1:])):
                print(_("Memory of task %s: end noted.") % args[0])
            return 0
        if cmd == "touched" and len(args) == 1:  # appelé par le hook après une écriture : 3 si la forme est à corriger
            said = touched(coord, args[0])
            if said:
                print(said)
            return 3 if bad_form(said) else 0
        if cmd == "archive":
            if not args:
                raise ValueError(_("Usage: archive <name> [<name> …]"))
            for name, target in archive(coord, args):
                print(_("%s: moved to the project trash (%s), its index line removed.") % (name, target))
            return 0
        if cmd == "dates":
            done = fill_dates(coord)
            if done:
                print(_("date set: %s") % ", ".join(done))
            return 0
        if cmd == "list":
            info = overview(coord)
            if not info:
                print(_("The project memory is empty."))
            for name in sorted(info, key=lambda n: (n != INDEX, n)):
                d = info[name]
                mark = _("  [form to fix]") if d["forme"] else ""
                print("%s  (%s)%s  %s" % (name, d["type"] or ("index" if name == INDEX else _("no header")), mark, d["description"]))
            return 0
        if cmd == "check":
            found = check(coord, args or None)
            if not found:
                print(_("The project memory is in the agreed form."))
                return 0
            bad = 0
            for name in sorted(found):
                for level, text in found[name]:
                    bad += level == "forme"
                    print(_("%s: %s%s") % (name, "" if level == "forme" else _("(note) "), text))
            return 1 if bad else 0
        print(_(USAGE), file=sys.stderr)  # i18n-ok : USAGE vient de N_()
        return 2
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
