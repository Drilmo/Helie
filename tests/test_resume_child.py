"""Relancer un enfant arrêté ou en échec : python3 -m unittest discover tests (non installés).

Rouvrir sa session (claude respawn) ne le remet pas au travail, un message si. Aucun appel au vrai claude."""
import importlib.util
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest import mock

os.environ["HELIE_LANG"] = "fr"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ["HELIE_DATA"] = tempfile.mkdtemp(prefix="helie-relance-")  # avant l'import : front.py y range ses fichiers
_spec = importlib.util.spec_from_file_location("front_relance", os.path.join(ROOT, "front.py"))
F = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(F)

# Un faux claude fidèle à ce qui est mesuré : respawn rouvre sans remettre au travail, un message remet au travail une
# session sans processus, et fait naître une copie de celle qui en a un.
CLAUDE = """#!/usr/bin/env python3
import json, os, sys
os.chdir(os.path.dirname(os.path.abspath(__file__)))
args = sys.argv[1:]
rows = json.load(open("sessions.json"))
if args[0] == "agents":
    n = int(open("reads").read() or 0) + 1 if os.path.exists("reads") else 0
    if n: open("reads", "w").write(str(n))
    lost = open("lost").read().split() if os.path.exists("lost") else []
    print("" if str(n) in lost else json.dumps(rows)); sys.exit()
open("stdin.log", "a").write(sys.stdin.read())
open("calls.log", "a").write(" ".join(args) + "\\n")
if args[0] == "--resume" and os.path.exists("refuse"):
    sys.exit(1)
for s in list(rows):
    if args[0] in ("stop", "respawn") and s["id"] == args[1]:
        s.update({"pid": None, "status": None} if args[0] == "stop" else {"state": "working", "pid": 2, "status": "idle"})
        if args[0] == "stop" and s["state"] in ("working", "blocked"):
            s["state"] = "stopped"
    if args[0] == "--resume" and s["sessionId"] == args[1]:
        if s["pid"] or s["state"] == "working":
            print("this started a copy as x"); rows.append(dict(s, id="copie", startedAt=99))
        else:
            s.update(state="working", pid=3, status="idle" if os.path.exists("slow") else "busy")
json.dump(rows, open("sessions.json", "w"))
if args[0] == "--resume" and os.path.exists("meanwhile.py"):  # ce que quelqu'un d'autre fait pendant ce temps
    exec(open("meanwhile.py").read())
"""


class Project(unittest.TestCase):
    """Un projet installé au plus court, avec un faux claude qui note ce qu'on lui demande."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="helie-enfants-"))
        self.addCleanup(shutil.rmtree, self.tmp)
        self.root, self.coord, self.bin = (os.path.join(self.tmp, n) for n in ("projet", "coord", "bin"))
        for d in (os.path.join(self.root, "coord"), os.path.join(self.coord, "children"), self.bin, os.path.join(self.tmp, "home")):
            os.makedirs(d)
        for name in ("resume-child.sh", "child-sessions.py", "overview.py", "set-mode.sh", "child-opts.sh"):
            shutil.copy(os.path.join(ROOT, "templates", "coord", name), os.path.join(self.root, "coord", name))
        shutil.copy(os.path.join(ROOT, "i18n.sh"), os.path.join(self.root, "coord", "i18n.sh"))
        self.put("projet/coord/config.env", "COORD_DIR='%s'\nCHILD_PERMISSION_MODE='auto'\n" % self.coord)
        self.put("projet/coord/relaunch-child.sh", '#!/bin/bash\nprintf "copie %%s\\n" "$*" >> \'%s/calls.log\'\n' % self.bin, 0o755)
        self.put("bin/claude", CLAUDE, 0o755)
        self.put("bin/sleep", "#!/bin/bash\nexit 0\n", 0o755)
        self.put("bin/gh", "#!/bin/bash\nexit 1\n", 0o755)
        self.meanwhile("")
        self.env = dict(os.environ, HOME=os.path.join(self.tmp, "home"), HELIE_LANG="en",
                        PATH=self.bin + os.pathsep + os.environ["PATH"])

    def put(self, path, text, mode=0o644):
        path = os.path.join(self.tmp, path)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(path, mode)

    def meanwhile(self, code):
        """Ce qui arrive pendant la première relance : code, avec rows (les sessions) et mark(nom, marque)."""
        self.put("bin/meanwhile.py", "def mark(who, name): open(os.path.join(%r, 'children', who, name), 'w').close()\n"
                 "def now(who, *v): [s.update(state=v[0], status=v[1], pid=v[2]) for s in rows if s['name'] == who]\n"
                 "%s\njson.dump(rows, open('sessions.json', 'w')); os.remove('meanwhile.py')\n" % (self.coord, code))

    def real_relaunch(self):
        with open(os.path.join(ROOT, "templates", "coord", "relaunch-child.sh"), encoding="utf-8") as f:
            self.put("projet/coord/relaunch-child.sh", f.read(), 0o755)

    def marked(self, name, mark="STOPPED"):
        return os.path.exists(os.path.join(self.coord, "children", name, mark))

    def one_pass(self):
        r = subprocess.run(["python3", "coord/overview.py", self.root], cwd=self.root, env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(os.path.join(self.coord, "overview.json"), encoding="utf-8") as f:
            return {c["name"]: c for c in json.load(f)["children"]}

    def events(self):
        with open(os.path.join(self.coord, "events.log"), encoding="utf-8") as f:
            return [(e["child"], e["event"], e["detail"]) for e in map(json.loads, f)]

    def set_mode(self, mode="acceptEdits"):
        self.put("bin/calls.log", "")
        r = subprocess.run(["bash", "coord/set-mode.sh", mode], cwd=self.root, env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(os.path.join(self.bin, "calls.log"), encoding="utf-8") as f:
            return [" ".join(c.split()[:2]) for c in f], r.stdout

    def children(self, **kids):
        """nom=(état, activité, *marques) : ses sessions et ses fichiers de suivi."""
        rows = []
        for n, (name, (state, status, *marks)) in enumerate(sorted(kids.items())):
            os.makedirs(os.path.join(self.coord, "children", name), exist_ok=True)
            for mark in marks:
                self.put("coord/children/%s/%s" % (name, mark), "https://github.com/a/b/pull/1\n" if mark == "WAIT" else "")
            rows.append({"id": "id-" + name, "sessionId": "sid-" + name, "name": name, "kind": "background", "cwd": self.root,
                         "startedAt": n, "state": state, "status": status, "pid": 99999999 if status else None})
        self.put("bin/sessions.json", json.dumps(rows))

    def sessions(self):
        with open(os.path.join(self.bin, "sessions.json"), encoding="utf-8") as f:
            return json.load(f)

    def resume(self, *args):
        for log in ("calls.log", "stdin.log"):
            self.put("bin/" + log, "")
        r = subprocess.run(["bash", "coord/resume-child.sh", *args], cwd=self.root, env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(os.path.join(self.bin, "stdin.log"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "")  # la liste des enfants à relancer n'est pas pour claude
        with open(os.path.join(self.bin, "calls.log"), encoding="utf-8") as f:
            return f.read().replace(F.TASK_TEXT, "<message>").splitlines(), r

    def test_a_pass_that_cannot_read_the_sessions_keeps_the_time_of_the_last_good_one(self):
        self.children(base=("blocked", "idle"))
        path = os.path.join(self.coord, "overview.json")
        self.one_pass()
        first = F.read_json(path)
        self.assertTrue(first["sessions_available"])
        self.assertLessEqual(abs(first["sessions_at"] - os.path.getmtime(path)), 60)
        self.put("bin/sessions.json", "")  # claude ne répond plus
        for _turn in range(2):
            self.assertEqual(self.one_pass()["base"]["state"], "blocked")
            later = F.read_json(path)
            self.assertEqual((later["sessions_available"], later["sessions_at"]), (False, first["sessions_at"]))

    def test_all_puts_the_stopped_children_back_to_work(self):
        self.children(a=("stopped", None), b=("failed", None), c=("failed", "idle"), d=("stopped", None, "DONE"),
                      e=("stopped", None, "PAUSED"), f=("stopped", None, "STOPPED"), g=("stopped", None, "WAIT"),
                      h=("failed", None, "WAIT"), m=("failed", None, "STOPPED"), i=("working", None), j=("working", "busy"), k=("done", None),
                      l=("blocked", "idle"))
        did, r = self.resume("--all")
        self.assertEqual(did, ["--resume sid-a --bg <message>", "--resume sid-b --bg <message>",
                               "stop id-c", "--resume sid-c --bg <message>",  # encore ouverte : arrêtée d'abord
                               "--resume sid-h --bg <message>"])  # en échec : ce n'est pas l'attente d'une PR
        self.assertEqual(r.stdout.count("resuming "), 4)
        self.assertNotIn("copie", [s["id"] for s in self.sessions()])
        for name in "fm":  # une session en échec que tu arrêtes reste « en échec » (mesuré)
            self.assertIn("- %s: stopped from the front, not to be resumed unless asked" % name, r.stdout)
        self.assertIn("- g: stopped\n", r.stdout)

    def test_one_child_by_name(self):
        for (state, status, *marks), want in (
                (("stopped", None), ["--resume sid-a --bg <message>"]),
                (("stopped", None, "STOPPED"), ["--resume sid-a --bg <message>"]),  # nommé, il est demandé
                (("stopped", None, "WAIT"), ["--resume sid-a --bg <message>"]),
                (("failed", "idle", "DONE"), ["stop id-a", "--resume sid-a --bg <message>"]),
                (("stopped", None, "DONE"), ["respawn id-a"]),  # il avait fini : seulement joignable
                (("done", None), ["respawn id-a"]),
                (("stopped", None, "PAUSED"), ["respawn id-a"]),  # sa pause se lève autrement
                (("working", None), ["respawn id-a"]),  # Claude Code le relance peut-être : un message le dédoublerait
                (("working", "busy"), []), (("done", "idle"), [])):
            shutil.rmtree(os.path.join(self.coord, "children", "a"), ignore_errors=True)
            self.children(a=(state, status, *marks))
            self.assertEqual(self.resume("a")[0], want, (state, status, marks))

    def test_a_refused_message_is_said_and_not_counted(self):
        self.children(a=("stopped", None), b=("stopped", None))
        self.put("bin/refuse", "")
        did, r = self.resume("--all")
        self.assertEqual(len(did), 2)
        self.assertIn("relaunch of a failed", r.stderr)
        self.assertIn("relaunch of b failed", r.stderr)
        spec = importlib.util.spec_from_file_location("accounts_relance", os.path.join(ROOT, "accounts.py"))
        accounts = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(accounts)
        said, state = [], {"paused": [], "relaunched": {}}
        self.assertEqual(accounts.run(["sh", "-c", "echo resuming a; sleep 5"], timeout=0.5, partial=True)[:2], (124, "resuming a\n"))
        self.assertEqual(accounts.run(["sh", "-c", "echo resuming a; sleep 5"], timeout=0.5)[:2], (124, ""))
        kinds = []
        for code, err, want, told in ((0, r.stderr, {}, "2 "), (0, r.stderr.splitlines()[0], {"p": 1}, "1 "), (0, "", {"p": 2}, ""),
                                      (124, "", {"p": 2}, "pas fini à temps")):
            state["relaunched"].clear()
            with mock.patch.object(accounts, "projects", lambda: [{"name": "p", "root": self.root, "coord": self.coord}]), \
                    mock.patch.object(accounts, "run", lambda *a, **k: (code, r.stdout, err)), \
                    mock.patch.object(accounts, "event", lambda coord, text, kind: (said.append(text), kinds.append(kind))):
                accounts.resume_projects(state, lambda text: None, "2")
            self.assertEqual(state["relaunched"], want)
            self.assertEqual(("pu être relancé" in said[-1], told in said[-1].split(";")[1]), (bool(err), True), said[-1])
        self.assertEqual(kinds, ["resume_incomplete"] * 2 + ["account_switched", "resume_incomplete"])
        self.assertTrue(F.events_urgent([{"t": "2026-01-01T00:00:00", "child": "-", "event": "resume_incomplete", "detail": ""}],
                                        self.root, None, time.time()))  # il réveille le coordinateur

    def test_a_child_resumed_meanwhile_is_left_alone(self):
        self.children(a=("stopped", None), b=("stopped", None))
        self.meanwhile("now('b', 'working', 'busy', 4)")  # pendant que a est relancé, toi ou le front relancez b
        self.assertEqual(self.resume("--all")[0], ["--resume sid-a --bg <message>"])
        self.assertEqual(len(self.sessions()), 2)

    def test_what_you_do_meanwhile_counts(self):
        self.children(a=("stopped", None), b=("failed", "idle"), c=("stopped", None))
        self.meanwhile("mark('b', 'STOPPED')")
        self.assertEqual(self.resume("--all")[0], ["--resume sid-a --bg <message>", "--resume sid-c --bg <message>"])
        self.children(a=("stopped", None), b=("stopped", None), c=("stopped", None))
        self.meanwhile("open(%r, 'w').close()" % os.path.join(self.coord, "PAUSED"))
        did, r = self.resume("--all")
        self.assertEqual(did, ["--resume sid-a --bg <message>"])
        self.assertIn("The project has just been paused", r.stdout)
        self.assertEqual(r.stderr, "")  # accounts.py y lirait que tout le projet était en pause

    def test_a_lost_reading_neither_skips_nor_miscounts(self):
        self.children(a=("stopped", None), b=("stopped", None))
        for lost, did, failed in (("3", "ab", 0), ("3 4", "b", 1)):  # 1 : le compteur part de là ; 2 : la liste du début
            self.children(a=("stopped", None), b=("stopped", None))
            self.put("bin/reads", "1")
            self.put("bin/lost", lost)
            got, r = self.resume("--all")
            self.assertEqual(got, ["--resume sid-%s --bg <message>" % n for n in did])
            self.assertEqual((r.stdout.count("resuming "), r.stderr.count("failed")), (2, failed))

    def test_no_message_while_the_process_lives(self):
        alive = subprocess.Popen(["sleep", "60"])
        self.addCleanup(alive.wait)
        self.addCleanup(alive.kill)
        self.children(a=("failed", "idle"))
        rows = self.sessions()
        rows[0]["pid"] = alive.pid
        self.put("bin/sessions.json", json.dumps(rows))
        did, r = self.resume("--all")
        self.assertEqual(did, ["stop id-a"])  # il ferait naître une copie
        self.assertIn("relaunch of a failed", r.stderr)

    def test_no_second_message_is_asked_for(self):
        self.put("bin/slow", "")  # la session vient de repartir, la liste la dit encore au repos
        self.children(a=("stopped", None))
        r = self.resume("--all")[1]
        self.assertIn("- a: the message that puts it back to work has gone out", r.stdout)
        self.assertNotIn("send it the resume message", r.stdout)
        self.children(a=("done", None, "DONE"))
        self.assertIn("- a: finished, reachable by message", self.resume("a")[1].stdout)

    def test_your_stop_mark_falls_with_the_message(self):
        self.real_relaunch()
        for mode in ("auto", "acceptEdits"):  # dans la même session, ou dans une copie
            self.children(a=("stopped", None, "STOPPED"))
            self.put("coord/children/a/MODE", mode + "\n")
            self.resume("a")
            self.assertFalse(self.marked("a"), mode)
            self.children(a=("stopped", None, "STOPPED"))
            self.put("coord/children/a/MODE", mode + "\n")
            self.meanwhile("mark('a', 'STOPPED')")  # tu l'arrêtes de nouveau pendant l'envoi
            self.resume("a")
            self.assertTrue(self.marked("a"), mode)
            self.put("bin/refuse", "")  # rien n'est parti : ton arrêt tient toujours
            self.children(a=("stopped", None, "STOPPED"))
            self.put("coord/children/a/MODE", mode + "\n")
            self.resume("a")
            self.assertTrue(self.marked("a"), mode)
            self.assertFalse(self.marked("a", "STOPPED.old"), mode)
            os.remove(os.path.join(self.bin, "refuse"))

    def test_a_mode_change_relaunches_everyone_but_yours(self):
        self.put("projet/coord/relaunch-child.sh", '#!/bin/bash\ncat >> \'%s/stdin.log\'\nprintf "copie %%s\\n" "$*" >> \'%s/calls.log\'\n'
                 % (self.bin, self.bin), 0o755)
        self.children(a=("blocked", "idle"), b=("stopped", None), c=("failed", None), d=("stopped", None, "STOPPED"),
                      e=("stopped", None, "WAIT"), f=("stopped", None), g=("failed", None, "STOPPED"))
        for log in ("calls.log", "stdin.log"):
            self.put("bin/" + log, "")
        r = subprocess.run(["bash", "coord/set-mode.sh", "acceptEdits"], cwd=self.root, env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(os.path.join(self.bin, "calls.log"), encoding="utf-8") as f:
            self.assertEqual(f.read().split("\n")[:-1], ["copie " + n for n in "abcf"])
        with open(os.path.join(self.bin, "stdin.log"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "")
        for name in "deg":
            self.assertIn("- %s: stopped, it will take mode acceptEdits when resumed" % name, r.stdout)

    def test_a_mode_change_looks_again_before_each_child(self):
        self.real_relaunch()
        kids = {n: ("blocked", "idle") for n in "abcd"}
        self.children(**kids)
        # Pendant la copie de a, tu réponds à b, tu arrêtes c, et d finit sa tâche.
        self.meanwhile("now('b', 'working', 'busy', 4); now('c', 'stopped', None, None); mark('c', 'STOPPED'); now('d', 'done', 'idle', 5)")
        did, out = self.set_mode()
        self.assertEqual(did, ["stop id-a", "--resume sid-a", "stop id-d"])
        self.assertIn("- b: working, it keeps its mode", out)
        self.assertIn("- c: stopped, it will take mode acceptEdits when resumed", out)
        self.assertIn("- d: finished, asleep", out)
        self.assertTrue(self.marked("c"))
        self.assertIn("1 child(ren) relaunched", out)

    def test_changed_mode_goes_through_a_copy(self):
        self.children(a=("stopped", None))
        self.put("coord/children/a/MODE", "acceptEdits\n")
        self.assertEqual(self.resume("--all")[0], ["copie a"])
        self.put("coord/children/a/PAUSED", "")  # en pause : réveillé par son nom, il ne se remet pas au travail
        self.assertIn("Do nothing for now", self.resume("a")[0][0])

    def test_paused_children_still_wait_for_their_own_message(self):
        self.children(a=("stopped", None, "PAUSED"))
        did, r = self.resume("--paused")
        self.assertEqual(did, ["respawn id-a"])
        self.assertIn("To resume with a message: a", r.stdout)
        self.children(a=("stopped", None, "PAUSED", "STOPPED"), b=("stopped", None, "PAUSED"))
        did, r = self.resume("--paused")  # a : tu l'as arrêté depuis
        self.assertEqual(did, ["respawn id-b"])
        self.assertIn("- a: stopped from the front, not to be resumed unless asked", r.stdout)

    def test_the_coordinator_knows_the_stop_is_yours(self):
        self.children(a=("working", "busy"), b=("working", "busy"))
        self.one_pass()
        self.children(a=("stopped", None, "STOPPED"), b=("stopped", None))
        self.one_pass()
        yours = "stopped from the front: not to be resumed unless asked"
        self.assertEqual({c: d for c, ev, d in self.events() if ev == "stopped"}, {"a": yours, "b": ""})
        self.children(b=("failed", "idle"))
        self.assertEqual(self.one_pass()["b"]["group"], "En attente de toi")
        self.children(b=("failed", None, "STOPPED"))  # tu l'arrêtes : elle reste « en échec », mais c'est ton arrêt
        for _again in range(2):
            self.assertEqual(self.one_pass()["b"]["group"], "Arrêté")
        self.assertEqual([(ev, d) for c, ev, d in self.events() if c == "b"], [("stopped", ""), ("failed", ""), ("stopped", yours)])

    def test_your_stop_wins_over_the_pr_it_was_waiting_for(self):
        for mark, group, events in (((), "Attend une autre PR", {"waiting", "waits_merged"}), (("STOPPED",), "Arrêté", {"stopped", "waits_merged"})):
            shutil.rmtree(self.coord)
            os.makedirs(os.path.join(self.coord, "children"))
            for pr, kid in (("OPEN", ("working", "busy", "WAIT")), ("OPEN", ("stopped", None, "WAIT", *mark)), ("MERGED", ("stopped", None, "WAIT", *mark))):
                self.put("bin/gh", "#!/bin/bash\necho '%s'\n" % json.dumps({"state": pr, "number": 1}), 0o755)
                self.children(a=kid)
                seen = self.one_pass()["a"]
            self.assertEqual(seen["group"], group)
            told = {ev: d for _c, ev, d in self.events()}
            self.assertEqual(set(told), events)
            self.assertEqual("stopped from the front" in told["waits_merged"], bool(mark))
            self.assertEqual("can resume" in told["waits_merged"], not mark)

    def test_the_mark_falls_once_the_child_is_back(self):
        mark = os.path.join(self.coord, "children", "a", "STOPPED")
        for state, status, age, kept in (("stopped", None, 600, True), ("failed", None, 600, True), ("working", "busy", 5, True), ("working", "busy", 600, False)):
            self.children(a=(state, status, "STOPPED"))
            os.utime(mark, (time.time() - age,) * 2)
            r = subprocess.run(["python3", "coord/overview.py", self.root], cwd=self.root, env=self.env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(os.path.exists(mark), kept, (state, age))


class Front(unittest.TestCase):
    """Les boutons du front : un message dans la file de l'enfant, et une marque quand c'est toi qui l'arrêtes."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="helie-boutons-")
        self.addCleanup(shutil.rmtree, self.tmp)
        self.root, self.coord = os.path.join(self.tmp, "r"), os.path.join(self.tmp, "c")
        for name in ("a", "b"):
            os.makedirs(os.path.join(self.coord, "children", name))
        self.session, self.ran = {}, []
        F._ACTED.clear()
        F._REVIVED.clear()
        for p in (mock.patch.object(F, "CLAUDE_HOME", os.path.join(self.tmp, "home")),
                  mock.patch.object(F, "find_session", lambda root, name, force=False, wait=True: self.session.get(name)),
                  mock.patch.object(F, "sessions", lambda *a, **k: []), mock.patch.object(F.time, "sleep", lambda s: None),
                  mock.patch.object(F, "project_mode", lambda root: "auto"),
                  mock.patch.object(F, "launch", lambda cmd, cwd: self.ran.append(cmd[1:])),
                  mock.patch.object(F, "run_script", lambda cmd, *a, **k: self.ran.append(cmd[1:]) or (0, "")),
                  mock.patch.object(F, "claude", lambda args, **k: self.ran.append(args) or (0, ""))):
            p.start()
            self.addCleanup(p.stop)

    def kid(self, name, state, pid=None, status=None):
        self.session[name] = {"id": "id-" + name, "sessionId": "sid-" + name, "name": name, "kind": "background",
                              "state": state, "pid": pid, "status": status}

    def queued(self):
        return {who: [r["text"] for r in rows] for who, rows in F.outbox(self.coord).items()}

    def test_stopped_or_failed_gets_one_message(self):
        for state, pid, status in (("stopped", None, None), ("failed", None, None), ("failed", 1, "idle")):
            F.outbox_save(self.coord, {})
            self.kid("a", state, pid, status)
            for _press in range(2):
                self.assertEqual(F.resume_child(self.root, self.coord, "a")[0], True)
            self.assertEqual((self.queued(), self.ran), ({"a": [F._(F.TASK_TEXT)]}, []))

    def test_the_others_are_only_reopened(self):
        script = [os.path.join(self.root, "coord", "resume-child.sh"), "a"]
        for state in ("done", "working", "blocked"):
            self.kid("a", state)
            F.resume_child(self.root, self.coord, "a")
        self.kid("a", "stopped")
        open(os.path.join(self.coord, "children", "a", "DONE"), "w").close()
        F.resume_child(self.root, self.coord, "a")
        self.assertEqual((self.queued(), self.ran), ({}, [script] * 4))

    def test_nothing_blindly_nor_in_the_old_mode(self):
        with mock.patch.dict(F._SESS, {"lost": 1.0}):
            self.assertFalse(F.resume_child(self.root, self.coord, "a")[0])
        self.kid("a", "stopped")
        with open(os.path.join(self.coord, "children", "a", "MODE"), "w", encoding="utf-8") as f:
            f.write("acceptEdits\n")
        self.assertTrue(F.resume_child(self.root, self.coord, "a")[0])
        self.assertEqual((self.queued(), self.ran), ({}, [[os.path.join(self.root, "coord", "relaunch-child.sh"), "a"]]))

    def test_the_button_for_all_writes_to_each(self):
        self.kid("a", "stopped")
        self.kid("b", "stopped")
        data = {"children": [{"name": n, "group": "Arrêté"} for n in ("a", "b")]}
        self.assertEqual(F.relaunch_children("p", self.root, self.coord, data), (["a", "b"], []))
        self.assertEqual(self.queued(), {n: [F._(F.TASK_TEXT)] for n in ("a", "b")})
        F.outbox_save(self.coord, {})  # partis ; la page d'un autre appareil montre encore le bouton
        self.assertEqual(F.relaunch_children("p", self.root, self.coord, data), (["a", "b"], []))
        self.assertEqual((self.queued(), self.ran), ({}, []))

    def test_the_button_for_all_skips_those_already_back(self):
        self.kid("a", "working", 1, "busy")
        self.kid("b", "stopped")
        data = {"children": [{"name": n, "group": "Arrêté"} for n in ("a", "b")]}
        self.assertEqual(F.relaunch_children("p", self.root, self.coord, data)[0], ["a", "b"])
        self.assertEqual((list(self.queued()), self.ran), (["b"], []))  # ni script ni attente pour a

    def test_one_copy_at_a_time(self):
        with open(os.path.join(self.coord, "children", "a", "MODE"), "w", encoding="utf-8") as f:
            f.write("acceptEdits\n")
        self.kid("a", "stopped")
        inside = []

        def script(cmd, *a, **k):
            self.ran.append(cmd[1:])
            inside.append(F.resume_child(self.root, self.coord, "a"))  # un second appui pendant la première copie
            return 0, ""
        with mock.patch.object(F, "run_script", script):
            F.resume_child(self.root, self.coord, "a")
        self.assertEqual((len(self.ran), inside), (1, [(True, "")]))

    def deliver(self, session):
        """Un passage de la remise, cette session étant dans la liste ; renvoie les messages partis."""
        sent = []
        with mock.patch.object(F, "projects", lambda: [("p", self.coord)]), mock.patch.object(F, "project_roots", lambda: {"p": self.root}), \
                mock.patch.object(F, "find_session", lambda *a, **k: session), mock.patch.object(F, "thread_items", lambda path: ([], "0")), \
                mock.patch.object(F, "deliver", lambda root, s, text, stuck=False: sent.append(text()) or (True, "")):
            F.deliver_pending()
        return sent

    def test_the_message_does_not_outlive_its_reason(self):
        self.kid("a", "stopped")
        gone = dict(self.session["a"])
        for now, kept in ((dict(gone, state="working", pid=1, status="busy"), 0), (dict(gone, state="blocked", pid=1, status="idle"), 0),
                          (dict(gone, state="done"), 0)):
            F.outbox_save(self.coord, {})
            F.resume_child(self.root, self.coord, "a")
            F.box_add(self.coord, "a", "et le tien")
            self.deliver(now)
            self.assertNotIn(F._(F.TASK_TEXT), [r["text"] for r in F.outbox(self.coord)["a"]], now)
        F.outbox_save(self.coord, {})
        F.resume_child(self.root, self.coord, "a")
        mark = os.path.join(self.coord, "children", "a", "STOPPED")
        open(mark, "w").close()
        self.assertEqual(self.deliver(gone), [F._(F.TASK_TEXT)])
        self.assertFalse(os.path.exists(mark))  # relancé : l'arrêt n'est plus le tien
        F.outbox_save(self.coord, {})
        F.resume_child(self.root, self.coord, "a")
        self.kid("a", "working", 1, "busy")
        F.stop_by_hand(self.root, self.coord, "a")
        self.assertEqual(self.queued(), {})

    def test_neither_an_unreadable_list_nor_a_reviving_session(self):
        F.box_add(self.coord, "a", "bonjour")
        now = [time.time()]
        with mock.patch.object(F.time, "time", lambda: now[0]):
            with mock.patch.dict(F._SESS, {"lost": now[0] - 5}):
                self.assertEqual(self.deliver(None), [])
            self.assertEqual(F.outbox(self.coord)["a"][0]["state"], "queued")
            self.kid("a", "working")  # morte en plein travail : Claude Code la relance
            self.assertEqual(self.deliver(self.session["a"]), [])
            now[0] += 31  # elle ne revient pas : le message la réveille
            self.assertEqual(self.deliver(self.session["a"]), ["bonjour"])
        F.outbox_save(self.coord, {})
        F.box_add(self.coord, "a", "bonjour")
        self.deliver(None)
        self.assertEqual(F.outbox(self.coord)["a"][0]["state"], "failed")  # vraiment disparue

    def test_a_pause_holds_the_message(self):
        self.kid("a", "stopped")
        F.resume_child(self.root, self.coord, "a")
        open(os.path.join(self.coord, "PAUSED"), "w").close()
        with mock.patch.object(F, "deliver", mock.Mock(side_effect=AssertionError("remis en pause"))):
            F.deliver_batch(self.coord, self.root, "a", self.session["a"])
        self.assertEqual(len(self.queued()["a"]), 1)

    def test_your_own_stop_leaves_a_mark(self):
        mark = os.path.join(self.coord, "children", "a", "STOPPED")
        self.kid("a", "stopped")  # plus de processus : rien à arrêter
        F.resume_child(self.root, self.coord, "a")
        self.assertFalse(F.stop_by_hand(self.root, self.coord, "a")[0])
        self.assertTrue(os.path.exists(mark))  # tu ne veux pas qu'il reparte : une page en retard, un second appui
        self.assertEqual(self.queued(), {})
        F.clear_stopped(self.coord, "a")
        self.kid("a", "working", 1, "busy")
        with mock.patch.object(F, "claude", lambda args, **k: (1, "refus")):
            self.assertFalse(F.stop_by_hand(self.root, self.coord, "a")[0])
            self.assertFalse(os.path.exists(mark))  # l'arrêt a raté, il travaille encore
        self.assertTrue(F.stop_by_hand(self.root, self.coord, "a")[0])
        self.assertTrue(os.path.exists(mark))

    def test_stopping_a_paused_child_cancels_its_resume(self):
        self.kid("a", "working", 1, "busy")
        kid = os.path.join(self.coord, "children", "a")
        open(os.path.join(kid, "PAUSED"), "w").close()
        self.assertTrue(F.resume_paused(self.root, self.coord, "a")[0])
        self.assertEqual(self.queued(), {"a": [F._(F.RESUME_TEXT)]})
        self.deliver(self.session["a"])
        self.assertEqual(len(self.queued()["a"]), 1)  # il attend la fin de son tour
        F.stop_by_hand(self.root, self.coord, "a")
        self.assertEqual((self.queued(), sorted(os.listdir(kid))), ({}, ["PAUSED", "STOPPED"]))

    def test_a_stop_during_the_delivery_stays(self):
        mark = os.path.join(self.coord, "children", "a", "STOPPED")
        self.kid("a", "done", 1, "idle")
        F.box_add(self.coord, "a", "bonjour")

        def deliver(root, s, text, stuck=False):
            text()
            F.stop_by_hand(self.root, self.coord, "a")
            os.utime(mark, (time.time() + 1,) * 2)
            return True, ""
        with mock.patch.object(F, "deliver", deliver):
            F.deliver_batch(self.coord, self.root, "a", self.session["a"])
        self.assertTrue(os.path.exists(mark))

    def test_a_second_crash_is_waited_for_too(self):
        now = [1000.0]
        self.kid("a", "working")
        with mock.patch.object(F.time, "time", lambda: now[0]):
            seen = []
            for at in (0, 5, 31, 7200, 7205):
                now[0] = 1000.0 + at
                if at == 31:  # on repasse toutes les cinq secondes
                    F._REVIVED["sid-a"] = (1000.0, 1026.0)
                seen.append(F.being_revived(self.session["a"]))
        self.assertEqual(seen, [True, True, False, True, True])

    def test_a_child_shows_the_button_until_it_is_on_its_way(self):
        data = {"children": [{"name": "a", "group": "En attente de toi", "state": "failed"}]}

        def why():
            with mock.patch.object(F, "with_relay", lambda slug, d: data), mock.patch.object(F, "asks_of", lambda slug: {}), \
                    mock.patch.object(F, "thread_reader", lambda path: (None, "0")):
                return F.chat_view("p", self.root, self.coord, "a")["why"]
        self.kid("a", "failed", 1, "idle")  # une erreur de l'API : sa session est restée ouverte
        self.assertIn('value="relancer"', F.ui.reason_block("p", "a", why(), False, "T"))
        F.resume_child(self.root, self.coord, "a")
        self.assertIsNone(why())
        F.outbox_save(self.coord, {})
        self.kid("a", "working", 1, "busy")
        self.assertIsNone(why())
        data["children"][0].update(relayBack=True, relayWhy="Postgres ou SQLite ?", relay="failed")
        self.assertIn("Postgres", why()["text"])  # sa question reste, sans le bouton
        self.assertNotIn("relancer", F.ui.reason_block("p", "a", why(), False, "T"))
        self.kid("a", "failed", 1, "idle")
        both = F.ui.reason_block("p", "a", why(), False, "T")
        self.assertIn('value="relancer"', both)
        self.assertIn("/p/p/coordinateur", both)
        open(os.path.join(self.coord, "PAUSED"), "w").close()
        self.assertNotIn("relancer", F.ui.reason_block("p", "a", why(), True, "T"))  # il serait refusé
        os.remove(os.path.join(self.coord, "PAUSED"))
        data["children"] = [{"name": "a", "group": "Arrêté", "state": "stopped"}]
        self.kid("a", "stopped")
        self.assertIn("relancer", F.ui.reason_block("p", "a", why(), True, "T"))
        self.kid("a", "working", 1, "busy")
        self.assertIsNone(why())


if __name__ == "__main__":
    unittest.main()
