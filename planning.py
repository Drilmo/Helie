#!/usr/bin/env python3
"""Tâches planifiées d'un projet : des consignes envoyées au coordinateur à heure fixe.

Elles vivent dans <COORD_DIR>/schedules.json. Le front de suivi les déclenche à l'heure dite, sans
consommer de tokens tant qu'il attend ; seule la consigne, une fois envoyée, en consomme.
Ce programme sert aussi de commande, pour toi et pour le coordinateur (coord/schedule.sh) :

  planning.py --dir <COORD_DIR> list
  planning.py --dir <COORD_DIR> add jour 08:00 "Fais-moi le point du matin"
  planning.py --dir <COORD_DIR> add semaine lundi 09:00 "Rapport de la semaine"
  planning.py --dir <COORD_DIR> add heures 6 "Vérifie les PR en attente"
  planning.py --dir <COORD_DIR> add fois 1764800000+120 "Limite réinitialisée : relance les enfants"
      (une seule fois, puis la tâche s'efface ; l'instant est une heure Unix, avec ou sans « +secondes »,
       ou une date : 2026-12-03T14:30)
  planning.py --dir <COORD_DIR> pause <id> | resume <id> | remove <id>

Les mots de commande s'écrivent aussi en anglais : day, week, hours, once, et monday…sunday ; en espagnol : día, semana, horas, vez, et lunes…domingo.
"""
import datetime
import fcntl
import json
import os
import re
import secrets
import sys
import time

import i18n
from i18n import _, N_

DAYS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]  # i18n-ok : mots de commande lus
DAYS_EN = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
DAYS_ES = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]  # i18n-ok : mots de commande espagnols
EVERY = {"jour": "day", "day": "day", "semaine": "week", "week": "week", "heures": "hours", "hours": "hours",
         "fois": "once", "once": "once", "día": "day", "dia": "day", "semana": "week", "horas": "hours",
         "vez": "once"}  # i18n-ok : mots de commande français, anglais et espagnols
USAGE = N_("Scheduled tasks of a project: instructions sent to the coordinator at set times.\n\n  planning.py --dir <COORD_DIR> list\n  planning.py --dir <COORD_DIR> add day 08:00 \"Give me the morning update\"\n  planning.py --dir <COORD_DIR> add week monday 09:00 \"Weekly report\"\n  planning.py --dir <COORD_DIR> add hours 6 \"Check the pending PRs\"\n  planning.py --dir <COORD_DIR> add once 1764800000+120 \"Limit reset: resume the children\"\n      (once, then the task deletes itself; the time is a Unix time, with or without \"+seconds\",\n       or a date: 2026-12-03T14:30)\n  planning.py --dir <COORD_DIR> pause <id> | resume <id> | remove <id>")
MAX_TASKS = 40
TEXT_MAX = 2000
LATE = 12 * 3600  # au-delà de ce retard, une tâche à heure fixe est sautée plutôt que rattrapée


def _path(coord):
    return os.path.join(coord, "schedules.json")


def load(coord):
    """Les tâches du projet, dans l'ordre de leur création."""
    try:
        with open(_path(coord), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    tasks = data.get("tasks") if isinstance(data, dict) else None
    return [t for t in tasks if isinstance(t, dict) and t.get("id") and t.get("text")] if isinstance(tasks, list) else []


def _save(coord, tasks):
    tmp = _path(coord) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"tasks": tasks}, f, ensure_ascii=False, indent=1)
    os.replace(tmp, _path(coord))


def change(coord, edit):
    """Lit, modifie et récrit les tâches d'un seul tenant : edit(tâches) renvoie la nouvelle liste."""
    os.makedirs(coord, exist_ok=True)
    with open(os.path.join(coord, ".schedules.lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        tasks = edit(load(coord))
        _save(coord, tasks)
        return tasks


def parse_clock(text):
    """« 8:00 », « 08h30 » ou « 8h » -> (heure, minute) ; None si ce n'est pas une heure."""
    m = re.match(r"^\s*(\d{1,2})\s*(?:[:hH]\s*(\d{1,2})?)?\s*$", str(text))
    if not m:
        return None
    hour, minute = int(m.group(1)), int(m.group(2) or 0)
    return (hour, minute) if hour < 24 and minute < 60 else None


def parse_instant(text):
    """« 1764800000 », « 1764800000+120 », « 2026-12-03T14:30 » ou « 2026-12-03 14:30 » -> secondes ; None sinon."""
    m = re.match(r"^(.*?)(?:\+\s*(\d{1,6}))?$", str(text).strip())
    base, extra = m.group(1).strip(), int(m.group(2) or 0)
    if re.match(r"^\d{9,11}(\.\d+)?$", base):
        return float(base) + extra
    try:
        return datetime.datetime.fromisoformat(base.replace("Z", "+00:00")).timestamp() + extra
    except ValueError:
        return None


def next_run(task, after):
    """L'instant du prochain déclenchement d'une tâche, strictement après « after » (en secondes)."""
    if task.get("every") == "once":
        return task.get("at") or after
    if task.get("every") == "hours":
        step = max(1, int(task.get("hours") or 1)) * 3600
        base = task.get("last") or task.get("created") or after
        return max(base + step, after + 1) if task.get("last") else base + step
    hour, minute = task.get("hour", 8), task.get("minute", 0)
    day = datetime.datetime.fromtimestamp(after).replace(hour=hour, minute=minute, second=0, microsecond=0)
    for __ in range(9):
        if day.timestamp() > after and (task.get("every") != "week" or day.weekday() == task.get("weekday", 0)):
            return day.timestamp()
        day += datetime.timedelta(days=1)
    return day.timestamp()


def clock(hour, minute):
    return i18n.clock(hour, minute)


def describe(task):
    """« chaque jour à 8 h », « chaque lundi à 9 h », « toutes les 6 heures », « une fois, le 03/12 à 14:30 »."""
    if task.get("every") == "once":
        return _("once, on %s") % _when(task.get("at"))
    if task.get("every") == "hours":
        n = max(1, int(task.get("hours") or 1))
        return _("every hour") if n == 1 else _("every %d hours") % n
    at = clock(task.get("hour", 8), task.get("minute", 0))
    if task.get("every") == "week":
        return _("every %s at %s") % (i18n.day_name(task.get("weekday", 0) % 7), at)
    return _("every day at %s") % at


def make(every, text, hour=8, minute=0, weekday=0, hours=6, now=None, at=None):
    """Une nouvelle tâche, vérifiée. Lève ValueError avec une phrase à montrer."""
    now = now or time.time()
    text = " ".join(str(text).split()) if "\n" not in str(text) else str(text).strip()
    if not text:
        raise ValueError(_("The instruction is empty."))
    if len(text) > TEXT_MAX:
        raise ValueError(_("The instruction is too long: %d characters at most.") % TEXT_MAX)
    if every not in ("day", "week", "hours", "once"):
        raise ValueError(_("Unknown frequency: day, week, hours or once."))
    task = {"id": secrets.token_hex(4), "text": text, "every": every, "active": True, "created": now}
    if every == "once":
        if at is None:
            raise ValueError(_("Unreadable time: a Unix time (1764800000, 1764800000+120) or a date (2026-12-03T14:30)."))
        if float(at) < now - 60:
            raise ValueError(_("That time has already passed: do it now."))
        if float(at) > now + 366 * 86400:
            raise ValueError(_("That time is more than a year away."))
        task["at"] = float(at)
    elif every == "hours":
        if not 1 <= int(hours) <= 168:
            raise ValueError(_("The interval goes from 1 to 168 hours."))
        task["hours"] = int(hours)
    else:
        if not (0 <= int(hour) < 24 and 0 <= int(minute) < 60):
            raise ValueError(_("Invalid time."))
        task["hour"], task["minute"] = int(hour), int(minute)
        if every == "week":
            task["weekday"] = int(weekday) % 7
    task["next"] = next_run(task, now)
    return task


def add(coord, task):
    def edit(tasks):
        if len(tasks) >= MAX_TASKS:
            raise ValueError(_("This project already has %d scheduled tasks: remove one first.") % MAX_TASKS)
        return tasks + [task]
    return change(coord, edit)


def update(coord, task_id, **fields):
    """Modifie une tâche. Renvoie la tâche modifiée, ou None si elle n'existe plus."""
    found = []

    def edit(tasks):
        for t in tasks:
            if t["id"] == task_id:
                t.update(fields)
                if fields.get("active") is True:  # une tâche reprise repart de maintenant, sans rattrapage
                    t["next"] = next_run(t, time.time())
                found.append(t)
        return tasks
    change(coord, edit)
    return found[0] if found else None


def remove(coord, task_id):
    before = len(load(coord))
    return len(change(coord, lambda tasks: [t for t in tasks if t["id"] != task_id])) < before


def due(task, now):
    """« run » si la tâche doit partir maintenant, « late » si son heure est passée depuis trop longtemps, sinon ''."""
    if not task.get("active", True):
        return ""
    nxt = task.get("next") or 0
    if nxt > now:
        return ""
    return "late" if task.get("every") != "hours" and now - nxt > LATE else "run"


def _when(ts):
    return datetime.datetime.fromtimestamp(ts).strftime(_("%m/%d at %H:%M")) if ts else _("never")


def main(argv):
    if len(argv) < 3 or argv[0] != "--dir":
        print(_(USAGE), file=sys.stderr)  # i18n-ok : USAGE vient de N_()
        return 2
    coord, cmd, args = argv[1], argv[2], argv[3:]
    try:
        if cmd == "list":
            tasks = load(coord)
            if not tasks:
                print(_("No scheduled task."))
            for t in tasks:
                state = "" if t.get("active", True) else _(" (paused)")
                print(_("%s  %s%s  next: %s  last: %s  |  %s")
                      % (t["id"], describe(t), state, _when(t.get("next")) if t.get("active", True) else "-",
                         _when(t.get("last")), t["text"][:120].replace("\n", " ")))
            return 0
        kind = EVERY.get(args[0].lower()) if cmd == "add" and args else None
        if cmd == "add" and len(args) >= 3 and kind in ("day", "week"):
            rest = args[1:]
            weekday = 0
            if kind == "week":
                day = rest[0].lower()
                if day not in DAYS + DAYS_EN + DAYS_ES or len(rest) < 3:
                    raise ValueError(_('Usage: add week <monday…sunday> <hh:mm> "instruction"'))
                weekday = (DAYS.index(day) if day in DAYS else DAYS_EN.index(day) if day in DAYS_EN else DAYS_ES.index(day))
                rest = rest[1:]
            at = parse_clock(rest[0])
            if at is None:
                raise ValueError(_("Unreadable time: write 08:00 or 8:30."))
            task = make(kind, " ".join(rest[1:]), at[0], at[1], weekday)
        elif cmd == "add" and len(args) >= 3 and kind == "once":
            rest = args[1:]
            if len(rest) >= 3 and re.match(r"^\d{4}-\d{2}-\d{2}$", rest[0]) and re.match(r"^\d{1,2}:\d{2}", rest[1]):
                rest = [rest[0] + "T" + rest[1]] + rest[2:]  # la date et l'heure données en deux mots
            task = make("once", " ".join(rest[1:]), at=parse_instant(rest[0]))
        elif cmd == "add" and len(args) >= 3 and kind == "hours":
            task = make("hours", " ".join(args[2:]), hours=int(args[1]))
        elif cmd in ("pause", "resume") and len(args) == 1:
            if update(coord, args[0], active=(cmd == "resume")) is None:
                raise ValueError(_("No task %s.") % args[0])
            print((_("Task %s resumed.") if cmd == "resume" else _("Task %s paused.")) % args[0])
            return 0
        elif cmd == "remove" and len(args) == 1:
            if not remove(coord, args[0]):
                raise ValueError(_("No task %s.") % args[0])
            print(_("Task %s removed.") % args[0])
            return 0
        else:
            print(_(USAGE), file=sys.stderr)  # i18n-ok : USAGE vient de N_()
            return 2
        add(coord, task)
        print(_("Task %s scheduled: %s. Next: %s.") % (task["id"], describe(task), _when(task["next"])))
        return 0
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
