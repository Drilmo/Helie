"""service.sh, les unités « systemd --user » : ce qu'il écrit (partout), puis une vraie unité (Linux seulement, et à la
demande : HELIE_TEST_SYSTEMD=1). La vraie unité porte un nom propre à cet essai et lance un faux programme : aucune
installation, aucun front et aucune session ne peuvent être touchés."""
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVICE = os.path.join(ROOT, "service.sh")
# Tout ce qu'un chemin peut porter et que systemd interpréterait.
ODD = 'a b %h $HOME ${X} "q" é \\z'


def sh(code, *args, **kw):
    """Lance du bash avec service.sh chargé ; les arguments arrivent en $1, $2…"""
    kw.setdefault("stdin", subprocess.DEVNULL)
    return subprocess.run(["bash", "-c", '. "$0" || exit 99\n' + code, SERVICE] + list(args),
                          capture_output=True, text=True, timeout=60, **kw)


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class UnitText(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="helie-unit-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.unit = os.path.join(self.tmp, ".config", "systemd", "user", "u.service")
        self.dropin = self.unit + ".d/environment.conf"

    def write(self, stdin=subprocess.DEVNULL, **env):
        env = dict({"HOME": self.tmp, "PATH": os.environ["PATH"]}, **env)
        r = sh('svc_write u "$1" "$2"', "/x/%s/front.sh" % ODD, "/x/%s/front.log" % ODD, env=env, stdin=stdin)
        self.assertEqual(r.returncode, 0, r.stderr)
        return read(self.unit), read(self.dropin)

    def test_unit(self):
        unit, _env = self.write()
        lines = unit.split("\n")
        # Sans elle, chaque relance tuerait les sessions Claude de l'utilisateur.
        self.assertIn("KillMode=process", lines)
        for line in ("Restart=always", "RestartSec=10", "StartLimitIntervalSec=0", "OOMPolicy=continue",
                     "WantedBy=default.target"):
            self.assertIn(line, lines)
        self.assertLess(lines.index("StartLimitIntervalSec=0"), lines.index("[Service]"))
        self.assertIn("ExecStart=/bin/sh -c 'test -f \"$$0\" || { sleep 30; exit 1; }; exec /bin/bash \"$$0\" run' "
                      '"/x/a b %%h $$HOME $${X} \\"q\\" é \\\\z/front.sh"', lines)
        self.assertIn('StandardOutput=append:/x/a b %%h $HOME ${X} "q" é \\z/front.log', lines)
        self.assertIn("# script: /x/%s/front.sh" % ODD, lines)

    def test_environment(self):
        _unit, env = self.write(HTTPS_PROXY='http://me:p%a$s"s\\@proxy:3128', SSH_AUTH_SOCK="/tmp/ssh-x/agent",
                                HELIE_UNRELATED="no", no_proxy="localhost")
        self.assertIn('Environment="HTTPS_PROXY=http://me:p%%a$s\\"s\\\\@proxy:3128"', env)
        self.assertIn('Environment="no_proxy=localhost"', env)
        self.assertNotIn("SSH_AUTH_SOCK", env)  # hors de /run/user : il ne dure pas
        self.assertNotIn("HELIE_UNRELATED", env)
        self.assertEqual(os.stat(self.dropin).st_mode & 0o777, 0o600)

    def test_only_a_terminal_replaces_the_environment(self):
        short = "/usr/bin:/bin"
        # aucun des deux PATH ne trouve claude : le terminal remplace
        before = os.path.dirname(shutil.which("python3")) + ":" + short
        _unit, first = self.write(PATH=before, SSH_AUTH_SOCK="/run/user/1000/keyring/ssh")
        self.assertIn('Environment="SSH_AUTH_SOCK=/run/user/1000/keyring/ssh"', first)
        # relancé par le front ou par une unité : pas de terminal
        _unit, again = self.write(PATH=before + ":/short", INVOCATION_ID="x")
        self.assertEqual(again, first)
        _unit, typed = self.write(stdin=self.terminal(), PATH=short)
        self.assertIn('Environment="PATH=%s"' % short, typed)
        self.assertNotIn("SSH_AUTH_SOCK", typed)

    def terminal(self):
        master, slave = os.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        return slave

    def test_a_terminal_without_claude_keeps_the_environment(self):
        bin_ = os.path.join(self.tmp, 'bin %h "q" \\z')
        os.makedirs(bin_)
        claude = os.path.join(bin_, "claude")
        with open(claude, "w", encoding="utf-8") as f:
            f.write("#!/bin/sh\n")
        os.chmod(claude, 0o755)
        python = os.path.dirname(shutil.which("python3"))
        full = os.pathsep.join([bin_, python, "/usr/bin", "/bin"])
        poor = os.pathsep.join([python, "/usr/bin", "/bin"])
        if shutil.which("claude", path=poor):
            self.skipTest("claude is installed next to python3")
        _unit, first = self.write(PATH=full, HTTPS_PROXY="http://proxy:3128")
        _unit, again = self.write(stdin=self.terminal(), PATH=poor)
        self.assertEqual(again, first)

    def test_claude_in_its_usual_folder_is_added_to_the_path(self):
        local = os.path.join(self.tmp, ".local", "bin")
        os.makedirs(local)
        with open(os.path.join(local, "claude"), "w", encoding="utf-8") as f:
            f.write("#!/bin/sh\n")
        os.chmod(os.path.join(local, "claude"), 0o755)
        poor = os.pathsep.join([os.path.dirname(shutil.which("python3")), "/usr/bin", "/bin"])
        if shutil.which("claude", path=poor):
            self.skipTest("claude is installed next to python3")
        _unit, env = self.write(stdin=self.terminal(), PATH=poor)
        self.assertIn('Environment="PATH=%s:%s"' % (poor, local), env)

    def test_a_script_that_is_gone_frees_the_unit(self):
        self.write()
        here = os.path.join(self.tmp, "here.sh")
        open(here, "w").close()
        for script, code in ((here, 1), (here + ".gone", 0)):
            with open(self.unit, "w", encoding="utf-8") as f:
                f.write("# script: %s\n" % script)
            self.assertEqual(sh('svc_names "$1" /elsewhere/run.sh', self.unit).returncode, code, script)


class Unreachable(unittest.TestCase):
    """« systemctl --user » muet alors que l'unité du projet est sur disque : rien n'est touché."""

    def test_start_stop_restart_refuse(self):
        tmp = os.path.realpath(tempfile.mkdtemp(prefix="helie-mute-"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        coord = os.path.join(tmp, "coord")
        units = os.path.join(tmp, ".config", "systemd", "user")
        os.makedirs(coord)
        os.makedirs(units)
        shutil.copy(os.path.join(ROOT, "templates", "coord", "watch.sh"), coord)
        shutil.copy(SERVICE, coord)
        for name, body in (("uname", "echo Linux"), ("systemctl", "exit 1"), ("timeout", 'shift; exec "$@"'),
                           ("nohup", 'touch "$HOME/launched"')):
            path = os.path.join(tmp, name)
            with open(path, "w", encoding="utf-8") as f:
                f.write("#!/bin/sh\n%s\n" % body)
            os.chmod(path, 0o755)
        with open(os.path.join(coord, "config.env"), "w", encoding="utf-8") as f:
            f.write("PROJECT_NAME=p\nCOORD_DIR='%s'\nAUTOSTART=on\nFRONT=off\n" % tmp)
        with open(os.path.join(units, "helie-watch-p.service"), "w", encoding="utf-8") as f:
            f.write("# script: %s/watch.sh\n" % coord)
        env = {"HOME": tmp, "PATH": tmp + os.pathsep + os.environ["PATH"], "SVC_BOOTED": tmp}

        def watch(action):
            return subprocess.run(["bash", os.path.join(coord, "watch.sh"), action], env=env, capture_output=True,
                                  text=True, timeout=30, stdin=subprocess.DEVNULL)

        for action in ("start", "stop"):
            r = watch(action)
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("systemd is not answering", r.stderr)
        self.assertIn("unknown", watch("status").stdout)
        self.assertFalse(os.path.exists(os.path.join(tmp, "launched")))
        self.assertTrue(os.path.exists(os.path.join(units, "helie-watch-p.service")))
        env["SVC_BOOTED"] = os.path.join(tmp, "none")  # systemd ne dirige pas cette machine : lancement simple
        r = watch("stop")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class Lock(unittest.TestCase):
    def test_a_lock_that_cannot_be_taken_stops_nothing(self):
        tmp = tempfile.mkdtemp(prefix="helie-lock-")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        for name in ("flock", "timeout"):
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write("#!/bin/sh\nexit 0\n")
            os.chmod(os.path.join(tmp, name), 0o755)
        env = {"HOME": tmp, "PATH": tmp + os.pathsep + os.environ["PATH"]}
        for folder in (os.path.join(tmp, "missing"), tmp, ""):
            r = sh('set -euo pipefail; SVC_OK=yes; XDG_RUNTIME_DIR="$1"; svc_lock u; echo on; echo seen >&2; svc_unlock',
                   folder, env=env)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "on\n", "seen\n"), folder)
        self.assertTrue(os.path.exists(os.path.join(tmp, "u.lock")))


class PublishLoop(unittest.TestCase):
    def test_ends_with_its_front(self):
        tmp = os.path.realpath(tempfile.mkdtemp(prefix="helie-loop-"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        shutil.copy(os.path.join(ROOT, "front.sh"), tmp)
        calls = os.path.join(tmp, "calls")
        with open(os.path.join(tmp, "front.py"), "w", encoding="utf-8") as f:
            f.write("import time\ntime.sleep(60)\n")
        # Tailscale jamais connecté : la boucle réessaie ; « sleep » raccourci pour ne pas attendre 20 s.
        for name, body in (("tailscale", 'echo x >> "%s"; echo "{}"' % calls), ("sleep", "exec /bin/sleep 0.1")):
            path = os.path.join(tmp, name)
            with open(path, "w", encoding="utf-8") as f:
                f.write("#!/bin/sh\n%s\n" % body)
            os.chmod(path, 0o755)
        env = {"HOME": tmp, "HELIE_DATA": os.path.join(tmp, "data"), "PATH": tmp + os.pathsep + os.environ["PATH"]}
        front = subprocess.Popen(["bash", os.path.join(tmp, "front.sh"), "run"], env=env, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        self.addCleanup(front.wait)
        self.addCleanup(front.kill)

        def count():
            return len(read(calls)) if os.path.exists(calls) else 0

        end = time.time() + 20
        while count() < 4 and time.time() < end:
            time.sleep(0.1)
        self.assertGreaterEqual(count(), 4)  # tant que le front vit, elle réessaie
        os.remove(os.path.join(tmp, "data", "front.pid"))  # arrêté ou remplacé
        time.sleep(1.5)
        before = count()
        time.sleep(1)
        self.assertEqual(count(), before)


class StopWhilePublishing(unittest.TestCase):
    def test_a_stopped_front_is_not_left_published(self):
        tmp = os.path.realpath(tempfile.mkdtemp(prefix="helie-publish-"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        shutil.copy(os.path.join(ROOT, "front.sh"), tmp)
        with open(os.path.join(tmp, "front.py"), "w", encoding="utf-8") as f:
            f.write("import time\ntime.sleep(60)\n")
        calls = os.path.join(tmp, "calls")
        # Tailscale connecté, port libre, et « serve --bg » qui prend deux secondes
        fake = """#!/bin/sh
case "$1 $2" in
  "status --json") echo '{"BackendState":"Running","Self":{"DNSName":"m.x.ts.net."}}' ;;
  "serve status") echo '{}' ;;
  "serve --bg") echo asked >> "%s"; sleep 2; echo published >> "%s" ;;
  *) case "$*" in *off) echo off >> "%s" ;; esac ;;
esac
""" % (calls, calls, calls)
        with open(os.path.join(tmp, "tailscale"), "w", encoding="utf-8") as f:
            f.write(fake)
        os.chmod(os.path.join(tmp, "tailscale"), 0o755)
        env = {"HOME": tmp, "HELIE_DATA": os.path.join(tmp, "data"), "PATH": tmp + os.pathsep + os.environ["PATH"]}
        front = subprocess.Popen(["bash", os.path.join(tmp, "front.sh"), "run"], env=env, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        self.addCleanup(front.wait)
        self.addCleanup(front.kill)

        def said():
            return read(calls).split() if os.path.exists(calls) else []

        end = time.time() + 20
        while "asked" not in said() and time.time() < end:
            time.sleep(0.05)
        self.assertEqual(said(), ["asked"])
        front.kill()
        os.remove(os.path.join(tmp, "data", "front.pid"))  # ce que fait « stop »
        end = time.time() + 20
        while "off" not in said() and time.time() < end:
            time.sleep(0.1)
        self.assertEqual(said(), ["asked", "published", "off"])


class MissingFiles(unittest.TestCase):
    def test_front_sh_goes_on_without_its_neighbours(self):
        # bash 3.2 (macOS) s'arrêtait sans rien dire sur « . » d'un fichier absent, sous « set -e ».
        tmp = tempfile.mkdtemp(prefix="helie-alone-")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        shutil.copy(os.path.join(ROOT, "front.sh"), tmp)
        env = {"HOME": tmp, "HELIE_DATA": os.path.join(tmp, "data"), "PATH": os.environ["PATH"]}
        r = subprocess.run(["bash", os.path.join(tmp, "front.sh"), "forget", "p"], env=env, capture_output=True,
                           text=True, timeout=30, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("removed from the front", r.stdout)


class DeletedProject(unittest.TestCase):
    def test_its_unit_is_removed_too(self):
        tmp = tempfile.mkdtemp(prefix="helie-deleted-")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        data = os.path.join(tmp, "data")
        os.makedirs(data)
        root = os.path.join(tmp, "gone")
        with open(os.path.join(data, "projects.tsv"), "w", encoding="utf-8") as f:
            f.write("p\t\t%s\n" % root)
        code = ("import sys, front\ncalls = []\nfront.run_script = lambda cmd, *a, **k: calls.append(cmd) or (0, '')\n"
                "front.sessions = lambda **k: None\nsys.platform = 'linux'\nfront.delete_project('p', False)\n"
                "print(calls[0][-1])\n")
        env = dict(os.environ, HOME=tmp, HELIE_DATA=data, PYTHONPATH=ROOT)
        r = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.stdout.strip(), os.path.join(root, "coord", "watch.sh"), r.stderr)


class TakenPort(unittest.TestCase):
    def test_one_line(self):
        tmp = tempfile.mkdtemp(prefix="helie-port-")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            s.listen()
            env = dict(os.environ, HOME=tmp, HELIE_DATA=os.path.join(tmp, "data"))
            r = subprocess.run([sys.executable, os.path.join(ROOT, "front.py"), str(s.getsockname()[1])], env=env,
                               capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertEqual(len(r.stderr.strip().split("\n")), 1, r.stderr)
        self.assertIn("port", r.stderr)


class LingerHint(unittest.TestCase):
    def test_said_only_over_ssh_without_linger(self):
        tmp = tempfile.mkdtemp(prefix="helie-linger-")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        for name, body in (("uname", "echo Linux"), ("systemctl", "exit 0"), ("timeout", 'shift; exec "$@"'),
                           ("loginctl", 'echo "Linger=$LINGER"')):
            path = os.path.join(tmp, name)
            with open(path, "w", encoding="utf-8") as f:
                f.write("#!/bin/sh\n%s\n" % body)
            os.chmod(path, 0o755)

        def said(**env):
            env = dict({"HOME": tmp, "PATH": tmp + os.pathsep + os.environ["PATH"]}, **env)
            r = sh('t() { local f="$1"; shift; printf -- "$f\\n" "$@"; }; svc_linger_hint', env=env)
            self.assertEqual(r.returncode, 0, r.stderr)
            return r.stdout

        self.assertIn('loginctl enable-linger "$USER"', said(SSH_CONNECTION="x", LINGER="no"))
        self.assertEqual(said(SSH_CONNECTION="x", LINGER="yes"), "")
        self.assertEqual(said(LINGER="no"), "")  # sur un bureau, rien


def real_systemd():
    return os.environ.get("HELIE_TEST_SYSTEMD") == "1" and sh("svc_ok").returncode == 0


FAKE = r"""
import os, subprocess, sys, time
here = os.path.dirname(os.path.abspath(__file__))
note = os.path.join(here, "session.pid")


def alive(path):
    try:
        os.kill(int(open(path).read()), 0)
        return True
    except (OSError, ValueError):
        return False


if not alive(note):  # comme une session Claude : lancée à part, mais dans le cgroup de l'unité
    s = subprocess.Popen(["sleep", "300"], start_new_session=True, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    with open(note, "w") as f:
        f.write(str(s.pid))
while True:
    ask = os.path.join(here, "ask-restart")
    if os.path.exists(ask):  # la mise à jour depuis la page : un enfant relance sa propre unité, puis continue
        os.remove(ask)
        subprocess.Popen(["bash", "-c", '. "$0"; svc_start "$1" "$2" "$3" && sleep 1 && touch "$4"'] + sys.argv[1:5]
                         + [os.path.join(here, "done")], start_new_session=True)
    time.sleep(0.1)
"""


@unittest.skipUnless(real_systemd(), "needs « systemctl --user » and HELIE_TEST_SYSTEMD=1")
class RealUnit(unittest.TestCase):
    def setUp(self):
        self.unit = "helie-test-%d" % os.getpid()
        self.tmp = tempfile.mkdtemp(prefix="helie-systemd-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.dir = os.path.join(self.tmp, ODD)
        os.makedirs(self.dir)
        self.script = os.path.join(self.dir, "run.sh")
        self.log = os.path.join(self.dir, "run.log")
        with open(os.path.join(self.dir, "fake.py"), "w", encoding="utf-8") as f:
            f.write(FAKE)
        with open(self.script, "w", encoding="utf-8") as f:
            f.write('here="$(dirname "$0")"\necho $$ > "$here/front.pid"\necho started\n'
                    'exec python3 "$here/fake.py" \'%s\' \'%s\' "$0" "$here/run.log"\n' % (SERVICE, self.unit))
        self.addCleanup(self.clean)

    def clean(self):
        sh('svc_ok; svc_stop "$1"', self.unit)
        pid = self.number("session.pid")
        if pid:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass

    def number(self, name):
        try:
            return int(read(os.path.join(self.dir, name)))
        except (OSError, ValueError):
            return 0

    def systemctl(self, prop):
        return sh('svc_ok; systemctl --user show -p "$2" --value "$1.service"', self.unit, prop).stdout.strip()

    def settled(self, but=0):
        """Le MainPID, une fois que le fichier pid le désigne (et qu'il n'est plus « but »)."""
        end = time.time() + 40
        while time.time() < end:
            pid = int(self.systemctl("MainPID") or 0)
            if pid and pid != but and pid == self.number("front.pid") and self.number("session.pid"):
                return pid
            time.sleep(0.2)
        self.fail("the unit did not come back: " + read(self.log))

    def assert_session(self, pid):
        time.sleep(1)  # le temps qu'un nouveau programme en lance une autre, si la sienne avait disparu
        self.assertEqual(self.number("session.pid"), pid)
        with open("/proc/%d/stat" % pid) as f:
            self.assertNotEqual(f.read().rsplit(")", 1)[1].split()[0], "Z")

    def test_life_of_a_unit(self):
        r = sh('svc_ok && svc_start "$1" "$2" "$3" && svc_ours "$1" "$2" && svc_live "$1"',
               self.unit, self.script, self.log)
        self.assertEqual(r.returncode, 0, r.stderr)
        first = self.settled()
        session = self.number("session.pid")
        with open("/proc/%d/cgroup" % session) as f:
            self.assertIn(self.unit, f.read())
        self.assertIn("started", read(self.log))
        self.assertEqual(sh('svc_ok; svc_ours "$1" /elsewhere/run.sh', self.unit).returncode, 1)

        # d'abord la relance demandée de l'intérieur : c'est elle qui montre un mauvais KillMode
        open(os.path.join(self.dir, "ask-restart"), "w").close()
        second = self.settled(but=first)
        self.assert_session(session)
        end = time.time() + 20
        while not os.path.exists(os.path.join(self.dir, "done")) and time.time() < end:
            time.sleep(0.2)
        self.assertTrue(os.path.exists(os.path.join(self.dir, "done")), "the caller of the restart was killed")

        os.kill(second, signal.SIGKILL)
        third = self.settled(but=second)
        self.assert_session(session)

        r = sh('svc_ok; svc_start "$1-old" "$3" "$4" && svc_others "$3" "$2" && ! svc_known "$1-old" && svc_live "$2"'
               # l'ancienne a réécrit le fichier pid : on relance la nôtre pour qu'il la désigne
               ' && svc_start "$2" "$3" "$4"',
               self.unit, self.unit, self.script, self.log)
        self.assertEqual(r.returncode, 0, r.stderr)
        third = self.settled()

        # script absent (projet déplacé, disque pas encore monté) : l'unité attend sans boucler, et revient avec lui
        r = sh('svc_ok; sed -i "s/sleep 30/sleep 2/;s/^RestartSec=.*/RestartSec=1/" "$SVC_DIR/$1.service"'
               ' && systemctl --user daemon-reload', self.unit)
        self.assertEqual(r.returncode, 0, r.stderr)
        os.rename(self.script, self.script + ".moved")
        os.kill(third, signal.SIGKILL)
        time.sleep(8)
        self.assertIn(self.systemctl("ActiveState"), ("active", "activating"))
        self.assertEqual(self.number("front.pid"), third)  # rien n'a démarré
        self.assertLess(int(self.systemctl("NRestarts")), 8)
        self.assertEqual(sh('svc_ok; svc_ours "$1" /elsewhere/run.sh', self.unit).returncode, 0)
        os.rename(self.script + ".moved", self.script)
        third = self.settled(but=third)
        self.assert_session(session)

        r = sh('svc_ok; svc_stop "$1"; ! svc_known "$1" && [ ! -e "$SVC_DIR/$1.service" ]'
               ' && [ ! -e "$SVC_DIR/$1.service.d" ] && [ ! -e "$SVC_DIR/default.target.wants/$1.service" ]', self.unit)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists("/proc/%d/cmdline" % third) and open("/proc/%d/cmdline" % third).read())
        self.assert_session(session)


if __name__ == "__main__":
    unittest.main()
