"""Tests de la bascule automatique de compte (autoswitch.py, accounts.py adopt, pages et bandeaux de front.py).

Jamais le vrai cswap : un faux (script Python dans un dossier temporaire) est passé par HELIE_CSWAP, et chaque test a son
propre HELIE_DATA. Les processus lancés (run, faux cswap) sont tués à la fin de chaque test."""
import html
import importlib.util
import io
import json
import os

os.environ["HELIE_LANG"] = "fr"  # ces tests lisent le français ; test_i18n vérifie l'anglais
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
_DATA = tempfile.mkdtemp(prefix="helie-auto-")
os.environ["HELIE_DATA"] = _DATA
os.environ.pop("HELIE_CSWAP", None)
for _old in ("ORBITE_DATA", "ORBITE_CSWAP"):  # l'ancien nom d'Helie, encore lu : rien ne doit venir du shell du développeur
    os.environ.pop(_old, None)
sys.path.insert(0, ROOT)
import autoswitch as auto  # noqa: E402
import ui  # noqa: E402
_spec = importlib.util.spec_from_file_location("front_auto", os.path.join(ROOT, "front.py"))
F = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(F)


def tearDownModule():
    shutil.rmtree(_DATA, ignore_errors=True)


FAKE = r'''#!%(python)s
import json, os, signal, sys, time
d = os.environ["FAKE_DIR"]
with open(os.path.join(d, "calls.log"), "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\n")
if sys.argv[1:2] == ["auto"]:
    with open(os.path.join(d, "times.log"), "a") as f:
        f.write("%%f\n" %% time.time())
args = sys.argv[1:]
settings_file = os.path.join(d, "settings.json")
def settings():
    try:
        return json.load(open(settings_file))
    except OSError:
        return {"autoswitch.threshold": 90.0, "autoswitch.strategy": "best"}
if args[:2] == ["auto", "--json"]:
    signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))
    try:
        events = json.load(open(os.path.join(d, "events.json")))
    except OSError:
        events = []
    for pause, ev in events:
        time.sleep(pause)
        print(ev if isinstance(ev, str) else json.dumps(ev), flush=True)
    if os.environ.get("FAKE_END") == "exit":
        print("boum", file=sys.stderr, flush=True)
        sys.exit(int(os.environ.get("FAKE_CODE", "3")))
    while True:
        time.sleep(0.1)
elif args[:3] == ["config", "list", "--json"]:
    print(json.dumps({"settings": [{"key": k, "value": v, "isSet": k != "autoswitch.threshold"} for k, v in settings().items()]}))
elif args[:2] == ["config", "set"]:
    if args[2] == "autoswitch.threshold" and not 40 <= float(args[3]) <= 99.9:
        print("hors bornes : %%s" %% args[3], file=sys.stderr)
        sys.exit(1)
    s = settings(); s[args[2]] = float(args[3]) if "hreshold" in args[2] else args[3]; json.dump(s, open(settings_file, "w"))
elif args[:2] == ["config", "unset"]:
    s = settings(); s.pop(args[2], None); json.dump(s, open(settings_file, "w"))
elif args[:2] == ["list", "--json"]:
    print(json.dumps({"activeAccountNumber": 1, "accounts": [
        {"number": 1, "email": "premier@exemple.com", "alias": "perso", "active": True},
        {"number": 2, "email": "second@exemple.com", "active": False},
        {"number": 3, "email": "troisieme@exemple.com", "alias": "travail", "active": False}]}))
'''


TRAP = "#!/bin/sh\necho \"$@\" >> \"%s\"\necho '{\"error\": \"piège\"}'\nexit 1\n"
FAKE_PKG = """
class P:
    def __init__(self, threshold, priority):
        self.threshold, self.priority = threshold, priority
class ClaudeAccountSwitcher:
    def account_policies(self):
        return {"1": P(None, 0), "2": P(80.0, 5), "3": P(97.75, 0)}
"""
_VENV = {}


def fake_python():
    """Un interpréteur (un venv) dont les paquets contiennent un faux claude_swap : c'est ce que cswap désigne par son
    shebang, et -I le laisse voir ses propres paquets."""
    if "python" not in _VENV:
        import venv
        home = os.path.join(_DATA, "venv")
        venv.create(home, with_pip=False, symlinks=True)
        site = subprocess.check_output([os.path.join(home, "bin", "python3"), "-c",
                                        "import sysconfig; print(sysconfig.get_path('purelib'))"]).decode().strip()
        pkg = os.path.join(site, "claude_swap")
        os.makedirs(pkg, exist_ok=True)
        open(os.path.join(pkg, "__init__.py"), "w").close()
        with open(os.path.join(pkg, "switcher.py"), "w") as f:
            f.write(FAKE_PKG)
        _VENV["python"] = os.path.join(home, "bin", "python3")
    return _VENV["python"]


def make_fake(tmp):
    """Un faux cswap dans tmp (shebang : l'interpréteur au faux claude_swap)."""
    cswap = os.path.join(tmp, "cswap")
    with open(cswap, "w") as f:
        f.write(FAKE % {"python": fake_python()})
    os.chmod(cswap, os.stat(cswap).st_mode | stat.S_IXUSR)
    return cswap


def make_trap(tmp):
    """Un cswap piège dans un dossier du PATH : il note ses appels. Il ne doit jamais être appelé."""
    folder = os.path.join(tmp, "trapbin")
    os.makedirs(folder, exist_ok=True)
    log = os.path.join(tmp, "trap.log")
    with open(os.path.join(folder, "cswap"), "w") as f:
        f.write(TRAP % log)
    os.chmod(os.path.join(folder, "cswap"), 0o755)
    return folder, log


def wait_for(cond, timeout=20.0):
    end = time.time() + timeout
    while time.time() < end:
        got = cond()
        if got:
            return got
        time.sleep(0.05)
    return None


def switch_event(dry=False, trigger="proactive"):
    return {"schemaVersion": 1, "event": "switch", "ts": "x", "trigger": trigger, "dryRun": dry, "warnings": [],
            "from": {"number": 1, "email": "premier@exemple.com"}, "to": {"number": 3, "email": "troisieme@exemple.com"}}


class Base(unittest.TestCase):
    """Un dossier de données, un faux cswap, et ce qu'il faut pour tuer ce qui a été lancé."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="helie-auto-t-")
        self.cswap = make_fake(self.tmp)
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        trap, self.trap_log = make_trap(self.tmp)
        self.procs = []
        self.orphans = []
        # HOME temporaire et un PATH qui ne contient qu'un cswap piège : même si le garde-fou cassait, le vrai cswap
        # ne serait jamais atteint.
        self.env = dict(os.environ, HELIE_DATA=self.tmp, HELIE_CSWAP=self.cswap, FAKE_DIR=self.tmp, HOME=self.home,
                        PATH=trap + ":/usr/bin:/bin")
        self.patches = [mock.patch.object(auto, name, os.path.join(self.tmp, fn)) for name, fn in (
            ("CONFIG", "autoswitch.json"), ("STATUS", "autoswitch-status.json"), ("HISTORY", "autoswitch.jsonl"),
            ("LOCKFILE", "autoswitch.lock"), ("LOG", "autoswitch.log"), ("RUNLOG", "autoswitch-run.log"))]
        self.patches += [mock.patch.object(auto, "FRONT", self.tmp), mock.patch.dict(os.environ, self.env)]
        for p in self.patches:
            p.start()
        auto._HIST["lines"] = None

    def tearDown(self):
        for p in self.procs:
            if p.poll() is None:
                p.kill()
            p.wait()
        for pid in self.orphans:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
        pid = auto.running()
        if pid:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
        status = auto.status()
        for key in ("cswapPid",):
            if status.get(key):
                try:
                    os.kill(status[key], signal.SIGKILL)
                except OSError:
                    pass
        for p in self.patches:
            p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def trapped(self):
        """Ce que le cswap piège a reçu : doit rester vide."""
        try:
            return open(self.trap_log).read()
        except OSError:
            return ""

    def events(self, events):
        with open(os.path.join(self.tmp, "events.json"), "w") as f:
            json.dump(events, f)

    def calls(self):
        try:
            return [json.loads(x) for x in open(os.path.join(self.tmp, "calls.log")).read().splitlines()]
        except OSError:
            return []

    def autos(self):
        return [c for c in self.calls() if c[:1] == ["auto"]]

    def run_proc(self, env=None):
        p = subprocess.Popen([sys.executable, "-X", "faulthandler", os.path.join(ROOT, "autoswitch.py"), "run", "--data",
                              os.path.realpath(self.tmp)],
                             env=env or self.env,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.procs.append(p)
        return p

    def start(self, events=(), end=None):
        self.events(list(events))
        if end:
            self.env["FAKE_END"] = end
            os.environ["FAKE_END"] = end
        auto.set_enabled(True)
        return self.run_proc()

    def stopped(self, p):
        p.send_signal(signal.SIGTERM)
        try:
            p.wait(20)
        except subprocess.TimeoutExpired:
            p.send_signal(signal.SIGABRT)  # faulthandler (voir run_proc) dit où chaque fil est bloqué
            self.fail("run ne s'est pas arrêté\n" + p.communicate(timeout=20)[1].decode("utf-8", "replace")[-3000:])


# La boucle de `run`, sans cswap : l'arrêt est demandé à la k-ième ligne exécutée par le fil principal, pour chaque k d'un
# tour. C'est ce que fait un signal, dont le gestionnaire s'exécute dans ce fil, entre deux instructions.
STOP_ANYWHERE = """
import faulthandler, sys
faulthandler.dump_traceback_later(60, exit=True)
sys.path.insert(0, sys.argv[1])
import autoswitch as a
a.RETRY_FIRST = a.RETRY_MAX = 0.001
a.enabled = lambda: True
a.append_history = lambda *x, **k: None
a.Runner.kill_orphan = a.Runner.watch_config = lambda self: None
a.Runner.set_status = lambda self, drop=(), **f: None

def stop_at(at):
    r, seen, turns = a.Runner(), [0], [0]
    def run_once():
        turns[0] += 1
        if turns[0] == 3:
            r.on_term()
        return 3, [], 0
    r.run_once = run_once
    def trace(frame, event, arg):
        seen[0] += 1
        if seen[0] == at:
            r.on_term()
        return trace
    sys.settrace(trace)
    r.loop()
    sys.settrace(None)
    return seen[0]

lines = stop_at(0)
for at in range(1, lines + 1):
    stop_at(at)
print("stopped", lines)
"""


class TestGuard(Base):
    def bare_env(self, **extra):
        env = {k: v for k, v in self.env.items() if k not in ("HELIE_CSWAP", "HELIE_DATA", "ORBITE_CSWAP", "ORBITE_DATA")}
        env.update(extra)
        return env

    def run_py(self, *args, env=None):
        return subprocess.run([sys.executable] + list(args), env=env, capture_output=True, timeout=30)

    def test_run_refuses_without_fake(self):
        auto.set_enabled(True)
        p = self.run_py(os.path.join(ROOT, "autoswitch.py"), "run", "--data", os.path.realpath(self.tmp), env=self.bare_env(HELIE_DATA=self.tmp))
        self.assertEqual(p.returncode, 2)
        self.assertTrue(p.stderr)
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.trapped(), "")

    def test_run_refuses_with_other_home(self):
        # ni HELIE_DATA ni HELIE_CSWAP, HOME changé : le dossier de données n'est pas celui du vrai front
        p = self.run_py(os.path.join(ROOT, "autoswitch.py"), "run", "--data", self.home, env=self.bare_env())
        self.assertEqual(p.returncode, 2)
        self.assertEqual(self.trapped(), "")
        self.assertFalse(os.path.exists(os.path.join(self.home, ".claude-coord", "_front", "autoswitch.lock")))

    def test_write_command_refused(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("HELIE_CSWAP")
            os.environ.pop("ORBITE_CSWAP", None)
            for args in (["config", "set", "autoswitch.threshold", "80"], ["threshold", "1", "70"], ["priority", "1", "3"]):
                rc, out, err = auto.cswap_cmd(args, write=True)
                self.assertNotEqual(rc, 0)
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.trapped(), "")

    def test_manual_switch_and_adopt_refused(self):
        for args in (["switch", "3"], ["adopt", "3"]):
            p = self.run_py(os.path.join(ROOT, "accounts.py"), *args, env=self.bare_env(HELIE_DATA=self.tmp))
            self.assertEqual(p.returncode, 2, args)
        self.assertEqual(self.trapped(), "")
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "switch-status.json")))

    def test_write_command_allowed_with_fake(self):
        rc, out, err = auto.cswap_cmd(["config", "set", "autoswitch.strategy", "best"], write=True)
        self.assertEqual(rc, 0)
        self.assertEqual(self.trapped(), "")

    def test_find_cswap_honours_variable(self):
        import accounts
        self.assertEqual(accounts.find_cswap(), self.cswap)
        with mock.patch.dict(os.environ, {"HELIE_CSWAP": os.path.join(self.tmp, "absent")}):
            self.assertIsNone(accounts.find_cswap())  # jamais de repli sur le PATH
        with mock.patch.dict(os.environ, {"HELIE_CSWAP": os.path.join(self.tmp, "pkg")}):
            self.assertIsNone(accounts.find_cswap())
        self.assertEqual(self.trapped(), "")

    def test_real_front_ignores_home(self):
        import accounts
        import pwd
        with mock.patch.dict(os.environ, {"HOME": self.home}):
            self.assertEqual(accounts.real_front(), os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".claude-coord", "_front"))


class TestRun(Base):
    def test_single_instance(self):
        p = self.start()
        self.assertTrue(wait_for(lambda: auto.running()))
        second = self.run_proc()
        self.assertEqual(second.wait(20), 0)
        self.assertTrue(p.poll() is None)
        self.stopped(p)

    def test_poll_and_decision(self):
        p = self.start([[0, {"event": "poll", "active": {"number": 1}, "headroomPct": {"1": 10}, "threshold": 90}],
                        [0, {"event": "no-switch", "reason": "below-threshold", "detail": "ok"}]])
        st = wait_for(lambda: auto.status().get("lastDecision") and auto.status())
        self.assertTrue(st)
        self.assertEqual(st["lastPoll"]["threshold"], 90)
        self.assertEqual(st["lastDecision"]["reason"], "below-threshold")
        self.stopped(p)
        self.assertNotIn("no-switch", open(auto.HISTORY).read())
        self.assertNotIn("poll", open(auto.HISTORY).read())

    def test_real_switch_adopted(self):
        p = self.start([[0, switch_event()]])
        status = os.path.join(self.tmp, "switch-status.json")
        got = wait_for(lambda: os.path.exists(status) and json.load(open(status)).get("state") == "done" and json.load(open(status)))
        self.assertTrue(got)
        self.assertTrue(got["auto"])
        self.assertEqual((got["target"], got["from"], got["trigger"], got["label"]), (3, 1, "proactive", "travail"))
        self.assertEqual(got["message"], "Compte changé automatiquement.")
        self.assertEqual(got["relaunched"], {})
        self.stopped(p)
        history = open(auto.HISTORY).read()
        self.assertIn('"switch"', history)
        self.assertNotIn("@", history)
        self.assertEqual(auto.status()["lastSwitch"]["to"], {"number": 3})

    def test_dry_run_not_adopted(self):
        p = self.start([[0, switch_event(dry=True)]])
        self.assertTrue(wait_for(lambda: os.path.exists(auto.HISTORY) and '"switch"' in open(auto.HISTORY).read()))
        time.sleep(1)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "switch-status.json")))
        self.assertNotIn("lastSwitch", auto.status())
        self.stopped(p)

    def test_adopt_lock_taken(self):
        open(os.path.join(self.tmp, "switch.lock"), "w").close()
        r = subprocess.run([sys.executable, os.path.join(ROOT, "accounts.py"), "adopt", "3"], env=self.env,
                           capture_output=True, timeout=30)
        self.assertEqual(r.returncode, 3)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "switch-status.json")))
        self.assertIn("déjà en cours", open(os.path.join(self.tmp, "switch.log")).read() + r.stdout.decode())

    def test_sigterm_stops_everything(self):
        p = self.start()
        st = wait_for(lambda: auto.status().get("cswapPid") and auto.status())
        self.assertTrue(st)
        child = st["cswapPid"]
        self.stopped(p)
        self.assertEqual(p.returncode, 0)
        self.assertEqual(auto.status()["state"], "stopped")
        self.assertTrue(wait_for(lambda: not self.alive(child)))
        self.assertIn("helie-stop", open(auto.HISTORY).read())

    @staticmethod
    def alive(pid):
        try:
            os.kill(pid, 0)
        except OSError:
            return False
        return True

    def test_sighup_relaunches(self):
        p = self.start()
        self.assertTrue(wait_for(lambda: len(self.autos()) == 1))
        self.assertTrue(wait_for(lambda: auto.status().get("cswapPid")))
        time.sleep(0.3)
        p.send_signal(signal.SIGHUP)
        self.assertTrue(wait_for(lambda: len(self.autos()) == 2))
        self.assertIn("helie-reload", open(auto.HISTORY).read())
        self.stopped(p)

    def test_cswap_exit_waits(self):
        p = self.start(end="exit")
        st = wait_for(lambda: auto.status().get("state") == "waiting" and auto.status())
        self.assertTrue(st)
        self.assertTrue(st["retryAt"])
        history = auto.history()
        exit_ev = next(h for h in history if h["event"] == "helie-exit")
        self.assertEqual((exit_ev["code"], exit_ev["stderr"]), (3, ["boum"]))
        self.stopped(p)

    def test_disable_stops_run(self):
        p = self.start()
        self.assertTrue(wait_for(lambda: auto.status().get("cswapPid")))
        auto.set_enabled(False)
        try:
            self.assertEqual(p.wait(20), 0)
        except subprocess.TimeoutExpired:
            self.fail("run ne s'est pas arrêté")
        self.assertEqual(auto.status()["state"], "stopped")

    def test_start_and_stop_helpers(self):
        auto.set_enabled(True)
        self.events([])
        pid = auto.start()
        self.assertTrue(pid)
        self.assertEqual(auto.running(), pid)
        self.assertTrue(auto.stop())
        self.assertTrue(wait_for(lambda: auto.running() is None))

    def test_error_dedup(self):
        err = {"event": "error", "message": "boum", "transient": True}
        p = self.start([[0, err], [0, err], [0, {"event": "error", "message": "autre"}]])
        self.assertTrue(wait_for(lambda: len([h for h in auto.history() if h["event"] == "error"]) == 2))
        time.sleep(0.5)
        self.assertEqual(len([h for h in auto.history() if h["event"] == "error"]), 2)
        self.assertEqual(auto.status()["lastError"]["text"], "autre")
        self.stopped(p)


class TestSave(Base):
    VALUES = {"threshold": "90", "weeklyThreshold": "", "strategy": "best", "model": ""}

    def current(self):
        return auto.settings()

    def test_settings_reads(self):
        got = auto.settings()
        self.assertEqual(got["autoswitch.strategy"], {"value": "best", "isSet": True})
        self.assertEqual(got["autoswitch.threshold"], {"value": 90.0, "isSet": False})

    def test_only_changed_values(self):
        ok, msgs = auto.save(self.VALUES, self.current(), {})
        self.assertTrue(ok)
        self.assertEqual([c for c in self.calls() if c[:1] != ["config"] or c[1] != "list"], [])
        ok, msgs = auto.save(dict(self.VALUES, threshold="85,5", strategy="consume-first", model="Fable"), self.current(), {})
        self.assertTrue(ok, msgs)
        writes = [c for c in self.calls() if c[1] in ("set", "unset")]
        self.assertEqual(writes, [["config", "set", "autoswitch.threshold", "85.5"],
                                  ["config", "set", "autoswitch.strategy", "consume-first"],
                                  ["config", "set", "autoswitch.model", "Fable"]])

    def test_unset_and_per_account(self):
        json.dump({"autoswitch.threshold": 90.0, "autoswitch.strategy": "best", "autoswitch.weeklyThreshold": 95.0,
                   "autoswitch.model": "Fable"}, open(os.path.join(self.tmp, "settings.json"), "w"))
        pols = {"1": {"priority": 0, "threshold": 80.0}, "2": {"priority": 5, "threshold": None}}
        ok, msgs = auto.save(dict(self.VALUES, model="", thresholds={"1": "", "2": "70"}, priorities={"1": "10", "2": "5"}),
                             self.current(), pols)
        self.assertTrue(ok, msgs)
        writes = [c for c in self.calls() if c[:1] != ["config"] or c[1] != "list"]
        self.assertIn(["config", "unset", "autoswitch.weeklyThreshold"], writes)
        self.assertIn(["config", "unset", "autoswitch.model"], writes)
        self.assertIn(["threshold", "1", "--unset"], writes)
        self.assertIn(["threshold", "2", "70"], writes)
        self.assertIn(["priority", "1", "10"], writes)
        self.assertNotIn(["priority", "2", "5"], writes)

    def test_local_validation(self):
        for bad in (dict(threshold="39"), dict(threshold="100"), dict(threshold="abc"), dict(threshold=""),
                    dict(weeklyThreshold="49"), dict(strategy="autre"), dict(model="Opus"),
                    dict(thresholds={"1": "10"}), dict(priorities={"1": "1001"}), dict(priorities={"1": "x"})):
            ok, msgs = auto.save(dict(self.VALUES, **bad), self.current(), {"1": {"priority": 0, "threshold": None}})
            self.assertFalse(ok, bad)
            self.assertTrue(msgs)
        self.assertEqual([c for c in self.calls() if c[:1] != ["config"] or c[1] != "list"], [])

    def test_current_model_kept(self):
        json.dump({"autoswitch.threshold": 90.0, "autoswitch.strategy": "best", "autoswitch.model": "Fable,Opus"},
                  open(os.path.join(self.tmp, "settings.json"), "w"))
        ok, msgs = auto.save(dict(self.VALUES, model="Fable,Opus"), self.current(), {})
        self.assertTrue(ok, msgs)

    def test_cswap_refusal_reported(self):
        # la validation locale laisse passer 40 à 99,9 : on fait refuser une valeur par le faux cswap
        with mock.patch.object(auto, "number", return_value=120.0):
            ok, msgs = auto.save(dict(self.VALUES, threshold="95"), self.current(), {})
        self.assertFalse(ok)
        self.assertIn("hors bornes", " ".join(msgs))

    def test_reload_when_running(self):
        with mock.patch.object(auto, "running", return_value=1234), mock.patch.object(auto, "reload") as rl:
            auto.save(dict(self.VALUES, threshold="80"), self.current(), {})
            rl.assert_called_once()
        with mock.patch.object(auto, "running", return_value=1234), mock.patch.object(auto, "reload") as rl:
            auto.save(dict(self.VALUES, threshold="80"), self.current(), {})
            rl.assert_not_called()

    def test_history_rotation(self):
        for i in range(1005):
            auto.append_history({"event": "error", "message": str(i)})
        lines = open(auto.HISTORY).read().splitlines()
        self.assertLessEqual(len(lines), 1000)
        self.assertGreaterEqual(len(lines), 500)
        self.assertEqual(auto.history(1)[0]["message"], "1004")


def plain(h):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", h)))


ACCOUNTS = [{"number": 1, "label": "perso", "active": True, "weekPct": 97, "fivePct": 12},
            {"number": 3, "label": "travail", "active": False, "weekPct": 10}]
NOW = time.time()


def info(**kw):
    base = {"on": True, "running": True, "status": {}, "history": [], "settings": {
        "autoswitch.threshold": {"value": 90.0, "isSet": False}, "autoswitch.strategy": {"value": "best", "isSet": True}},
        "policies": {"1": {"priority": 0, "threshold": None}, "3": {"priority": 4, "threshold": 80.0}}, "accounts": ACCOUNTS,
        "threshold": 90.0, "activeOver": False}
    base.update(kw)
    return base


class TestPage(unittest.TestCase):
    def page(self, can_act=True, **kw):
        return ui.autoswitch(info(**kw), "TOK", None, can_act, now=NOW)

    def test_running(self):
        poll = {"event": "poll", "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(NOW - 120)), "active": {"number": 1},
                "windowsPct": {"1": {"5h": 12, "7d": 97, "Fable": 40}}, "threshold": 90}
        h = self.page(status={"state": "running", "lastPoll": poll, "lastDecision": {"reason": "below-threshold"}})
        t = plain(h)
        self.assertIn("Activée et en marche", t)
        self.assertIn("5 h 12 % · semaine 97 % · Fable 40 %", t)
        self.assertIn("Bascule à 90 %", t)
        self.assertIn("sous le seuil", t)
        self.assertIn("Désactiver", t)
        self.assertIn('name="seuil-3" inputmode="decimal" autocomplete="off" value="80"', h)
        self.assertIn('value="priorite-3"'.replace('value="', 'name="'), h)
        self.assertIn("Enregistrer", t)
        self.assertIn("Rien pour l'instant.", t)

    def test_off(self):
        t = plain(self.page(on=False, running=False, activeOver=True))
        self.assertIn("Désactivée", t)
        self.assertIn("Activer", t)
        self.assertIn("pourrait changer de compte dès son premier relevé", t)

    def test_stopped(self):
        t = plain(self.page(running=False, status={"lastError": {"message": "boum"}}))
        self.assertIn("Activée, mais arrêtée", t)
        self.assertIn("Dernière erreur (claude-swap : boum)", t)

    def test_waiting(self):
        retry = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(NOW + 60))
        t = plain(self.page(status={"state": "waiting", "retryAt": retry}, history=[{"event": "helie-exit", "code": 3, "stderr": ["x"]}]))
        self.assertIn("en attente de relance", t)
        self.assertIn("Prochaine tentative", t)
        self.assertIn("claude-swap s'est arrêté (code 3)", t)

    def test_read_only(self):
        h = self.page(can_act=False)
        self.assertNotIn("<form", h)
        self.assertNotIn("Enregistrer", plain(h))
        self.assertIn("Activée et en marche", plain(h))

    def test_policies_unreadable(self):
        self.assertIn("n'ont pas pu être lus", plain(self.page(policies=None)))

    def test_history_translated(self):
        hist = [{"event": "switch", "ts": "2026-12-09T10:00:00", "trigger": "proactive", "from": {"number": 1}, "to": {"number": 3},
                 "warnings": ["attention"]},
                {"event": "switch", "trigger": "bizarre", "from": {"number": 3}, "to": {"number": 1}, "warnings": []},
                {"event": "all-exhausted", "earliestResetAt": "2026-12-10T08:00:00"},
                {"event": "account-quarantined", "number": 2, "reason": "jeton"},
                {"event": "account-unquarantined", "number": 2},
                {"event": "config-warning", "message": "réglage"},
                {"event": "helie-start"}, {"event": "helie-stop"}, {"event": "helie-reload"},
                {"event": "helie-exit", "code": 1, "stderr": ["a", "dernière"]}]
        t = plain(self.page(history=hist))
        for s in ("Passé du compte perso au compte travail (seuil atteint)", "attention", "(bizarre)",
                  "Tous les comptes ont atteint leur limite ; première réinitialisation", "Compte 2 mis de côté : connexion à refaire (claude-swap : jeton)",
                  "Compte 2 de nouveau utilisable", "Réglage (claude-swap : réglage)", "Démarrée", "Arrêtée", "Réglages pris en compte",
                  "claude-swap s'est arrêté (code 1) ; dernière ligne (claude-swap : dernière)"):
            self.assertIn(s, t)

    def test_escaped(self):
        evil = "<script>alert(1)</script>"
        h = self.page(history=[{"event": "error", "message": evil}, {"event": "helie-exit", "code": 1, "stderr": [evil]}],
                      status={"state": "running", "lastDecision": {"reason": evil, "detail": evil}})
        self.assertNotIn("<script>alert", h)
        self.assertIn("&lt;script&gt;alert", h)

    def test_unknown_reason_shown(self):
        self.assertIn("raison-neuve", plain(self.page(status={"state": "running", "lastDecision": {"reason": "raison-neuve"}})))

    def test_long_text_truncated(self):
        h = self.page(history=[{"event": "error", "message": "x" * 1000}])
        self.assertNotIn("x" * 301, h)

    def test_home_line(self):
        acc = {"tool": True, "accounts": [dict(ACCOUNTS[0])]}
        for can_act in (True, False):
            self.assertIn("désactivée", plain(ui.index(acc, [], can_act, [], None, now=NOW, auto={"on": False})))
            self.assertIn("désactivée", plain(ui.index(acc, [], can_act, [], None, now=NOW)))
            self.assertIn("activée · 90 %", plain(ui.index(acc, [], can_act, [], None, now=NOW,
                                                              auto={"on": True, "running": True, "threshold": 90.0})))
        h = ui.index(acc, [], False, [], None, now=NOW, auto={"on": True, "running": False})
        self.assertIn('href="/comptes/auto"', h)
        self.assertIn("arrêtée", plain(h))
        self.assertIn("c-ambre", re.search(r'<span class="ligne-age[^"]*">arrêtée', h).group(0))


class _Handler(F.Handler):
    def __init__(self, path, form):
        body = F.urllib.parse.urlencode(form).encode("utf-8")
        self.path = path
        self.headers = {"Content-Length": str(len(body)), "Content-Type": "application/x-www-form-urlencoded"}
        self.rfile = io.BytesIO(body)
        self.sent = None

    def may_act(self):
        return True

    def host_ok(self):
        return True

    def redirect(self, where, extra=None):
        self.sent = ("redirect", where)

    def reply(self, code, body, ctype=None, *a, **k):
        self.sent = ("reply", code)


class TestFront(Base):
    def setUp(self):
        super().setUp()
        self.fpatches = [mock.patch.object(F, "SWITCH_STATUS", os.path.join(self.tmp, "switch-status.json")),
                         mock.patch.object(F, "FRONT", self.tmp)]
        for p in self.fpatches:
            p.start()
        F._AUTO_CONF["t"] = 0.0

    def tearDown(self):
        for p in self.fpatches:
            p.stop()
        super().tearDown()

    def post(self, form):
        h = _Handler("/comptes/auto", form)
        h.do_POST()
        return h.sent

    def test_post_needs_token(self):
        self.assertEqual(self.post({"action": "on"}), ("reply", 403))
        self.assertEqual(self.post({"action": "on", "token": "faux"}), ("reply", 403))
        self.assertFalse(auto.enabled())

    def test_post_on_off(self):
        self.events([])
        self.assertEqual(self.post({"action": "on", "token": F.TOKEN}), ("redirect", "/comptes/auto"))
        self.assertTrue(auto.enabled())
        self.assertTrue(auto.running())
        self.assertEqual(self.post({"action": "off", "token": F.TOKEN}), ("redirect", "/comptes/auto"))
        self.assertFalse(auto.enabled())
        self.assertTrue(wait_for(lambda: auto.running() is None))
        self.assertEqual(self.post({"action": "bizarre", "token": F.TOKEN}), ("reply", 403))

    def test_post_settings(self):
        with mock.patch.object(F, "accounts", return_value={"accounts": ACCOUNTS}), \
                mock.patch.object(auto, "policies", return_value={"1": {"priority": 0, "threshold": None}}):
            sent = self.post({"action": "reglages", "token": F.TOKEN, "seuil": "80", "semaine": "", "strategie": "best", "modele": "",
                              "seuil-1": "75", "priorite-1": "3"})
        self.assertEqual(sent, ("redirect", "/comptes/auto"))
        writes = [c for c in self.calls() if c[1] in ("set", "unset") or c[0] in ("threshold", "priority")]
        self.assertEqual(writes, [["config", "set", "autoswitch.threshold", "80"], ["threshold", "1", "75"], ["priority", "1", "3"]])
        self.assertIn("enregistrés", F._AUTO_NOTE["note"])

    def test_banner_auto(self):
        def write(state):
            with open(F.SWITCH_STATUS, "w") as f:
                json.dump({"state": state, "target": 3, "label": "travail", "auto": True, "relaunched": {}, "paused": []}, f)
        write("running")
        self.assertEqual(F.switch_banner()[:2], ("run", "Passage automatique sur le compte travail en cours…"))
        write("done")
        self.assertEqual(F.switch_banner()[:2], ("ok", "Compte changé automatiquement : travail"))
        with open(F.SWITCH_STATUS, "w") as f:
            json.dump({"state": "done", "target": 3, "label": "travail", "relaunched": {}}, f)
        self.assertEqual(F.switch_banner()[1], "Tu es maintenant sur le compte travail.")

    def waiting(self):
        with mock.patch.object(F, "projects", return_value=[]), mock.patch.object(F, "project_roots", return_value={}), \
                mock.patch.object(F, "accounts", return_value={"accounts": []}):
            return [i for i in F.waiting_items() if i["key"] == "autoswitch-down"]

    def iso(self, ago):
        return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - ago))

    def test_waiting_items(self):
        self.assertEqual(self.waiting(), [])  # désactivée
        auto.set_enabled(True)
        self.assertEqual(self.waiting(), [])  # activée à l'instant
        old = self.iso(600)
        json.dump({"on": True, "changed": old}, open(auto.CONFIG, "w"))
        json.dump({"state": "stopped", "updated": old, "lastError": {"message": "boum"}}, open(auto.STATUS, "w"))
        items = self.waiting()
        self.assertEqual(len(items), 1)
        self.assertEqual((items[0]["title"], items[0]["body"], items[0]["url"]), ("Bascule automatique arrêtée", "boum", "/comptes/auto"))
        auto.set_enabled(False)
        self.assertEqual(self.waiting(), [])

    def test_waiting_items_through_a_crash_series(self):
        """Pendant une série de plantages, l'élément reste là, sans interruption, tant que `run` revit entre deux."""
        json.dump({"on": True, "changed": self.iso(3600)}, open(auto.CONFIG, "w"))
        with mock.patch.object(auto, "running", return_value=4242):
            json.dump({"state": "waiting", "updated": self.iso(5), "downSince": self.iso(60)}, open(auto.STATUS, "w"))
            self.assertEqual(self.waiting(), [])  # run vit, la série date d'une minute
            json.dump({"state": "waiting", "updated": self.iso(5), "downSince": self.iso(200)}, open(auto.STATUS, "w"))
            self.assertEqual(len(self.waiting()), 1)
            json.dump({"state": "running", "updated": self.iso(1), "downSince": self.iso(200)}, open(auto.STATUS, "w"))
            self.assertEqual(len(self.waiting()), 1)  # cswap vient d'être relancé : pas de relevé encore, pas de trou
            json.dump({"state": "running", "updated": self.iso(1)}, open(auto.STATUS, "w"))
            self.assertEqual(self.waiting(), [])  # un relevé est arrivé : la série est finie

    def test_waiting_items_without_run(self):
        json.dump({"on": True, "changed": self.iso(100)}, open(auto.CONFIG, "w"))
        json.dump({"state": "stopped", "updated": self.iso(100)}, open(auto.STATUS, "w"))
        self.assertEqual(self.waiting(), [])  # moins de trois minutes
        json.dump({"state": "stopped", "updated": self.iso(100)}, open(auto.STATUS, "w"))
        json.dump({"on": True, "changed": self.iso(200)}, open(auto.CONFIG, "w"))
        json.dump({"state": "stopped", "updated": self.iso(200)}, open(auto.STATUS, "w"))
        self.assertEqual(len(self.waiting()), 1)

    def over(self, account, settings, policies=None):
        return F.auto_over(account, settings, policies or {})

    def test_threshold_rule_like_claude_swap(self):
        glob = {"autoswitch.threshold": {"value": 90.0, "isSet": False}}
        weekly = dict(glob, **{"autoswitch.weeklyThreshold": {"value": 95.0, "isSet": True}})
        # la semaine se compare au seuil de la semaine quand il est fixé : 93 % < 95 %, pas passé
        self.assertFalse(self.over({"number": 1, "weekPct": 93}, weekly))
        self.assertTrue(self.over({"number": 1, "weekPct": 93}, glob))
        self.assertTrue(self.over({"number": 1, "weekPct": 95}, weekly))
        # la fenêtre de 5 h se compare au seuil effectif (global ou propre), pas à celui de la semaine
        self.assertTrue(self.over({"number": 1, "fivePct": 92}, weekly))
        own = {"1": {"threshold": 80.0, "priority": 0}}
        self.assertTrue(self.over({"number": 1, "fivePct": 85, "weekPct": 10}, weekly, own))
        self.assertFalse(self.over({"number": 1, "weekPct": 85}, weekly, own))  # le seuil propre ne vaut pas pour la semaine
        self.assertFalse(self.over({"number": 1, "weekPct": 85}, glob, {"1": {"threshold": 90.0}}))
        self.assertTrue(self.over({"number": 1, "weekPct": 85}, glob, own))

    def test_confirm_switch_warns(self):
        target = {"number": 3, "label": "travail", "weekPct": 85, "fivePct": None}
        F._AUTO_CONF["t"] = 0.0
        with mock.patch.object(auto, "policies", return_value={"3": {"priority": 0, "threshold": 80.0}}):
            self.assertEqual(F.switch_warning(target), "")  # désactivée
            auto.set_enabled(True)
            self.assertIn("elle en repartira au prochain relevé", F.switch_warning(target))
            F._AUTO_CONF["t"] = 0.0
            self.assertEqual(F.switch_warning(dict(target, weekPct=50)), "")
        F._AUTO_CONF["t"] = 0.0
        with mock.patch.object(auto, "policies", return_value={}):
            self.assertEqual(F.switch_warning(target), "")  # seuil global 90 %
            self.assertIn("repartira", F.switch_warning(dict(target, fivePct=95)))
        page = plain(ui.confirm_switch(target, [], "T", None, "elle en repartira au prochain relevé"))
        self.assertIn("elle en repartira au prochain relevé", page)
        self.assertNotIn("repartira", plain(ui.confirm_switch(target, [], "T", None)))

    def test_conf_cached_thirty_seconds(self):
        F._AUTO_CONF["t"] = 0.0
        with mock.patch.object(auto, "settings", return_value={}) as st, mock.patch.object(auto, "policies", return_value={}):
            F.auto_conf()
            F.auto_conf()
            self.assertEqual(st.call_count, 1)
            F.auto_conf(fresh=True)
            self.assertEqual(st.call_count, 2)

    def test_note_consumed_only_by_actor(self):
        _AUTO = F._AUTO_NOTE
        _AUTO.update({"t": time.time(), "note": "NOTE-UNIQUE-42", "error": "", "title": ""})

        class Viewer(_Handler):
            def __init__(self):
                _Handler.__init__(self, "/comptes/auto", {})
                self.path = "/comptes/auto"
                self.body = None

            def may_act(self):
                return False

            def reply(self, code, body, ctype=None, *a, **k):
                self.body = body
        h = Viewer()
        with mock.patch.object(F, "global_info", return_value=None), mock.patch.object(F, "accounts", return_value={"accounts": []}), \
                mock.patch.object(auto, "settings", return_value={}), mock.patch.object(auto, "policies", return_value={}):
            h.do_GET()
        self.assertNotIn("NOTE-UNIQUE-42", h.body)
        self.assertTrue(_AUTO["note"] and _AUTO["t"] > 0)  # pas consommée

    def test_start_failure_has_its_own_title(self):
        with mock.patch.object(auto, "start", return_value=None):
            self.post({"action": "on", "token": F.TOKEN})
        self.assertEqual(F._AUTO_NOTE["title"], "La bascule automatique n'a pas démarré.")
        t = plain(ui.autoswitch(info(), "T", None, True, error=F._AUTO_NOTE["error"], error_title=F._AUTO_NOTE["title"]))
        self.assertIn("La bascule automatique n'a pas démarré.", t)
        self.assertNotIn("Les réglages n'ont pas été enregistrés", t)

    def test_hostile_status_keeps_pages_up(self):
        nan, inf = float("nan"), float("inf")
        json.dump({"on": True, "changed": {"a": 1}}, open(auto.CONFIG, "w"))
        json.dump({"state": {"x": 1}, "updated": [1], "downSince": inf, "pid": "x", "retryAt": nan,
                   "lastPoll": {"active": {"number": [1]}, "threshold": nan, "weeklyThreshold": inf, "ts": {"a": 1},
                                "windowsPct": {"1": {"5h": nan, "7d": inf, "Fable": [1]}}, "headroomPct": [1]},
                   "lastDecision": {"reason": {"a": 1}, "detail": [1]}, "lastError": "texte"}, open(auto.STATUS, "w"))
        hostile = [[1], "texte", 5, {"event": ["x"]}, {"event": "switch", "from": 5, "to": [1], "warnings": "abc", "trigger": {"a": 1}},
                   {"event": "all-exhausted", "earliestResetAt": 1.7e12}, {"event": "all-exhausted", "earliestResetAt": nan},
                   {"event": "all-exhausted", "earliestResetAt": 1e300}, {"event": "helie-exit", "code": nan, "stderr": "abc"},
                   {"event": "helie-exit", "code": [1], "stderr": [{"a": 1}]}, {"event": "switch", "ts": inf, "to": {"number": nan}}]
        with open(auto.HISTORY, "w") as f:
            for item in hostile:
                f.write(json.dumps(item) + "\n")
            f.write("pas du json\n")
        with mock.patch.object(F, "projects", return_value=[]), mock.patch.object(F, "project_roots", return_value={}), \
                mock.patch.object(F, "accounts", return_value={"tool": True, "accounts": [dict(ACCOUNTS[0])]}), \
                mock.patch.object(auto, "policies", return_value={"1": {"priority": nan, "threshold": inf}}):
            F._AUTO_CONF["t"] = 0.0
            home = F.index_page(True)
            self.assertIn("Bascule automatique", plain(home))
            page = ui.autoswitch(F.autoswitch_info(True), "T", None, True)
            self.assertIn("Historique", plain(page))
            self.assertIsInstance(F.waiting_items(), list)

    def test_home_line_survives_garbage(self):
        for bad in (None, "x", [1], {"on": True, "threshold": [1], "running": object()}, {"on": True, "threshold": float("nan")}):
            self.assertIn("Bascule automatique", ui.auto_line(bad))

    def test_home_line_down(self):
        acc = {"tool": True, "accounts": [dict(ACCOUNTS[0])]}
        h = ui.index(acc, [], True, [], None, now=NOW, auto={"on": True, "running": True, "down": True})
        self.assertIn("arrêtée", plain(h))
        self.assertIn("c-ambre", re.search(r'<span class="ligne-age[^"]*">arrêtée', h).group(0))

    def test_other_cswap_notice(self):
        t = plain(ui.autoswitch(info(other=4321), "T", None, True))
        self.assertIn("Un autre cswap auto tourne sur cet ordinateur (pid 4321) : deux bascules automatiques se gêneraient.", t)
        self.assertNotIn("autre cswap auto", plain(ui.autoswitch(info(), "T", None, True)))

    LISTING = (" 100     1 /sbin/launchd\n"
               " 200   100 /usr/bin/python3 /Users/x/autoswitch.py run --data /d\n"
               " 201   200 /v/bin/python3 /Users/x/.local/bin/cswap auto --json\n"
               " 300   100 /v/bin/python3 /Users/x/.local/bin/cswap auto --json\n"
               " 301   100 grep cswap auto\n"
               " 302   100 /usr/bin/pgrep -f cswap auto\n"
               " 303   100 vim notes-cswap-auto.txt\n"
               " 304   100 /v/bin/python3 /Users/x/.local/bin/cswap list --json\n")

    def test_other_cswap_from_injected_listing(self):
        run_status = {"pid": 200, "cswapPid": 201}
        self.assertEqual(F.auto_other_process(run_status, self.LISTING), 300)
        self.assertIsNone(F.auto_other_process(run_status, "\n".join(l for l in self.LISTING.splitlines() if " 300 " not in l)))
        self.assertIsNone(F.auto_other_process({}, ""))
        self.assertEqual(F.auto_other_process({"pid": 200}, " 400 100 /usr/local/bin/claude-swap auto\n"), 400)

    def test_other_cswap_reads_ps_by_absolute_path(self):
        with mock.patch.object(F.acc, "run", return_value=(0, self.LISTING, "")) as run:
            self.assertEqual(F.auto_other_process({"pid": 200, "cswapPid": 201}), 300)
        cmd = run.call_args[0][0]
        self.assertTrue(os.path.isabs(cmd[0]) and cmd[0].endswith("/ps"), cmd)
        self.assertIn("-ww", cmd)

    def test_old_error_hidden_and_sources(self):
        started = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(NOW - 60))
        old = {"text": "vieille erreur", "source": "cswap", "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(NOW - 3600))}
        new = dict(old, text="erreur neuve", ts=time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(NOW - 10)))
        t = plain(ui.autoswitch(info(running=False, status={"started": started, "lastError": old}), "T", None, True, now=NOW))
        self.assertNotIn("vieille erreur", t)
        t = plain(ui.autoswitch(info(running=False, status={"started": started, "lastError": new}), "T", None, True, now=NOW))
        self.assertIn("Dernière erreur (claude-swap : erreur neuve)", t)
        own = dict(new, text="claude-swap est introuvable sur cet ordinateur", source="helie")
        t = plain(ui.autoswitch(info(running=False, status={"started": started, "lastError": own}), "T", None, True, now=NOW))
        self.assertIn("Dernière erreur : claude-swap est introuvable sur cet ordinateur.", t)
        self.assertNotIn("(claude-swap : claude-swap est introuvable", t)

    def test_threshold_line_with_weekly(self):
        poll = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(NOW - 5)), "active": {"number": 1}, "threshold": 90,
                "weeklyThreshold": 97.75}
        t = plain(ui.autoswitch(info(status={"state": "running", "lastPoll": poll}), "T", None, True, now=NOW))
        self.assertIn("Bascule à 90 %, à 97,75 % pour la semaine.", t)

    def test_form_has_no_default_fieldsets_and_help_once(self):
        h = ui.autoswitch(info(), "T", None, True)
        self.assertNotIn("<fieldset", h)
        self.assertNotIn("<legend", h)
        self.assertEqual(plain(h).count("Remplace le seuil de bascule pour ce compte"), 1)
        self.assertEqual(plain(h).count("Priorité"), 3)  # l'aide, puis une fois par compte (2 comptes)

    def test_partial_save_title(self):
        with mock.patch.object(F, "accounts", return_value={"accounts": ACCOUNTS}), \
                mock.patch.object(auto, "policies", return_value={"1": {"priority": 0, "threshold": None}}), \
                mock.patch.object(auto, "save", return_value=(False, ["Enregistré : seuil.", "claude-swap a refusé le réglage « x » (claude-swap : non)."])):
            self.post({"action": "reglages", "token": F.TOKEN, "seuil": "80", "strategie": "best"})
        self.assertEqual(F._AUTO_NOTE["title"], "Réglages enregistrés en partie.")
        self.assertEqual(F._AUTO_NOTE["kind"], "pause")
        h = ui.autoswitch(info(), "T", None, True, error="Enregistré : seuil.", error_title="Réglages enregistrés en partie.", error_kind="pause")
        self.assertIn("Réglages enregistrés en partie.", plain(h))
        self.assertIn("Enregistré : seuil.", plain(h))

    def test_fresh_poll_says_now(self):
        poll = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(NOW - 5)), "active": {"number": 1}, "threshold": 90}
        t = plain(ui.autoswitch(info(status={"state": "running", "lastPoll": poll}), "T", None, True, now=NOW))
        self.assertIn("(à l'instant)", t)
        self.assertNotIn("il y a à l'instant", t)

    def test_precision_shown(self):
        h = ui.autoswitch(info(settings={"autoswitch.threshold": {"value": 97.75, "isSet": True},
                                         "autoswitch.strategy": {"value": "best", "isSet": True}}), "T", None, True)
        self.assertIn('name="seuil" inputmode="decimal" autocomplete="off" value="97.75"', h)
        self.assertIn('value="97.75"', ui.autoswitch(info(policies={"3": {"priority": 0, "threshold": 97.75}}), "T", None, True))

    def test_texts(self):
        t = plain(ui.autoswitch(info(), "T", None, True))
        for s in ("Vaut pour toutes les fenêtres (5 heures, semaine, modèles), sauf celles de la semaine quand un seuil de la semaine est fixé.",
                  "Facultatif. Vaut pour la semaine et les limites de la semaine par modèle. Vide : le seuil de bascule.",
                  "Basculer aussi au seuil de la semaine d'un modèle",
                  "Remplace le seuil de bascule pour ce compte (vide : le seuil global). Si un seuil de la semaine est fixé, "
                  "c'est lui qui vaut pour les fenêtres de la semaine.",
                  "passe sur un autre compte avant la limite, choisi selon la stratégie ci-dessous."):
            self.assertIn(s, t)
        self.assertNotIn("le plus de marge avant", t)

    def test_accounts_cache_not_frozen_during_adopt(self):
        saved = dict(F._ACC)
        try:
            for auto_flag, frozen in ((False, True), (True, False)):
                F._ACC.update(data={"accounts": []}, t=time.time() - 100)
                with open(F.SWITCH_STATUS, "w") as f:
                    json.dump({"state": "running", "auto": auto_flag}, f)
                F._ACC_WANT.clear()
                with mock.patch.object(F.subprocess, "run", side_effect=OSError("pas de cswap")):
                    F.accounts()
                self.assertEqual(F._ACC_WANT.is_set(), not frozen, auto_flag)
        finally:
            F._ACC.clear()
            F._ACC.update(saved)


class TestRobust(Base):
    def test_concurrent_probes_do_not_block_run(self):
        import threading
        stop = threading.Event()

        def probe():
            while not stop.is_set():
                auto.running()
        threads = [threading.Thread(target=probe, daemon=True) for _ in range(4)]
        for t in threads:
            t.start()
        try:
            p = self.start()
            pid = wait_for(lambda: auto.running())
            self.assertEqual(pid, p.pid)
            self.assertIsNone(p.poll())
            self.assertTrue(wait_for(lambda: len(self.autos()) == 1))
        finally:
            stop.set()
        self.stopped(p)

    def test_running_ignores_stale_pid(self):
        with open(auto.LOCKFILE, "w") as f:
            f.write(str(os.getpid()))  # un processus vivant, mais qui n'est pas « autoswitch.py run »
        self.assertIsNone(auto.running())
        self.assertFalse(auto.stop())
        with open(auto.LOCKFILE, "w") as f:
            f.write("999999")
        self.assertIsNone(auto.running())

    def test_stop_cli_keeps_config(self):
        p = self.start()
        self.assertTrue(wait_for(lambda: auto.running()))
        r = subprocess.run([sys.executable, os.path.join(ROOT, "autoswitch.py"), "stop"], env=self.env, capture_output=True, timeout=20)
        self.assertEqual(r.returncode, 0)
        self.assertEqual(p.wait(20), 0)
        self.assertTrue(auto.enabled())
        r = subprocess.run([sys.executable, os.path.join(ROOT, "autoswitch.py"), "stop"], env=self.env, capture_output=True, timeout=20)
        self.assertEqual(r.returncode, 1)

    def spawn_orphan(self, data=None):
        """Un vrai orphelin : un `cswap auto` dont le parent est mort (repris par le processus 1, ou par « systemd --user »)."""
        r = subprocess.run(["/bin/sh", "-c", '"%s" auto --json >/dev/null 2>&1 & echo $!' % self.cswap], env=self.env,
                           capture_output=True, timeout=20)
        pid = int(r.stdout.decode().strip())
        self.orphans.append(pid)
        self.assertTrue(wait_for(lambda: self.without_run(pid)))
        return pid

    def without_run(self, pid):
        parent = auto.parent_of(pid)
        return parent is not None and not auto.alive_with(parent, "autoswitch.py run")

    def test_orphan_cswap_killed_at_start(self):
        orphan = self.spawn_orphan()
        stranger = subprocess.Popen(["sleep", "60"])
        self.procs.append(stranger)
        self.events([])
        auto.write_json(auto.STATUS, {"cswapPid": orphan})
        auto.set_enabled(True)
        p = self.run_proc()
        self.assertTrue(wait_for(lambda: not auto.alive_with(orphan, "cswap")))
        self.assertEqual(p.poll(), None)
        self.stopped(p)
        # un pid réutilisé par un autre programme n'est jamais touché
        auto.write_json(auto.STATUS, {"cswapPid": stranger.pid})
        p = self.run_proc()
        self.assertTrue(wait_for(lambda: auto.status().get("cswapPid") not in (None, stranger.pid)))
        self.assertIsNone(stranger.poll())
        self.stopped(p)

    def test_cswap_kept_when_its_parent_cannot_be_read(self):
        """ps trop lent (machine chargée) : on ne sait pas si un `run` le tient, donc on n'y touche pas."""
        r = auto.Runner.__new__(auto.Runner)
        with mock.patch.object(auto, "status", lambda: {"cswapPid": 4242}), \
                mock.patch.object(auto, "alive_with", lambda pid, *w: pid == 4242), \
                mock.patch.object(auto, "parent_of", lambda pid: None), \
                mock.patch.object(auto.os, "kill") as kill:
            r.kill_orphan()
        kill.assert_not_called()

    def test_cswap_kept_when_its_parents_command_cannot_be_read(self):
        """Le parent vit, mais ps n'a pas rendu sa commande à temps : c'est peut-être un `run`."""
        r = auto.Runner.__new__(auto.Runner)
        with mock.patch.object(auto, "status", lambda: {"cswapPid": 4242}), \
                mock.patch.object(auto, "alive_with", lambda pid, *w: pid == 4242), \
                mock.patch.object(auto, "parent_of", lambda pid: os.getpid()), \
                mock.patch.object(auto, "command_of", lambda pid: ""), \
                mock.patch.object(auto, "log") as log:
            r.kill_orphan()
        log.assert_not_called()

    def test_cswap_with_any_other_parent_killed_at_start(self):
        """Sous systemd --user, un orphelin n'est pas repris par le processus 1 : tout parent autre qu'un `run` compte."""
        child = subprocess.Popen([self.cswap, "auto", "--json"], env=self.env, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL)  # son parent est ce test, ni un `run` ni le processus 1
        self.procs.append(child)
        self.assertTrue(wait_for(lambda: auto.alive_with(child.pid, "cswap", "auto --json")))
        self.events([])
        auto.write_json(auto.STATUS, {"cswapPid": child.pid})
        auto.set_enabled(True)
        p = self.run_proc()
        self.assertTrue(wait_for(lambda: child.poll() is not None))
        self.stopped(p)

    def test_live_runs_cswap_never_killed(self):
        """Le cswap d'un `run` vivant a un parent : même si le status d'un autre dossier le désigne, il survit."""
        p = self.start()
        child = wait_for(lambda: auto.status().get("cswapPid"))
        other = os.path.join(self.tmp, "autre")
        os.makedirs(other)
        json.dump({"cswapPid": child}, open(os.path.join(other, "autoswitch-status.json"), "w"))
        json.dump({"on": True, "changed": "x"}, open(os.path.join(other, "autoswitch.json"), "w"))
        env = dict(self.env, HELIE_DATA=other, FAKE_DIR=other)
        os.makedirs(other, exist_ok=True)
        json.dump([], open(os.path.join(other, "events.json"), "w"))
        q = subprocess.Popen([sys.executable, os.path.join(ROOT, "autoswitch.py"), "run", "--data", os.path.realpath(other)], env=env)
        self.procs.append(q)
        self.assertTrue(wait_for(lambda: json.load(open(os.path.join(other, "autoswitch-status.json"))).get("cswapPid") not in (None, child)))
        self.assertTrue(auto.alive_with(child, "cswap", "auto --json"))
        q.send_signal(signal.SIGTERM)
        q.wait(20)
        self.stopped(p)

    def test_copied_data_dir_is_not_our_run(self):
        """La copie d'un dossier dont le `run` vit : running() de la copie ne reconnaît pas le `run` de l'original."""
        p = self.start()
        self.assertTrue(wait_for(lambda: auto.running() == p.pid))
        copy = os.path.join(self.tmp, "copie")
        shutil.copytree(self.tmp, copy, ignore=shutil.ignore_patterns("copie", "venv", "home", "trapbin"))
        with mock.patch.object(auto, "FRONT", copy), mock.patch.object(auto, "LOCKFILE", os.path.join(copy, "autoswitch.lock")), \
                mock.patch.object(auto, "STATUS", os.path.join(copy, "autoswitch-status.json")):
            self.assertIsNone(auto.running())
            self.assertFalse(auto.stop())
            self.assertFalse(auto.reload())
        time.sleep(0.5)
        self.assertIsNone(p.poll())  # l'original n'a rien reçu
        self.assertEqual(auto.running(), p.pid)
        self.stopped(p)

    def test_run_refuses_other_data_dir(self):
        r = subprocess.run([sys.executable, os.path.join(ROOT, "autoswitch.py"), "run", "--data", self.home], env=self.env,
                           capture_output=True, timeout=20)
        self.assertEqual(r.returncode, 2)
        r = subprocess.run([sys.executable, os.path.join(ROOT, "autoswitch.py"), "run"], env=self.env, capture_output=True, timeout=20)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(self.calls(), [])

    def window(self, sig):
        """Un signal envoyé entre la sortie de cswap et l'attente (fenêtre élargie par HELIE_AUTOSWITCH_WINDOW)."""
        for env in (os.environ, self.env):
            env["HELIE_AUTOSWITCH_WINDOW"] = "2"
            env["HELIE_AUTOSWITCH_RETRY"] = "30"
        try:
            p = self.start(end="exit")
            self.assertTrue(wait_for(lambda: auto.status().get("state") == "waiting"))
            p.send_signal(sig)
            return p
        finally:
            for env in (os.environ, self.env):
                env.pop("HELIE_AUTOSWITCH_WINDOW", None)
                env.pop("HELIE_AUTOSWITCH_RETRY", None)

    def test_sigterm_in_window_not_lost(self):
        p = self.window(signal.SIGTERM)
        try:
            self.assertEqual(p.wait(15), 0)  # sans le drapeau durable, run attendrait les 30 s du délai
        except subprocess.TimeoutExpired:
            self.fail("SIGTERM perdu")
        self.assertEqual(auto.status()["state"], "stopped")

    def test_sighup_in_window_not_lost(self):
        p = self.window(signal.SIGHUP)
        self.assertTrue(wait_for(lambda: len(self.autos()) == 2, 15))  # relancé tout de suite, pas après 30 s
        self.assertIn("helie-reload", open(auto.HISTORY).read())
        self.stopped(p)

    def test_disable_in_window_not_lost(self):
        for env in (os.environ, self.env):
            env["HELIE_AUTOSWITCH_WINDOW"] = "2"
            env["HELIE_AUTOSWITCH_RETRY"] = "30"
        try:
            p = self.start(end="exit")
            self.assertTrue(wait_for(lambda: auto.status().get("state") == "waiting"))
            auto.set_enabled(False)
            self.assertEqual(p.wait(15), 0)
        finally:
            for env in (os.environ, self.env):
                env.pop("HELIE_AUTOSWITCH_WINDOW", None)
                env.pop("HELIE_AUTOSWITCH_RETRY", None)

    def test_hostile_stdout_lines_do_not_kill_run(self):
        p = self.start([[0, "[" * 300000], [0, "{" * 300000], [0, "\u0000 octet nul"], [0, "x" * 500000],
                        [0, {"event": "poll", "active": {"number": 1}, "threshold": 90, "headroomPct": {}}]])
        self.assertTrue(wait_for(lambda: auto.status().get("lastPoll", {}).get("threshold") == 90))
        self.assertIsNone(p.poll())
        self.stopped(p)

    def test_internal_error_stops_cleanly(self):
        code = ("import sys; sys.path.insert(0, %r); import autoswitch as a\n"
                "def boom(self): raise RuntimeError('boum interne')\n"
                "a.Runner.run_once = boom\n"
                "sys.exit(a.run(sys.argv[1]))" % ROOT)
        auto.set_enabled(True)
        r = subprocess.run([sys.executable, "-c", code, os.path.realpath(self.tmp)], env=self.env, capture_output=True, timeout=30)
        self.assertEqual(r.returncode, 1)
        st = auto.status()
        self.assertEqual(st["state"], "stopped")
        self.assertEqual(st["lastError"]["source"], "helie")
        self.assertIn("Erreur interne d'Helie", st["lastError"]["text"])
        self.assertIn("boum interne", open(auto.LOG).read())

    def test_run_log_trimmed_by_start(self):
        with open(auto.RUNLOG, "w") as f:
            f.write(("ligne de sortie\n" * 30000))
        self.assertGreater(os.path.getsize(auto.RUNLOG), 200 * 1024)
        self.events([])
        auto.set_enabled(True)
        pid = auto.start()
        self.assertTrue(pid)
        self.assertLess(os.path.getsize(auto.RUNLOG), 120 * 1024)
        auto.stop()
        self.assertTrue(wait_for(lambda: auto.running() is None))

    def test_start_clears_old_errors_first(self):
        auto.write_json(auto.STATUS, {"lastError": {"text": "vieux", "source": "cswap", "ts": "2020-01-01T00:00:00"},
                                      "lastExit": {"code": 1}, "downSince": "2020-01-01T00:00:00", "pid": 1})
        auto.set_enabled(True)
        self.events([])
        with mock.patch.object(auto.subprocess, "Popen"):
            auto.start()
        st = auto.status()
        for key in ("lastError", "lastExit", "downSince"):
            self.assertNotIn(key, st)

    def test_malformed_events_do_not_kill_run(self):
        bad = [[0, {"event": "switch", "warnings": 5, "from": 3, "to": ["x"], "trigger": [1]}],
               [0, {"event": "switch", "to": {"number": {"a": 1}}, "from": None, "warnings": {"a": 1}, "ts": {}}],
               [0, {"event": "poll", "active": "x", "headroomPct": [1], "windowsPct": 7, "threshold": "nan", "fetchErrors": []}],
               [0, {"event": "no-switch", "reason": ["x"], "detail": {"a": 1}}],
               [0, {"event": "all-exhausted", "earliestResetAt": [1]}],
               [0, {"event": "account-quarantined", "number": [1], "reason": None}],
               [0, {"event": "error", "message": {"x": 1}}], [0, ["liste"]], [0, "texte"], [0, 5],
               [0, {"event": "poll", "active": {"number": 1}, "threshold": 90, "headroomPct": {}}]]
        p = self.start(bad)
        self.assertTrue(wait_for(lambda: auto.status().get("lastPoll", {}).get("threshold") == 90))
        self.assertIsNone(p.poll())
        self.stopped(p)

    def test_emails_cleaned_everywhere(self):
        mail = "jean.dupont@exemple.com"
        evs = [[0, {"event": "no-switch", "reason": "x", "detail": "compte %s bloqué" % mail}],
               [0, {"event": "error", "message": "échec pour %s" % mail}],
               [0, dict(switch_event(dry=True), warnings=["attention %s" % mail])],
               [0, {"event": "poll", "active": {"number": 1, "email": mail}, "fetchErrors": {"1": mail}, "threshold": 90}]]
        p = self.start(evs)
        self.assertTrue(wait_for(lambda: auto.status().get("lastPoll")))
        time.sleep(0.5)
        self.stopped(p)
        for path in (auto.STATUS, auto.HISTORY):
            self.assertNotIn(mail, open(path).read())
        self.assertEqual(auto.clean("a   %s\n" % mail), "a je***@exemple.com")
        self.assertEqual(len(auto.clean("x" * 1000)), 300)

    def test_down_since_series(self):
        os.environ["HELIE_AUTOSWITCH_RETRY"] = self.env["HELIE_AUTOSWITCH_RETRY"] = "0.3"
        try:
            p = self.start(end="exit")
            st = wait_for(lambda: auto.status().get("downSince") and auto.status())
            self.assertTrue(st)
            first = st["downSince"]
            self.assertTrue(wait_for(lambda: len(self.autos()) >= 3))
            self.assertEqual(auto.status()["downSince"], first)  # une série : une seule date
            self.assertTrue(auto.status()["lastExit"])
            self.stopped(p)
        finally:
            os.environ.pop("HELIE_AUTOSWITCH_RETRY", None)

    def test_a_stop_signal_is_never_lost_nor_blocks(self):
        r = subprocess.run([sys.executable, "-c", STOP_ANYWHERE, ROOT], env=self.env, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace")[-3000:])
        self.assertGreater(int(r.stdout.split()[1]), 40)

    def test_start_clears_old_status(self):
        auto.write_json(auto.STATUS, {"lastError": {"message": "vieux"}, "lastExit": {"code": 1}, "downSince": "2020-01-01T00:00:00"})
        p = self.start()
        self.assertTrue(wait_for(lambda: auto.status().get("state") == "running"))
        st = auto.status()
        for key in ("lastError", "lastExit", "downSince"):
            self.assertNotIn(key, st)
        self.assertEqual(st["code"], auto.code_stamp())
        self.stopped(p)

    def test_poll_clears_down_since(self):
        os.environ["HELIE_AUTOSWITCH_RETRY"] = self.env["HELIE_AUTOSWITCH_RETRY"] = "0.2"
        try:
            p = self.start([[0, {"event": "poll", "active": {"number": 1}, "threshold": 90}]], end="exit")
            self.assertTrue(wait_for(lambda: auto.status().get("downSince")))
            self.assertTrue(wait_for(lambda: len(self.autos()) >= 2))
            self.assertTrue(wait_for(lambda: auto.status().get("lastPoll")))
            self.stopped(p)
        finally:
            os.environ.pop("HELIE_AUTOSWITCH_RETRY", None)

    def test_retry_cadence_doubles(self):
        os.environ["HELIE_AUTOSWITCH_RETRY"] = self.env["HELIE_AUTOSWITCH_RETRY"] = "0.4"
        try:
            p = self.start(end="exit")
            self.assertTrue(wait_for(lambda: len(open(os.path.join(self.tmp, "times.log")).read().split()) >= 4 if os.path.exists(os.path.join(self.tmp, "times.log")) else False))
            times = [float(x) for x in open(os.path.join(self.tmp, "times.log")).read().split()]
            gaps = [b - a for a, b in zip(times, times[1:])]
            # des rapports et des marges larges : le test ne doit pas échouer sur un Mac chargé
            self.assertGreater(gaps[0], 0.3)
            self.assertGreater(gaps[1], gaps[0] * 1.4)
            self.assertGreater(gaps[2], gaps[1] * 1.3)
            self.stopped(p)
        finally:
            os.environ.pop("HELIE_AUTOSWITCH_RETRY", None)

    def test_sighup_does_not_shorten_next_delay(self):
        os.environ["HELIE_AUTOSWITCH_RETRY"] = self.env["HELIE_AUTOSWITCH_RETRY"] = "4"
        try:
            p = self.start([[1.0, {"event": "sleep"}]], end="exit")
            self.assertTrue(wait_for(lambda: len(self.autos()) == 1))
            p.send_signal(signal.SIGHUP)
            self.assertTrue(wait_for(lambda: len(self.autos()) == 2))
            self.assertTrue(wait_for(lambda: auto.status().get("state") == "waiting", 10))
            time.sleep(1.5)
            self.assertEqual(len(self.autos()), 2)  # le délai de relance est respecté
            self.stopped(p)
        finally:
            os.environ.pop("HELIE_AUTOSWITCH_RETRY", None)

    def test_unlaunchable_cswap_is_not_called_missing(self):
        """Un cswap présent mais impossible à lancer (format inconnu) : la page le dit, sans parler d'introuvable."""
        os.environ["HELIE_AUTOSWITCH_RETRY"] = self.env["HELIE_AUTOSWITCH_RETRY"] = "5"
        try:
            with open(self.cswap, "wb") as f:
                f.write(b"\x00\x01\x02 pas un programme")
            os.chmod(self.cswap, 0o755)
            auto.set_enabled(True)
            p = self.run_proc()
            self.assertTrue(wait_for(lambda: auto.status().get("state") == "waiting"))
            err = auto.status()["lastError"]
            self.assertEqual(err["source"], "helie")
            self.assertTrue(err["text"].startswith("claude-swap n'a pas pu être lancé : "), err["text"])
            text = plain(ui.autoswitch(info(running=True, status=auto.status(), history=auto.history()), "T", None, True))
            self.assertIn("claude-swap n'a pas pu être lancé", text)
            self.assertNotIn("introuvable", text)
            self.assertEqual(self.trapped(), "")
            self.stopped(p)
        finally:
            os.environ.pop("HELIE_AUTOSWITCH_RETRY", None)

    def test_missing_cswap_says_so(self):
        os.environ["HELIE_AUTOSWITCH_RETRY"] = self.env["HELIE_AUTOSWITCH_RETRY"] = "5"
        try:
            gone = os.path.join(self.tmp, "gone")
            os.rename(self.cswap, gone)
            self.env["HELIE_CSWAP"] = self.cswap  # désigne un fichier qui n'existe plus
            auto.set_enabled(True)
            p = self.run_proc()
            self.assertTrue(wait_for(lambda: auto.status().get("state") == "waiting"))
            exit_ev = next(h for h in auto.history() if h["event"] == "helie-exit")
            self.assertTrue(exit_ev["missing"])
            self.assertEqual(auto.status()["lastError"], {"text": "claude-swap est introuvable sur cet ordinateur", "source": "helie", "ts": auto.status()["lastError"]["ts"]})
            text = plain(ui.autoswitch(info(running=True, status=auto.status(), history=auto.history()), "T", None, True))
            self.assertIn("claude-swap est introuvable sur cet ordinateur", text)
            self.assertNotIn("code None", text)
            self.assertNotIn("code )", text)
            self.assertEqual(self.trapped(), "")
            self.stopped(p)
        finally:
            os.environ.pop("HELIE_AUTOSWITCH_RETRY", None)

    def test_start_logs_run_output(self):
        env = {k: v for k, v in self.env.items() if k != "HELIE_CSWAP"}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertIsNone(auto.start())  # run refuse (dossier de test sans faux cswap) : sa raison va dans LOG
        self.assertIn("ne démarre pas", open(auto.RUNLOG).read())
        self.assertEqual(self.trapped(), "")

    def test_adopt_at(self):
        r = subprocess.run([sys.executable, os.path.join(ROOT, "accounts.py"), "adopt", "3", "--from", "1", "--at", "1765000000"],
                           env=self.env, capture_output=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        st = json.load(open(os.path.join(self.tmp, "switch-status.json")))
        self.assertEqual(st["started"], time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(1765000000)))
        self.assertTrue(st["auto"])

    def test_policies_with_fake_interpreter(self):
        got = auto.policies()
        self.assertEqual(got, {"1": {"priority": 0, "threshold": None}, "2": {"priority": 5, "threshold": 80.0},
                               "3": {"priority": 0, "threshold": 97.75}})
        self.assertEqual(auto.read_policies("/nonexistent/python"), None)
        with mock.patch.dict(os.environ, {"HELIE_CSWAP": os.path.join(self.tmp, "absent")}):
            self.assertIsNone(auto.policies())

    def test_save_only_strategy(self):
        auto.save(dict(TestSave.VALUES, strategy="weekly-first"), auto.settings(), {})
        writes = [c for c in self.calls() if c[1] in ("set", "unset") or c[0] in ("threshold", "priority")]
        self.assertEqual(writes, [["config", "set", "autoswitch.strategy", "weekly-first"]])

    def test_save_keeps_precision(self):
        json.dump({"autoswitch.threshold": 97.75, "autoswitch.strategy": "best"}, open(os.path.join(self.tmp, "settings.json"), "w"))
        ok, msgs = auto.save(dict(TestSave.VALUES, threshold="97,75"), auto.settings(), {})
        self.assertTrue(ok)
        self.assertEqual([c for c in self.calls() if c[1:2] == ["set"]], [])
        ok, msgs = auto.save(dict(TestSave.VALUES, threshold="97.8"), auto.settings(), {})
        self.assertIn(["config", "set", "autoswitch.threshold", "97.8"], self.calls())
        ok, msgs = auto.save(dict(TestSave.VALUES, threshold="96.123"), auto.settings(), {})
        self.assertIn(["config", "set", "autoswitch.threshold", "96.123"], self.calls())

    def test_partial_save_message(self):
        with mock.patch.object(auto, "number", side_effect=lambda t, lo, hi: float(str(t).replace(",", ".")) if t not in ("",) else None):
            ok, msgs = auto.save(dict(TestSave.VALUES, strategy="consume-first", threshold="120"), auto.settings(), {})
        self.assertFalse(ok)
        text = " ".join(msgs)
        self.assertIn("claude-swap a refusé le réglage « seuil » (claude-swap : hors bornes", text)


if __name__ == "__main__":
    unittest.main()


class TestLanguage(Base):
    """Le choix de la langue dans le front (POST /langue) : écrit le fichier « lang » du dossier de données du test,
    revient à la page d'où l'on vient (une adresse de ce site seulement), refuse une langue inconnue ou un jeton faux."""

    def post(self, form):
        h = _Handler("/langue", form)
        h.do_POST()
        return h.sent

    def test_choice(self):
        before = F.i18n.lang()
        with mock.patch.dict(os.environ, {"HELIE_DATA": self.tmp}):
            try:
                self.assertEqual(self.post({"langue": "en", "retour": "/p/x/", "token": F.TOKEN}), ("redirect", "/p/x/"))
                self.assertEqual(F.i18n.lang(), "en")
                with open(os.path.join(self.tmp, "lang"), encoding="utf-8") as f:
                    self.assertEqual(f.read().strip(), "en")
                for bad in ("//ailleurs.example/", "https://ailleurs.example/", "/\\ailleurs.example"):
                    self.assertEqual(self.post({"langue": "fr", "retour": bad, "token": F.TOKEN}), ("redirect", "/"), bad)
                self.assertEqual(self.post({"langue": "de", "token": F.TOKEN}), ("reply", 403))
                self.assertEqual(self.post({"langue": "fr"}), ("reply", 403))
            finally:
                F.i18n.set_lang(before, persist=False)


class TestLanguageBack(Base):
    """L'adresse de retour du choix de langue : ce site seulement, sans caractère qu'un navigateur retirerait
    (« /\\t/ailleurs » se lirait « //ailleurs ») ni saut de ligne qui ajouterait un en-tête."""

    def test_back(self):
        before = F.i18n.lang()
        with mock.patch.dict(os.environ, {"HELIE_DATA": self.tmp}):
            try:
                for bad in ("/\t/ailleurs.example", "/\r\nSet-Cookie: x=1", "/\n/ailleurs.example", "/é", "", "p/x"):
                    h = _Handler("/langue", {"langue": "fr", "retour": bad, "token": F.TOKEN})
                    h.do_POST()
                    self.assertEqual(h.sent, ("redirect", "/"), repr(bad))
                for good in ("/", "/p/Boutique/statistiques?periode=7", "/p/a-b_c.d/c/x%20y#fin"):
                    h = _Handler("/langue", {"langue": "fr", "retour": good, "token": F.TOKEN})
                    h.do_POST()
                    self.assertEqual(h.sent, ("redirect", good), repr(good))
            finally:
                F.i18n.set_lang(before, persist=False)

    def test_env_follows_choice(self):
        """Lancé avec HELIE_LANG, le front garde quand même le choix fait dans la page."""
        before = F.i18n.lang()
        with mock.patch.dict(os.environ, {"HELIE_DATA": self.tmp, "HELIE_LANG": "fr"}):
            try:
                F.i18n.set_lang("en")
                self.assertEqual(os.environ["HELIE_LANG"], "en")
                self.assertEqual(F.i18n._resolve(), "en")
                self.assertEqual([n for n in os.listdir(self.tmp) if n.startswith(".lang-")], [])  # pas de fichier temporaire laissé
            finally:
                F.i18n.set_lang(before, persist=False)
