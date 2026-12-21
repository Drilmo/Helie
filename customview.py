#!/usr/bin/env python3
"""Vue personnalisée d'un projet : une page d'avancement tenue à jour par le coordinateur et les enfants.

La page est <COORD_DIR>/view/index.html. Le coordinateur y écrit librement (résumé, décisions, risques).
La liste des tâches, le décompte et la date de mise à jour sont récrits par cette commande, entre des
repères en commentaire, à partir de <COORD_DIR>/view/tasks.json. Mettre une tâche à jour ne demande donc
ni de relire la page ni d'écrire du HTML, et deux sessions qui écrivent en même temps ne se gênent pas.

  customview.py --dir <COORD_DIR> init ["Titre de la page"]
  customview.py --dir <COORD_DIR> set <tâche> [--etat attend|en-cours|a-faire|fait] [--titre "…"] [--note "…"]
                [--etape "fait:…"] [--etape "cours:…"] [--etape "…"] [--lien "PR 12=https://…"] [--par <qui>]
                [--alerte "…"]   une ligne mise en avant sous le titre ; "" l'efface (le superviseur s'en sert
                                 pour dire qu'un enfant est bloqué, arrêté, ou que sa PR attend)
  customview.py --dir <COORD_DIR> remove <tâche>
  customview.py --dir <COORD_DIR> stamp [--par <qui>]     après une modification de la page à la main
  customview.py --dir <COORD_DIR> status

États d'une tâche : attend (elle attend l'utilisateur : PR à relire, question, blocage), en-cours, a-faire, fait.
Un champ non donné garde sa valeur ; donner une --etape remplace toutes les étapes de la tâche.
"""
import datetime
import fcntl
import html
import json
import os
import re
import sys
import time

import i18n  # noqa: E402,F401
from i18n import _, N_  # noqa: E402,F401  (le code s'écrit en anglais : voir docs/i18n.md)

USAGE = N_('Custom view of a project: a progress page kept up to date by the coordinator and the children.\n\nThe page is <COORD_DIR>/view/index.html. The coordinator writes freely in it (summary, decisions, risks).\nThe task list, the count and the update date are rewritten by this command, between comment markers,\nfrom <COORD_DIR>/view/tasks.json. Updating a task therefore needs neither to re-read the page nor to write\nHTML, and two sessions writing at the same time do not get in each other\'s way.\n\n  customview.py --dir <COORD_DIR> init ["Page title"]\n  customview.py --dir <COORD_DIR> set <task> [--etat attend|en-cours|a-faire|fait] [--titre "…"] [--note "…"]\n                [--etape "fait:…"] [--etape "cours:…"] [--etape "…"] [--lien "PR 12=https://…"] [--par <who>]\n                [--alerte "…"]   a line highlighted under the title; "" clears it (the supervisor uses it\n                                 to say that a child is blocked, stopped, or that its PR is waiting)\n  customview.py --dir <COORD_DIR> remove <task>\n  customview.py --dir <COORD_DIR> stamp [--par <who>]     after a hand edit of the page\n  customview.py --dir <COORD_DIR> status\n\nTask states: attend (waiting for the user: PR to review, question, blocker), en-cours, a-faire, fait.\nA field not given keeps its value; giving an --etape replaces all the steps of the task.')  # i18n-ok : mots de commande et identifiants (attend, en-cours…) cités dans le texte
# Les états d'une tâche (attend, en-cours, a-faire, fait) sont des identifiants : rangés dans tasks.json, passés par --etat.
STATES = (("attend", N_("Waiting for you")), ("en-cours", N_("In progress")), ("a-faire", N_("Still to do")), ("fait", N_("Done")))  # i18n-ok : états rangés dans tasks.json
STEP_STATES = ("fait", "cours", "a-faire")
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
MAX_TASKS, MAX_STEPS, MAX_LINKS = 200, 12, 4
PAGE_MAX = 2 * 1024 * 1024

# Les signes d'état, dessinés dans la page : elle n'a droit à aucune image venue d'ailleurs.
MARKS = {
    "attend": '<svg class="signe" viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="7.25"/>'  # i18n-ok : état
              '<circle class="plein" cx="10" cy="10" r="2.5"/></svg>',
    "en-cours": '<svg class="signe" viewBox="0 0 20 20" aria-hidden="true"><circle class="fond" cx="10" cy="10" r="7.25"/>'
                '<path d="M10 2.75a7.25 7.25 0 0 1 7.25 7.25"/></svg>',
    "a-faire": '<svg class="signe" viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="7.25" '
               'stroke-dasharray="2.6 3.1"/></svg>',
    "fait": '<svg class="signe" viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="7.25"/>'
            '<path d="M6.75 10.25l2.25 2.25 4.25-4.75"/></svg>',
}

COMMENT = N_('Custom view of the project. It is displayed in the tracking front, isolated from the rest: its scripts\nwork, but without network (nothing loads anyway, no script, no image, no font) and\nwithout access to the front. Style and scripts are therefore written here, in the page.\nThe front provides the project\'s data at each display, in window.SUIVI:\n  SUIVI.project, SUIVI.generated (seconds), SUIVI.tasks (the tasks of this view),\n  SUIVI.children (the children seen by the supervisor: name, title, group, state, pr, tokens).\nThe coordinator writes freely in the "libre" section. What is between the markers\n"maj", "compte" and "taches" is rewritten by the view command: do not edit it by hand.')  # i18n-ok : mots de commande et identifiants (attend, en-cours…) cités dans le texte
MODEL = """<!doctype html>
<html lang="__LANG__">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<base target="_blank">
<title>__TITRE__</title>
<!--
__COMMENT__
-->
<style>
:root{color-scheme:light dark;--fond:#faf9f5;--surface:#efede6;--trait:#e7e4da;--texte:#141413;--texte-2:#45443f;--texte-3:#6f6e68;
  --vert:#2c7a1c;--violet:#5646c2;--ambre:#8a5a00;--bleu:#2a62c2}
@media (prefers-color-scheme:dark){:root{--fond:#000000;--surface:#202020;--trait:#2a2a2a;--texte:#f9faf9;--texte-2:#cdcec8;
  --texte-3:#91928e;--vert:#5bad41;--violet:#a59be6;--ambre:#dba642;--bleu:#7ca7e9}}
*,*::before,*::after{box-sizing:border-box}
html{-webkit-text-size-adjust:100%;text-size-adjust:100%}
body{margin:0;background:var(--fond);color:var(--texte);-webkit-font-smoothing:antialiased;overflow-wrap:break-word;
  font:400 17px/24px -apple-system,BlinkMacSystemFont,system-ui,"SF Pro Text","Helvetica Neue",Helvetica,Arial,sans-serif}
main{max-width:720px;margin:0 auto;padding:20px 20px 48px}
h1,h2,p,ul,ol{margin:0;padding:0}
ul,ol{list-style:none}
a{color:var(--bleu);text-decoration:underline;text-underline-offset:3px}
code{font-family:ui-monospace,"SF Mono",Menlo,monospace;font-size:.88em}
h1{font-size:22px;line-height:28px;font-weight:600}
h2{margin-top:32px;font-size:15px;line-height:20px;font-weight:600;color:var(--texte-2)}
.maj{margin-top:4px;font-size:13px;line-height:18px;color:var(--texte-3)}
.relire{margin-left:8px;padding:0;border:0;background:none;font:inherit;color:var(--bleu);text-decoration:underline;
  text-underline-offset:3px;cursor:pointer}
.libre{margin-top:20px}
.libre h2{margin-top:24px}
.libre p,.libre ul{margin-top:8px}
.libre ul{padding-left:20px;list-style:disc}
.jauge{height:4px;margin-top:24px;border-radius:2px;background:var(--surface);overflow:hidden}
.jauge span{display:block;height:100%;border-radius:2px;background:var(--vert)}
.compte{margin-top:8px;font-size:15px;line-height:20px;color:var(--texte-2)}
.taches{margin-top:4px}
.tache{display:grid;grid-template-columns:20px minmax(0,1fr);column-gap:12px;padding:12px 0;border-bottom:1px solid var(--trait)}
.tache>*{grid-column:2}
.tache>.signe{grid-column:1;grid-row:1;margin-top:2px}
.signe{display:block;width:20px;height:20px;fill:none;stroke:currentColor;stroke-width:1.75;stroke-linecap:round;stroke-linejoin:round}
.signe .plein{fill:currentColor;stroke:none}
.signe .fond{opacity:.3}
.attend>.signe{color:var(--ambre)}.en-cours>.signe{color:var(--violet)}.a-faire>.signe{color:var(--texte-3)}.fait>.signe{color:var(--vert)}
.t-titre{grid-row:1;font-weight:600}
.fait .t-titre{font-weight:400;color:var(--texte-2)}
.t-note{margin-top:2px;font-size:15px;line-height:20px;color:var(--texte-2)}
.t-alerte{margin-top:2px;font-size:15px;line-height:20px;color:var(--ambre)}
.etapes{margin-top:8px}
.etapes li{position:relative;padding-left:16px;font-size:15px;line-height:22px;color:var(--texte-3)}
.etapes li::before{content:"";position:absolute;left:1px;top:8px;width:6px;height:6px;border-radius:50%;border:1px solid currentColor}
.etapes .fait::before{background:var(--vert);border-color:var(--vert)}
.etapes .cours{color:var(--texte)}
.etapes .cours::before{background:var(--violet);border-color:var(--violet)}
.t-pied{margin-top:8px;font-size:13px;line-height:18px;color:var(--texte-3)}
.t-pied a{margin-left:8px}
.vide{margin-top:24px;font-size:15px;line-height:20px;color:var(--texte-3)}
</style>
</head>
<body>
<main>
<header>
<h1>__TITRE__</h1>
<p class="maj"><!-- maj -->__NOT_UPDATED__<!-- /maj --><button class="relire" type="button" onclick="location.reload()">__RELOAD__</button></p>
</header>
<section class="libre">
<p>__SUMMARY__</p>
</section>
<!-- compte --><!-- /compte -->
<!-- taches -->
<p class="vide">__NO_TASK__</p>
<!-- /taches -->
</main>
</body>
</html>
"""  # i18n-ok : la page, ses classes et ses repères sont des identifiants


def model(title):
    """La page neuve, dans la langue d'Helie."""
    return (MODEL.replace("__LANG__", i18n.lang()).replace("__COMMENT__", _(COMMENT))  # i18n-ok : marqué par N_
            .replace("__NOT_UPDATED__", _("Not updated yet")).replace("__RELOAD__", _("Reload"))
            .replace("__SUMMARY__", _("The coordinator has not summarized the project yet."))
            .replace("__NO_TASK__", _("No task is listed here yet.")).replace("__TITRE__", html.escape(title)))


def page_path(coord):
    return os.path.join(coord, "view", "index.html")


def _data_path(coord):
    return os.path.join(coord, "view", "tasks.json")


def exists(coord):
    return os.path.isfile(page_path(coord))


def load(coord):
    """Les tâches de la vue, dans l'ordre où elles ont été inscrites."""
    try:
        with open(_data_path(coord), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    tasks = data.get("tasks") if isinstance(data, dict) else None
    return [t for t in tasks if isinstance(t, dict) and t.get("name")] if isinstance(tasks, list) else []


def _write(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def _moment(ts):
    d = datetime.datetime.fromtimestamp(ts)
    return _("%s at %s") % (i18n.date_text(d, weekday=True), i18n.clock(d.hour, d.minute))


def _short(ts):
    d = datetime.datetime.fromtimestamp(ts)
    return _("%s at %s") % (i18n.date_text(d), i18n.clock(d.hour, d.minute))


def _between(text, mark, content):
    """Remplace ce qui est entre <!-- mark --> et <!-- /mark -->. Renvoie (texte, repère trouvé)."""
    pattern = re.compile(r"(<!-- %s -->)(.*?)(<!-- /%s -->)" % (mark, mark), re.S)
    if not pattern.search(text):
        return text, False
    return pattern.sub(lambda m: m.group(1) + content + m.group(3), text, count=1), True


def _pr_link(coord, name):
    """La PR qu'un enfant a notée dans son dossier, si elle y est."""
    try:
        with open(os.path.join(coord, "children", name, "PR"), encoding="utf-8") as f:
            url = f.readline().strip()
    except OSError:
        return None
    m = re.match(r"^https://[A-Za-z0-9.-]+/[^\s\"'<>]+/pull/(\d+)$", url)
    return ["PR %s" % m.group(1), url] if m else None


def _task_html(coord, task):
    e = html.escape
    state = task.get("state") if task.get("state") in MARKS else "a-faire"
    out = ['<li class="tache %s" id="tache-%s">%s<p class="t-titre">%s</p>'
           % (state, e(task["name"]), MARKS[state], e(task.get("title") or task["name"]))]
    if task.get("alert"):
        out.append('<p class="t-alerte">%s</p>' % e(task["alert"]))
    if task.get("note"):
        out.append('<p class="t-note">%s</p>' % e(task["note"]))
    steps = task.get("steps") or []
    if state == "fait":  # une tâche faite n'a plus d'étape en cours ni à venir
        steps = [["fait", text] for _s, text in steps]
    if steps:
        out.append('<ol class="etapes">%s</ol>' % "".join(
            '<li%s>%s</li>' % ('' if s == "a-faire" else ' class="%s"' % s, e(text)) for s, text in steps))
    links = list(task.get("links") or [])
    pr = _pr_link(coord, task["name"])
    if pr and not any(url == pr[1] for _label, url in links):
        links.append(pr)
    foot = "%s, %s" % (e(task.get("by") or task["name"]), _short(task.get("updated") or time.time()))
    foot += "".join('<a href="%s" target="_blank" rel="noopener noreferrer">%s</a>' % (e(url), e(label)) for label, url in links)
    out.append('<p class="t-pied">%s</p></li>' % foot)
    return "".join(out)


def _count_html(tasks):
    if not tasks:
        return ""
    n = {key: sum(1 for t in tasks if t.get("state") == key) for key, _label in STATES}
    total = len(tasks)
    bits = [i18n.form(n["fait"], "%d task done out of %d", "%d tasks done out of %d", True) % (n["fait"], total)]
    if n["en-cours"]:
        bits.append(_("%d in progress") % n["en-cours"])
    if n["a-faire"]:
        bits.append(_("%d to do") % n["a-faire"])
    if n["attend"]:  # i18n-ok : état
        bits.append(i18n.form(n["attend"], "%d is waiting for you", "%d are waiting for you") % n["attend"])  # i18n-ok : état
    return ('\n<div class="jauge"><span style="width:%d%%"></span></div>\n<p class="compte">%s.</p>\n'
            % (round(100 * n["fait"] / total), ", ".join(bits)))


def _tasks_html(coord, tasks):
    if not tasks:
        return '\n<p class="vide">%s</p>\n' % _("No task is listed here yet.")
    out = []
    for key, label in STATES:
        rows = [t for t in tasks if (t.get("state") if t.get("state") in MARKS else "a-faire") == key]
        if key == "fait":
            rows.sort(key=lambda t: -(t.get("updated") or 0))  # le plus récent d'abord
        if rows:
            out.append('<h2>%s</h2>\n<ul class="taches">\n%s\n</ul>' % (_(label), "\n".join(_task_html(coord, t) for t in rows)))  # i18n-ok : label vient de N_()
    return "\n" + "\n".join(out) + "\n"


def _render(coord, tasks, by, now):
    """Récrit dans la page ce qui dépend des tâches. Renvoie les repères que la page n'a plus."""
    with open(page_path(coord), encoding="utf-8", errors="replace") as f:
        text = f.read(PAGE_MAX + 1)
    if len(text) > PAGE_MAX:
        raise ValueError(_("The view page is over 2 MB: make it lighter."))
    missing = []
    for mark, content in (("maj", _("Updated %s by %s") % (_moment(now), html.escape(by))),
                          ("compte", _count_html(tasks)), ("taches", _tasks_html(coord, tasks))):  # i18n-ok : repère de la page
        text, found = _between(text, mark, content)
        if not found:
            missing.append(mark)
    _write(page_path(coord), text)
    return missing


def _locked(coord, work):
    os.makedirs(os.path.join(coord, "view"), exist_ok=True)
    with open(os.path.join(coord, "view", ".lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return work()


def init(coord, title=""):
    """Crée la page depuis le modèle si elle n'existe pas. Renvoie True si elle vient d'être créée."""
    def work():
        if exists(coord):
            return False
        _write(page_path(coord), model(title.strip()[:120] or _("Project progress")))
        _render(coord, load(coord), _("the front"), time.time())
        return True
    return _locked(coord, work)


def _clean(text, limit):
    return " ".join(str(text).split())[:limit]


def set_task(coord, name, state=None, title=None, note=None, steps=None, links=None, by=None, now=None, alert=None):
    """Inscrit ou met à jour une tâche, puis récrit la page. Renvoie les repères manquants. Lève ValueError."""
    now = now or time.time()
    if not NAME.match(name or ""):
        raise ValueError(_("Invalid task name: letters, digits, dots, dashes, 64 characters at most."))
    if state is not None and state not in MARKS:
        raise ValueError(_("Unknown state: attend, en-cours, a-faire or fait."))  # i18n-ok : états, valeurs de --etat
    clean_steps = None
    if steps is not None:
        clean_steps = []
        for raw in steps[:MAX_STEPS]:
            head, sep, rest = str(raw).partition(":")
            s, text = (head.strip(), rest) if sep and head.strip() in STEP_STATES else ("a-faire", raw)
            if _clean(text, 160):
                clean_steps.append([s, _clean(text, 160)])
    clean_links = None
    if links is not None:
        clean_links = []
        for raw in links[:MAX_LINKS]:
            label, sep, url = str(raw).partition("=")
            url = url.strip()
            if not sep or not re.match(r"^https?://[^\s\"'<>]+$", url):
                raise ValueError(_('Unreadable link: write "label=https://…".'))
            clean_links.append([_clean(label, 40) or _("link"), url[:500]])

    def work():
        if not exists(coord):
            return None
        tasks = load(coord)
        task = next((t for t in tasks if t["name"] == name), None)
        if task is None:
            if len(tasks) >= MAX_TASKS:
                raise ValueError(_("The view already has %d tasks: remove some first.") % MAX_TASKS)
            task = {"name": name, "state": "a-faire", "title": _task_title(coord, name), "created": now}
            tasks.append(task)
        if state is not None:
            task["state"] = state
        if title is not None and _clean(title, 200):
            task["title"] = _clean(title, 200)
        if note is not None:
            task["note"] = _clean(note, 600)
        if alert is not None:
            task["alert"] = _clean(alert, 200)
        if clean_steps is not None:
            task["steps"] = clean_steps
        if clean_links is not None:
            task["links"] = clean_links
        task["updated"], task["by"] = now, _clean(by or name, 64)
        _write(_data_path(coord), json.dumps({"tasks": tasks}, ensure_ascii=False, indent=1))
        return _render(coord, tasks, task["by"], now)
    return _locked(coord, work)


def _task_title(coord, name):
    """Le titre donné par le coordinateur en tête de la tâche de l'enfant, s'il y en a un."""
    try:
        with open(os.path.join(coord, "children", name, "TASK.md"), encoding="utf-8") as f:
            first = f.readline()
    except OSError:
        return name
    m = re.match(r"^#\s*(?:(?:Tâche|Task)\s*:)?\s*(.+)$", first.strip())  # i18n-ok : le titre d'une TASK.md écrite dans l'une ou l'autre langue
    return _clean(m.group(1), 200) if m else name


def remove_task(coord, name, by=None):
    by = by or _("the coordinator")

    def work():
        if not exists(coord):
            return None
        tasks = load(coord)
        left = [t for t in tasks if t["name"] != name]
        if len(left) == len(tasks):
            raise ValueError(_("No task %s in the view.") % name)
        _write(_data_path(coord), json.dumps({"tasks": left}, ensure_ascii=False, indent=1))
        return _render(coord, left, by, time.time())
    return _locked(coord, work)


def stamp(coord, by=None):
    by = by or _("the coordinator")

    def work():
        return _render(coord, load(coord), by, time.time()) if exists(coord) else None
    return _locked(coord, work)


NO_VIEW = N_("This project has no custom view: nothing to update, do not come back to it.")


def _report(missing, done):
    if missing is None:
        print(_(NO_VIEW))  # i18n-ok : NO_VIEW vient de N_()
        return 0
    print(done)
    if missing:
        print(_("Warning: the page no longer has the marker %s. What it enclosed is no longer updated there; tell the coordinator.")
              % ", ".join("<!-- %s -->" % m for m in missing))
    return 0


def main(argv):
    if len(argv) < 3 or argv[0] != "--dir":
        print(_(USAGE), file=sys.stderr)  # i18n-ok : USAGE vient de N_()
        return 2
    coord, cmd, args = argv[1], argv[2], argv[3:]
    default_by = os.environ.get("VIEW_BY", "").strip()
    try:
        if cmd == "init":
            made = init(coord, " ".join(args))
            print((_("View created: %s") if made else _("The view already exists: %s")) % page_path(coord))
            return 0
        if cmd == "status":
            if not exists(coord):
                print(_("This project has no custom view."))
                return 0
            print(_("View: %s (modified %s)") % (page_path(coord), _short(os.path.getmtime(page_path(coord)))))
            for t in load(coord):
                print("%s  %s  %s" % (t["name"], t.get("state", "a-faire"), t.get("title", "")))
            return 0
        if cmd == "stamp":
            by = args[1] if len(args) == 2 and args[0] == "--par" else (default_by or _("the coordinator"))
            return _report(stamp(coord, by), _("View date updated."))
        if cmd == "remove" and len(args) == 1:
            return _report(remove_task(coord, args[0], default_by or _("the coordinator")), _("Task %s removed from the view.") % args[0])
        if cmd == "set" and args:
            name, rest = args[0], args[1:]
            fields = {"etat": None, "titre": None, "note": None, "par": None, "alerte": None}
            steps, links = None, None
            while rest:
                key = rest.pop(0)
                if not rest or not key.startswith("--"):
                    raise ValueError(_("Unreadable option: %s. Each option takes a value.") % key)
                value = rest.pop(0)
                if key == "--etape":
                    steps = (steps or []) + [value]
                elif key == "--lien":
                    links = (links or []) + [value]
                elif key[2:] in fields:
                    fields[key[2:]] = value
                else:
                    raise ValueError(_("Unknown option: %s.") % key)
            missing = set_task(coord, name, fields["etat"], fields["titre"], fields["note"], steps, links,
                               fields["par"] or default_by or name, alert=fields["alerte"])
            return _report(missing, _("Task %s updated in the view.") % name)
        print(_(USAGE), file=sys.stderr)  # i18n-ok : USAGE vient de N_()
        return 2
    except (ValueError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
