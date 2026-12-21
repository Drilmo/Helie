"""Sûreté des processus : fichiers pid périmés, machines sans curl, un seul passage du superviseur, mesure du
processeur sous Linux, remplacement atomique par l'installeur."""
import contextlib
import fcntl
import http.server
import importlib.util
import io
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Programmes extérieurs que les scripts pourraient appeler : ici, des doublures qui ne font rien et échouent.
STUBS = ("launchctl", "systemctl", "tailscale", "caffeinate", "graphify", "claude", "gh", "cswap")


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


def shell_function(text, name):
    return re.search(r"^%s\(\) \{.*?^\}$" % name, text, re.M | re.S).group(0)


def wait_for(cond, timeout=20.0):
    end = time.time() + timeout
    while time.time() < end:
        got = cond()
        if got:
            return got
        time.sleep(0.05)
    return None


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


class Healthz(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("X-Coord-Front", "1")
        self.end_headers()

    def log_message(self, *args):
        pass


class Shell(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="helie-proc-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.stubs = os.path.join(self.tmp, "stubs")
        for name in STUBS:
            write(os.path.join(self.stubs, name), "#!/bin/sh\nexit 1\n")
            os.chmod(os.path.join(self.stubs, name), 0o755)
        self.data = os.path.join(self.tmp, "data")
        write(os.path.join(self.data, "config.env"), "FRONT_TAILSCALE='off'\n")
        self.env = {"HOME": os.path.join(self.tmp, "home"), "HELIE_DATA": self.data, "HELIE_LANG": "en",
                    "PATH": self.stubs + os.pathsep + os.environ["PATH"]}

    def spawn(self, args, **kw):
        p = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True, **kw)
        self.addCleanup(self.kill_group, p)
        return p

    def kill_group(self, p):
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            pass
        p.wait()

    def run_sh(self, script, *args, **kw):
        r = subprocess.run(["bash", script] + list(args), capture_output=True, text=True, timeout=60,
                           env=kw.get("env", self.env), cwd=kw.get("cwd", self.tmp))
        return r.returncode, r.stdout + r.stderr

    def path_without_curl(self):
        folder = os.path.join(self.tmp, "nocurl")
        os.makedirs(folder)
        for name in ("bash", "sh", "cat", "grep", "uname", "mkdir", "tr", "ps", "sleep", "dirname", "rm", "id", "nohup"):
            os.symlink(shutil.which(name), os.path.join(folder, name))
        os.symlink(sys.executable, os.path.join(folder, "python3"))
        return self.stubs + os.pathsep + folder

    def healthz_server(self):
        server = http.server.HTTPServer(("127.0.0.1", 0), Healthz)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server.server_address[1]

    # --- fichiers pid ----------------------------------------------------------
    def test_front_stop_spares_a_stranger_and_stops_the_front(self):
        pidfile = os.path.join(self.data, "front.pid")
        stranger = self.spawn(["sleep", "60"])
        write(pidfile, "%d\n" % stranger.pid)
        rc, out = self.run_sh(os.path.join(ROOT, "front.sh"), "stop")
        self.assertEqual(rc, 0, out)
        self.assertIsNone(stranger.poll())
        ours = self.spawn([sys.executable, "-c", "import time; time.sleep(60)", "/a path/front.py"])
        write(pidfile, "%d\n" % ours.pid)
        rc, out = self.run_sh(os.path.join(ROOT, "front.sh"), "stop")
        self.assertEqual(rc, 0, out)
        self.assertIsNotNone(wait_for(lambda: ours.poll() is not None))

    def project(self, name):
        root = os.path.join(self.tmp, name)
        coord = os.path.join(root, "coord")
        write(os.path.join(coord, "watch.sh"), read("templates", "coord", "watch.sh"))
        write(os.path.join(coord, "i18n.sh"), read("i18n.sh"))  # le bash 3.2 de macOS s'arrête s'il manque
        write(os.path.join(coord, "overview.py"), "")
        write(os.path.join(coord, "config.env"), "COORD_DIR='%s'\nWATCH_INTERVAL='1'\nFRONT='off'\n" % coord)
        return root

    def supervisor_says(self, root):
        rc, out = self.run_sh(os.path.join(root, "coord", "watch.sh"), "status")
        self.assertEqual(rc, 0, out)
        return out.split("\n")[0]

    def test_supervisor_pid_must_be_this_projects_watch(self):
        root, other = self.project("my project"), self.project("other project")
        pidfile = os.path.join(root, "coord", "watch.pid")

        stranger = self.spawn(["sleep", "60"])
        write(pidfile, "%d\n" % stranger.pid)
        self.assertEqual(self.supervisor_says(root), "Supervisor stopped.")
        rc, out = self.run_sh(os.path.join(root, "coord", "watch.sh"), "stop")
        self.assertEqual(rc, 0, out)
        self.assertIsNone(stranger.poll())

        def started(folder, script, **kw):
            path = os.path.join(folder, "coord", "watch.pid")
            write(path, "")
            p = self.spawn(["bash", script, "run"], env=self.env, **kw)
            self.assertIsNotNone(wait_for(lambda: open(path).read().strip() == str(p.pid)))
            return p

        foreign = started(other, os.path.join(other, "coord", "watch.sh"))
        write(pidfile, "%d\n" % foreign.pid)
        self.assertEqual(self.supervisor_says(root), "Supervisor stopped.")

        ours = started(root, os.path.join(root, "coord", "watch.sh"))
        self.assertEqual(self.supervisor_says(root), "Supervisor running (PID %d)." % ours.pid)
        self.kill_group(ours)

        relative = started(root, "coord/watch.sh", cwd=root)
        self.assertEqual(self.supervisor_says(root), "Supervisor running (PID %d)." % relative.pid)

    # --- sans curl -------------------------------------------------------------
    def test_front_answers_without_curl(self):
        port = self.healthz_server()
        write(os.path.join(self.data, "config.env"), "FRONT_TAILSCALE='off'\nFRONT_PORT='%d'\n" % port)
        env = dict(self.env, PATH=self.path_without_curl(), http_proxy="http://127.0.0.1:1")
        rc, out = self.run_sh(os.path.join(ROOT, "front.sh"), "status", env=env)
        self.assertEqual(rc, 0, out)
        self.assertIn("Front running on this computer", out)

    def test_installer_front_here_without_curl(self):
        port = self.healthz_server()
        write(os.path.join(self.data, "config.env"), "FRONT_PORT='%d'\n" % port)
        write(os.path.join(self.data, "front.pid"), "%d\n" % os.getpid())
        script = os.path.join(self.tmp, "here.sh")
        write(script, "set -euo pipefail\nFRONT_DIR='%s'\n%s\nfront_here\n"
              % (self.data, shell_function(read("install-coordinator.sh"), "front_here")))
        env = dict(self.env, PATH=self.path_without_curl())
        rc, out = self.run_sh(script, env=env)
        self.assertEqual(rc, 0, out)

    # --- front sans launchd -----------------------------------------------------
    def test_front_starts_in_its_own_session(self):
        app = os.path.join(self.tmp, "app")
        write(os.path.join(app, "front.sh"), read("front.sh"))
        write(os.path.join(app, "i18n.sh"), read("i18n.sh"))
        write(os.path.join(app, "front.py"), "\n".join([
            "import http.server, sys",
            "class H(http.server.BaseHTTPRequestHandler):",
            "    def do_GET(self):",
            "        self.send_response(200); self.send_header('X-Coord-Front', '1'); self.end_headers()",
            "http.server.HTTPServer(('127.0.0.1', int(sys.argv[1])), H).serve_forever()", ""]))
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        write(os.path.join(self.data, "config.env"), "FRONT_TAILSCALE='off'\nFRONT_PORT='%d'\n" % port)
        pidfile = os.path.join(self.data, "front.pid")

        def stop():
            try:
                os.kill(int(open(pidfile).read()), signal.SIGKILL)
            except (OSError, ValueError):
                pass
        self.addCleanup(stop)
        # La sortie va dans un fichier : un tube resterait ouvert tant que le front tourne.
        with open(os.path.join(self.tmp, "out"), "w+") as out:
            rc = subprocess.run(["bash", os.path.join(app, "front.sh"), "start"], env=self.env, stdout=out,
                                stderr=out, stdin=subprocess.DEVNULL, timeout=60).returncode
            out.seek(0)
            self.assertEqual(rc, 0, out.read())
        pid = int(open(pidfile).read())
        self.assertEqual(os.getsid(pid), pid)


class InstallerWrites(unittest.TestCase):
    def test_temporary_file_is_next_to_the_target_and_never_left(self):
        text = read("install-coordinator.sh")
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "out")
            os.makedirs(out)
            seen = os.path.join(tmp, "seen")
            script = "\n".join([
                "set -euo pipefail", "FRONT_BIN_DIR=/nowhere", "t() { :; }", "render() { cat; }",
                'mv() { printf "%%s\\n" "$1" >> "%s"; command mv "$@"; }' % seen,
                shell_function(text, "same_file"), shell_function(text, "put"), shell_function(text, "tool"),
                'cd "%s"' % out,
                "echo a | tool t.sh", "echo b | tool t.sh", "echo b | tool t.sh",
                "echo a | put p.txt", "echo b | put p.txt", "echo a | put p.txt", ""])
            r = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(sorted(os.listdir(out)), ["p.txt", "p.txt.new", "t.sh"])
            with open(seen) as f:
                sources = f.read().split()
            self.assertEqual(len(sources), 4)
            for source in sources:
                self.assertRegex(source, r"^(t\.sh|p\.txt)\.\w{6}$")
            for name in os.listdir(out):
                self.assertEqual(os.stat(os.path.join(out, name)).st_mode & 0o777, 0o644, name)


def load_front():
    with tempfile.TemporaryDirectory() as data, mock.patch.dict(os.environ, {"HELIE_DATA": data, "HELIE_LANG": "en"}):
        spec = importlib.util.spec_from_file_location("front_safety", os.path.join(ROOT, "front.py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module


def overview():
    ns = {"__name__": "overview_test"}
    exec(compile(read("templates", "coord", "overview.py"), "overview.py", "exec"), ns)
    return ns


class OnePass(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.coord = os.path.join(tmp.name, "data")
        write(os.path.join(self.root, "coord", "config.env"), "COORD_DIR='%s'\n" % self.coord)
        os.makedirs(self.coord)
        self.ns = overview()

    def held(self):
        f = open(os.path.join(self.coord, "overview.lock"), "a")
        self.addCleanup(f.close)
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return f

    def test_a_second_pass_leaves_without_doing_anything(self):
        self.held()
        self.ns["PASS_WAIT"] = 0.2
        self.ns["pending_asks"] = mock.Mock(side_effect=AssertionError("a second pass ran"))
        self.ns["run"] = mock.Mock(side_effect=AssertionError("a program was launched"))
        with mock.patch.object(sys, "argv", ["overview.py", self.root]), mock.patch.dict(os.environ):
            self.assertIsNone(self.ns["main"]())
        self.assertEqual(os.listdir(self.coord), ["overview.lock"])

    def test_a_refused_clean_says_so_and_the_front_does_not_blame_claude(self):
        front = load_front()
        self.held()
        self.ns["PASS_WAIT"] = 0.2
        with mock.patch.object(sys, "argv", ["overview.py", self.root, "--clean", "alice"]), mock.patch.dict(os.environ), \
                contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as stop:
            self.ns["main"]()
        self.assertEqual(stop.exception.code, front.CLEAN_BUSY)
        with mock.patch.object(front, "find_session", lambda *a, **k: {"name": "alice"}), \
                mock.patch.object(front, "activity_of", lambda s: "idle"), \
                mock.patch.object(front, "sessions", lambda **k: []), \
                mock.patch.object(front, "run_script", lambda *a, **k: (stop.exception.code, "")):
            done, why = front.delete_child(self.root, self.coord, "alice")
        self.assertFalse(done)
        self.assertNotIn("Claude Code", why)

    def test_it_waits_for_the_other_pass_and_launched_programs_do_not_keep_the_lock(self):
        first = self.held()
        release = threading.Timer(0.3, first.close)
        release.start()
        self.addCleanup(release.cancel)
        lock = self.ns["lock_pass"](self.coord)
        self.assertIsNotNone(lock)
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        lock.close()
        self.held()  # lèverait si le programme lancé avait hérité du verrou


class Processor(unittest.TestCase):
    def test_stat_names_with_spaces_and_parentheses(self):
        with tempfile.TemporaryDirectory() as proc:
            write(os.path.join(proc, "42", "stat"), "42 (a) b (c d) S 7 42 42 0 -1 0 0 0 0 0 150 50 9 9 20 0\n")
            write(os.path.join(proc, "self", "stat"), "ignored")
            self.assertEqual(overview()["proc_ticks"](proc), {42: (7, 200)})

    def test_linux_use_is_measured_over_the_tree_now(self):
        ns = overview()
        hz = os.sysconf("SC_CLK_TCK")
        # 10 a beaucoup calculé autrefois et dort ; son enfant 11 calcule en ce moment ; 12 est apparu entre les deux
        readings = [{10: (1, 500 * hz), 11: (10, 0)}, {10: (1, 500 * hz), 11: (10, hz // 2), 12: (11, hz // 10)}]
        ns["proc_ticks"] = lambda: readings.pop(0)
        with mock.patch.object(ns["sys"], "platform", "linux"), mock.patch.object(ns["time"], "sleep"), \
                mock.patch.object(ns["time"], "monotonic", side_effect=[100.0, 101.0]):
            self.assertAlmostEqual(ns["cpu_of"](10), 60.0, delta=2)
            self.assertAlmostEqual(ns["cpu_of"](12), 10.0, delta=1)

    @unittest.skipUnless(sys.platform.startswith("linux"), "/proc")
    def test_a_process_that_stopped_computing_is_idle(self):
        child = subprocess.Popen([sys.executable, "-c", "import time\nwhile time.process_time() < 1: pass\n"
                                  "print('done', flush=True)\ntime.sleep(60)"], stdout=subprocess.PIPE)
        self.addCleanup(child.wait)
        self.addCleanup(child.stdout.close)
        self.addCleanup(child.kill)
        self.assertEqual(child.stdout.readline().strip(), b"done")
        self.assertLess(overview()["cpu_of"](child.pid), 3.0)


if __name__ == "__main__":
    unittest.main()
