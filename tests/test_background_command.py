"""Écrire à une session dont le tour est fini mais qui a laissé tourner une commande : python3 -m unittest discover tests
(non installés).

« claude agents » la dit « busy » tant que la commande tourne, son propre fichier « shell ». Mesuré sur Claude Code
2.1.358 : la commande survit à l'arrêt de la session, qui la retrouve en reprenant et apprend sa fin ; un agent et une
surveillance (Monitor) sont coupés, et le fichier dit alors « busy ». Aucun appel au vrai claude."""
import importlib.util
import json
import os
import shutil
import tempfile
import time
import unittest
from unittest import mock

os.environ["HELIE_LANG"] = "fr"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ["HELIE_DATA"] = tempfile.mkdtemp(prefix="helie-fond-")  # avant l'import : front.py y range ses fichiers
_spec = importlib.util.spec_from_file_location("front_fond", os.path.join(ROOT, "front.py"))
F = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(F)

LEAD = "coordinateur"
PID = 4242
WAITING = "Son tour est fini : il attend une commande qu'il a laissée tourner. Ton message lui parvient tout de suite."


class Case(unittest.TestCase):
    """Un projet, un coordinateur et un enfant « a », dont Claude Code tient les fichiers dans un dossier jetable."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="helie-fond-"))
        self.addCleanup(shutil.rmtree, self.tmp)
        self.root, self.coord, self.home = (os.path.join(self.tmp, n) for n in ("projet", "coord", "claude"))
        for d in (os.path.join(self.root, "coord"), os.path.join(self.coord, "children", "a"),
                  os.path.join(self.home, "sessions"), os.path.join(self.home, "jobs", "0a1b2c3d"), os.path.join(self.home, "projects", "p")):
            os.makedirs(d)
        self.session = {"id": "0a1b2c3d", "sessionId": "sid", "name": LEAD, "kind": "background", "cwd": self.root,
                        "state": "working", "pid": PID, "status": "busy"}
        self.ran = []
        F._RESUMED.clear()
        F._EVENT_SENT.clear()
        F._CONV.clear()
        for p in (mock.patch.object(F, "CLAUDE_HOME", self.home),
                  mock.patch.object(F, "projects", lambda: [("p", self.coord)]),
                  mock.patch.object(F, "project_roots", lambda: {"p": self.root}),
                  mock.patch.object(F, "sessions", lambda *a, **k: [self.session]),
                  mock.patch.object(F, "find_session", lambda *a, **k: self.session),
                  mock.patch.object(F, "coordinator_session", lambda *a, **k: self.session),
                  mock.patch.object(F, "asks_of", lambda slug: {}),
                  mock.patch.object(F.time, "sleep", lambda s: None),
                  mock.patch.object(F.os, "kill", mock.Mock(side_effect=ProcessLookupError)),
                  mock.patch.object(F, "run_script", lambda cmd, *a, **k: self.ran.append(["script"] + cmd[1:]) or (0, "")),
                  mock.patch.object(F, "claude", lambda args, **k: self.ran.append(args) or (0, ""))):
            p.start()
            self.addCleanup(p.stop)
        self.says("shell")

    def write(self, value, *path):
        with open(os.path.join(self.home, *path), "w", encoding="utf-8") as f:
            json.dump(value, f)

    def says(self, status, kinds=("local_bash",), session="sid"):
        """Ce que Claude Code écrit de cette session : son état, et le genre de ce qui tourne en fond."""
        self.write({"pid": PID, "sessionId": session, "status": status}, "sessions", "%d.json" % PID)
        self.write({"sessionId": "sid", "state": "working", "tempo": "idle",
                    "inFlight": {"tasks": len(kinds), "queued": 0, "kinds": list(kinds)}}, "jobs", "0a1b2c3d", "state.json")

    def states(self, who=LEAD):
        return [r["state"] for r in F.outbox(self.coord).get(who) or []]


class TestWhatItIsDoing(Case):
    def test_only_a_background_command_leaves_it_available(self):
        self.assertEqual(F.activity_of(self.session), "idle")
        for status, kinds in (("busy", []), ("busy", ["local_agent"]), ("busy", ["monitor"]),
                              ("shell", ["local_bash", "monitor"]), ("shell", ["local_agent"])):
            self.says(status, kinds)
            self.assertEqual(F.activity_of(self.session), "busy", (status, kinds))

    def test_in_doubt_it_is_working(self):
        self.says("shell", session="une autre")  # un numéro de processus repris par une autre session
        self.assertEqual(F.activity_of(self.session), "busy")
        os.remove(os.path.join(self.home, "sessions", "%d.json" % PID))
        self.assertEqual(F.activity_of(self.session), "busy")
        with open(os.path.join(self.home, "sessions", "%d.json" % PID), "w", encoding="utf-8") as f:
            f.write("{")  # en cours d'écriture
        self.assertEqual(F.activity_of(self.session), "busy")
        self.says("shell")
        job = os.path.join(self.home, "jobs", "0a1b2c3d", "state.json")
        for text in ("{", "[]", '{"sessionId": "sid"}', '{"sessionId": "sid", "inFlight": {"tasks": 1}}', None):
            if text is None:
                os.remove(job)
            else:
                with open(job, "w", encoding="utf-8") as f:
                    f.write(text)
            self.assertEqual(F.activity_of(self.session), "busy", text)  # une surveillance y tourne peut-être

    def test_the_other_states_do_not_change(self):
        for change, act in (({"state": "blocked"}, "blocked"), ({"kind": "interactive"}, "terminal"),
                            ({"status": "idle"}, "idle"), ({"status": None, "pid": None}, "asleep")):
            self.assertEqual(F.activity_of(dict(self.session, **change)), act)
        self.assertEqual(F.activity_of(None), "none")

    def test_it_is_neither_relaunched_nor_deleted_meanwhile(self):
        self.assertTrue(F.coordinator_state(self.root, self.coord)["busy"])  # sa copie n'aurait plus la commande
        self.assertFalse(F.delete_child(self.root, self.coord, "a")[0])
        self.assertEqual(self.ran, [])


class TestDelivery(Case):
    def send(self, who, text):
        ok, why, _sid = F.post_message(self.root, self.coord, who, text)
        self.assertTrue(ok)
        return why

    def test_your_message_does_not_wait_for_the_command(self):
        for who in (LEAD, "a"):
            self.ran.clear()
            F._RESUMED.clear()
            self.assertEqual(self.send(who, "bonjour"), "Message en route.")
            F.deliver_pending()
            self.assertEqual(self.ran, [["stop", "0a1b2c3d"], ["--resume", "sid", "--bg", "bonjour"]])
            self.assertEqual(self.states(who), ["sent"])

    def test_it_waits_for_a_turn_an_agent_or_a_monitor(self):
        for status, kinds in (("busy", []), ("busy", ["local_agent", "local_bash"]), ("shell", ["monitor"])):
            self.says(status, kinds)
            F.outbox_save(self.coord, {})
            self.send(LEAD, "bonjour")
            F.deliver_pending()
            self.assertEqual((self.ran, self.states()), ([], ["queued"]), (status, kinds))
        self.says("shell")  # le tour finit, la commande tourne encore
        F.deliver_pending()
        self.assertEqual(self.states(), ["sent"])

    def test_a_turn_that_has_just_begun_is_not_cut(self):
        F.box_add(self.coord, LEAD, "bonjour")
        real = F.stalled_child

        def meanwhile(coord, who):  # la liste est lue, un enfant lui écrit : son tour commence
            self.says("busy", [])
            return real(coord, who)
        with mock.patch.object(F, "stalled_child", meanwhile):
            F.deliver_batch(self.coord, self.root, LEAD, dict(self.session))
        self.assertEqual((self.ran, self.states()), ([], ["queued"]))
        self.says("shell")
        F.deliver_pending()
        self.assertEqual(self.states(), ["sent"])

    def test_a_stuck_child_and_a_question_still_get_theirs(self):
        self.says("busy", [])
        with open(os.path.join(self.coord, "overview.json"), "w", encoding="utf-8") as f:
            json.dump({"children": [{"name": "a", "stalledFor": 60}]}, f)
        F.box_add(self.coord, "a", "tu es figé ?")
        F.deliver_pending()
        self.assertEqual(self.states("a"), ["sent"])
        F._RESUMED.clear()
        self.session["state"] = "blocked"
        F.box_add(self.coord, LEAD, "oui")
        F.deliver_pending()
        self.assertEqual(self.states(), ["sent"])

    def test_a_child_back_at_work_is_not_told_to_resume(self):
        wake = F._(F.TASK_TEXT)
        F.box_add(self.coord, "a", wake)
        F.deliver_pending()
        self.assertEqual((self.ran, self.states("a")), ([], []))
        self.session["state"] = "failed"  # arrêté sur une erreur, sa commande tourne encore : lui doit repartir
        F.box_add(self.coord, "a", wake)
        F.deliver_pending()
        self.assertEqual(self.states("a"), ["sent"])


class TestEvents(Case):
    def log(self, *rows):
        with open(os.path.join(self.coord, "events.log"), "w", encoding="utf-8") as f:
            for name, event in rows:
                f.write(json.dumps({"t": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - 900)),
                                    "child": name, "event": event, "detail": ""}) + "\n")

    def test_the_notices_go_out_all_together(self):
        self.log(("a", "failed"), ("b", "failed"), ("c", "done"))
        self.says("busy", [])
        self.assertEqual(F.events_pass("p", self.root, self.coord), "coordinateur occupé ou absent")
        self.says("shell")
        self.assertEqual(F.events_pass("p", self.root, self.coord), "remis")
        self.assertEqual([a[0] for a in self.ran], ["stop", "--resume"])
        self.assertEqual([n in self.ran[1][3] for n in ('"a"', '"b"', '"c"')], [True] * 3)
        self.assertEqual(F.events_pass("p", self.root, self.coord), "rien")


class TestThread(Case):
    def test_the_page_says_what_it_waits_for(self):
        self.write({"type": "user", "timestamp": "2026-12-31T07:00:00.000Z", "message": {"role": "user", "content": "va"}},
                   "projects", "p", "sid.jsonl")
        with mock.patch.object(F, "broke_down", lambda *a: False):
            F.box_add(self.coord, LEAD, "bonjour")
            view = F.chat_view("p", self.root, self.coord, LEAD)
            self.assertEqual((view["activity"], view["status"], view["pending"]), ("idle", WAITING, ""))
            self.assertEqual((view["work"]["kind"], view["work"]["verb"]), ("attend", "Attend sa tâche de fond"))
            self.says("busy", [])
            view = F.chat_view("p", self.root, self.coord, LEAD)
            self.assertEqual((view["activity"], view["status"]), ("busy", F.STATUS_TEXT["busy"]))
            self.assertEqual(view["pending"], "1 message en attente d'envoi.")


if __name__ == "__main__":
    unittest.main()
