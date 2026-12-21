"""service.sh, les unités « systemd --user » : ce qu'il écrit (partout), puis une vraie unité (Linux seulement, et à la
demande : HELIE_TEST_SYSTEMD=1). La vraie unité porte un nom propre à cet essai et lance un faux programme : aucune
installation, aucun front et aucune session ne peuvent être touchés."""
import os
import shutil
import signal
import subprocess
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
        self.assertIn('ExecStart=/bin/bash "/x/a b %%h $$HOME $${X} \\"q\\" é \\\\z/front.sh" run', lines)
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
        _unit, first = self.write(SSH_AUTH_SOCK="/run/user/1000/keyring/ssh")
        self.assertIn('Environment="SSH_AUTH_SOCK=/run/user/1000/keyring/ssh"', first)
        # relancé par le front ou par une unité : pas de terminal
        _unit, again = self.write(PATH=os.environ["PATH"] + ":/short", INVOCATION_ID="x")
        self.assertEqual(again, first)
        master, slave = os.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        _unit, typed = self.write(stdin=slave, PATH=short)
        self.assertIn('Environment="PATH=%s"' % short, typed)
        self.assertNotIn("SSH_AUTH_SOCK", typed)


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

        r = sh('svc_ok; svc_stop "$1"; ! svc_known "$1" && [ ! -e "$SVC_DIR/$1.service" ]'
               ' && [ ! -e "$SVC_DIR/$1.service.d" ] && [ ! -e "$SVC_DIR/default.target.wants/$1.service" ]', self.unit)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists("/proc/%d/cmdline" % third) and open("/proc/%d/cmdline" % third).read())
        self.assert_session(session)


if __name__ == "__main__":
    unittest.main()
