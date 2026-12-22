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

CLAUDE = """#!/bin/bash
cd "$(dirname "$0")"
if [ "$1" = agents ]; then cat sessions.json; exit 0; fi
cat >> stdin.log
printf '%s\\n' "$*" >> calls.log
if [ "$1" = --resume ] && [ -e refuse ]; then exit 1; fi
"""


class Project(unittest.TestCase):
    """Un projet installé au plus court, avec un faux claude qui note ce qu'on lui demande."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="helie-enfants-"))
        self.addCleanup(shutil.rmtree, self.tmp)
        self.root, self.coord, self.bin = (os.path.join(self.tmp, n) for n in ("projet", "coord", "bin"))
        for d in (os.path.join(self.root, "coord"), os.path.join(self.coord, "children"), self.bin, os.path.join(self.tmp, "home")):
            os.makedirs(d)
        for name in ("resume-child.sh", "child-sessions.py", "overview.py"):
            shutil.copy(os.path.join(ROOT, "templates", "coord", name), os.path.join(self.root, "coord", name))
        shutil.copy(os.path.join(ROOT, "i18n.sh"), os.path.join(self.root, "coord", "i18n.sh"))
        self.put("projet/coord/config.env", "COORD_DIR='%s'\nCHILD_PERMISSION_MODE='auto'\n" % self.coord)
        self.put("projet/coord/relaunch-child.sh", '#!/bin/bash\nprintf "copie %%s\\n" "$*" >> \'%s/calls.log\'\n' % self.bin, 0o755)
        self.put("bin/claude", CLAUDE, 0o755)
        self.put("bin/sleep", "#!/bin/bash\nexit 0\n", 0o755)
        self.put("bin/gh", "#!/bin/bash\nexit 1\n", 0o755)
        self.env = dict(os.environ, HOME=os.path.join(self.tmp, "home"), HELIE_LANG="en",
                        PATH=self.bin + os.pathsep + os.environ["PATH"])

    def put(self, path, text, mode=0o644):
        path = os.path.join(self.tmp, path)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(path, mode)

    def children(self, **kids):
        """nom=(état, activité, *marques) : ses sessions et ses fichiers de suivi."""
        rows = []
        for n, (name, (state, status, *marks)) in enumerate(sorted(kids.items())):
            os.makedirs(os.path.join(self.coord, "children", name), exist_ok=True)
            for mark in marks:
                self.put("coord/children/%s/%s" % (name, mark), "https://github.com/a/b/pull/1\n" if mark == "WAIT" else "")
            rows.append({"id": "id-" + name, "sessionId": "sid-" + name, "name": name, "kind": "background", "cwd": self.root,
                         "startedAt": n, "state": state, "status": status, "pid": 1 if status else None})
        self.put("bin/sessions.json", json.dumps(rows))

    def resume(self, *args):
        for log in ("calls.log", "stdin.log"):
            self.put("bin/" + log, "")
        r = subprocess.run(["bash", "coord/resume-child.sh", *args], cwd=self.root, env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(os.path.join(self.bin, "stdin.log"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "")  # la liste des enfants à relancer n'est pas pour claude
        with open(os.path.join(self.bin, "calls.log"), encoding="utf-8") as f:
            return f.read().replace(F.TASK_TEXT, "<message>").splitlines(), r

    def test_all_puts_the_stopped_children_back_to_work(self):
        self.children(a=("stopped", None), b=("failed", None), c=("failed", "idle"), d=("stopped", None, "DONE"),
                      e=("stopped", None, "PAUSED"), f=("stopped", None, "STOPPED"), g=("stopped", None, "WAIT"),
                      h=("failed", None, "WAIT", "STOPPED"), i=("working", None), j=("working", "busy"), k=("done", None),
                      l=("blocked", "idle"))
        did, r = self.resume("--all")
        self.assertEqual(did, ["--resume sid-a --bg <message>", "--resume sid-b --bg <message>",
                               "stop id-c", "--resume sid-c --bg <message>",  # encore ouverte : arrêtée d'abord
                               "--resume sid-h --bg <message>"])  # en échec : ce n'est ni ton arrêt ni l'attente d'une PR
        self.assertEqual(r.stdout.count("resuming "), 4)
        self.assertIn("- f: stopped from the front, not to be resumed unless asked", r.stdout)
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

    def test_a_refused_message_is_said(self):
        self.children(a=("stopped", None), b=("stopped", None))
        self.put("bin/refuse", "")
        did, r = self.resume("--all")
        self.assertEqual(len(did), 2)
        self.assertIn("relaunch of a failed", r.stderr)
        self.assertIn("relaunch of b failed", r.stderr)

    def test_changed_mode_goes_through_a_copy(self):
        self.children(a=("stopped", None))
        self.put("coord/children/a/MODE", "acceptEdits\n")
        self.assertEqual(self.resume("--all")[0], ["copie a"])

    def test_paused_children_still_wait_for_their_own_message(self):
        self.children(a=("stopped", None, "PAUSED"))
        did, r = self.resume("--paused")
        self.assertEqual(did, ["respawn id-a"])
        self.assertIn("To resume with a message: a", r.stdout)

    def test_the_mark_falls_once_the_child_is_back(self):
        mark = os.path.join(self.coord, "children", "a", "STOPPED")
        for state, status, age, kept in (("stopped", None, 600, True), ("working", "busy", 5, True), ("working", "busy", 600, False)):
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
        for p in (mock.patch.object(F, "find_session", lambda root, name, force=False, wait=True: self.session.get(name)),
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
        self.assertFalse(F.stop_by_hand(self.root, self.coord, "a")[0])
        self.assertFalse(os.path.exists(mark))
        self.kid("a", "working", 1, "busy")
        self.assertTrue(F.stop_by_hand(self.root, self.coord, "a")[0])
        self.assertTrue(os.path.exists(mark))

    def test_a_failed_child_shows_the_button_until_it_is_on_its_way(self):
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


if __name__ == "__main__":
    unittest.main()
