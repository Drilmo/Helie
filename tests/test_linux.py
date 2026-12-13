"""Linux support: systemd user units instead of launchd, and the macOS-only corners degrade cleanly.

A fake ``uname`` (Linux) and a fake ``systemctl --user`` (state in a temp folder, services really
started from their unit file) stand in for systemd, so this runs on macOS CI too: no real user
manager, no real account, no network. The supervisor script is the copy embedded in the installer,
as installed for real (``coord/watch.sh`` only exists there).
"""
import importlib.util
import pathlib
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import i18n  # noqa: E402

FAKE_SYSTEMCTL = r'''
import os, shlex, signal, subprocess, sys, time
state = os.environ["FAKE_STATE"]
os.makedirs(state, exist_ok=True)
with open(os.path.join(state, "calls.log"), "a") as f:
    f.write(" ".join(sys.argv[1:]) + "\n")
args = [a for a in sys.argv[1:] if a != "--user"]
cmd = args[0] if args else ""
units = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.environ["HOME"], ".config"), "systemd", "user")

def pidfile(name):
    return os.path.join(state, name + ".pid")

def alive(name):
    try:
        os.kill(int(open(pidfile(name)).read().strip()), 0)
        return True
    except Exception:
        return False

def spawn(name):
    env = dict(os.environ)
    cwd, exe = None, None
    for line in open(os.path.join(units, name), encoding="utf-8"):
        if line.startswith("ExecStart="):
            exe = shlex.split(line.split("=", 1)[1])
        elif line.startswith("WorkingDirectory="):
            cwd = line.split("=", 1)[1].strip().replace("%%", "%")
        elif line.startswith("Environment=") and "=" in line[12:]:
            k, v = line[12:].strip().split("=", 1)
            env[k] = v.replace("%%", "%")
    p = subprocess.Popen(exe, cwd=cwd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    open(pidfile(name), "w").write(str(p.pid))

def kill(name):
    try:
        os.killpg(int(open(pidfile(name)).read().strip()), signal.SIGTERM)
    except Exception:
        pass
    try:
        os.remove(pidfile(name))
    except OSError:
        pass

bare = [a for a in args[1:] if not a.startswith("-")]
if cmd == "daemon-reload":
    sys.exit(0)
elif cmd == "enable":
    if not os.path.exists(os.path.join(units, bare[0])):
        sys.exit(1)
    if "--now" in args and not alive(bare[0]):
        spawn(bare[0])
elif cmd == "start":
    if not alive(bare[0]):
        spawn(bare[0])
elif cmd == "is-active":
    sys.exit(0 if alive(bare[0]) else 1)
elif cmd in ("disable", "stop"):
    kill(bare[0])
elif cmd == "restart":
    kill(bare[0])
    time.sleep(0.2)
    spawn(bare[0])
sys.exit(0)
'''


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class FakeSystemd(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="helie-linux-")
        self.tmp = self._tmp.name
        self.bin = os.path.join(self.tmp, "bin")
        os.makedirs(self.bin)
        for name, body in (("uname", "#!/bin/sh\necho Linux\n"), ("systemctl", "#!/usr/bin/env python3\n" + FAKE_SYSTEMCTL)):
            path = os.path.join(self.bin, name)
            with open(path, "w") as f:
                f.write(body)
            os.chmod(path, 0o755)
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(("HELIE_", "ORBITE_", "FRONT_", "I18N_"))}
        self.env.update({
            "HOME": os.path.join(self.tmp, "home"),
            "XDG_CONFIG_HOME": os.path.join(self.tmp, "xdg"),
            "FAKE_STATE": os.path.join(self.tmp, "state"),
            "PATH": self.bin + os.pathsep + os.environ["PATH"],
            "LANG": "en_US.UTF-8",
        })
        os.makedirs(self.env["HOME"])

    def tearDown(self):
        state = self.env["FAKE_STATE"]
        if os.path.isdir(state):
            for f in os.listdir(state):
                if f.endswith(".pid"):
                    try:
                        os.killpg(int(pathlib.Path(os.path.join(state, f)).read_text().strip()), signal.SIGKILL)
                    except Exception:
                        pass
        self._tmp.cleanup()

    def units(self):
        d = os.path.join(self.env["XDG_CONFIG_HOME"], "systemd", "user")
        return [os.path.join(d, f) for f in sorted(os.listdir(d))] if os.path.isdir(d) else []

    def calls(self):
        p = os.path.join(self.env["FAKE_STATE"], "calls.log")
        return pathlib.Path(p).read_text() if os.path.exists(p) else ""


class WatchSystemd(FakeSystemd):
    """coord/watch.sh (the supervisor) registers a systemd user unit on Linux, like launchd on macOS."""

    def setUp(self):
        super().setUp()
        self.proj = os.path.join(self.tmp, "proj")
        os.makedirs(os.path.join(self.proj, "coord"))
        lines = pathlib.Path(os.path.join(ROOT, "install-coordinator.sh")).read_text(encoding="utf-8").split("\n")
        i = lines.index("tool coord/watch.sh <<'__END__'")
        body = "\n".join(lines[i + 1:lines.index("__END__", i + 1)]) + "\n"
        watch = os.path.join(self.proj, "coord", "watch.sh")
        with open(watch, "w") as f:
            f.write(body)
        os.chmod(watch, 0o755)
        shutil.copy(os.path.join(ROOT, "i18n.sh"), os.path.join(self.proj, "coord", "i18n.sh"))
        with open(os.path.join(self.proj, "coord", "overview.py"), "w") as f:
            f.write("import sys\nopen('overview.ran', 'a').write('x')\n")
        self.coord = os.path.join(self.tmp, "coorddata")
        os.makedirs(self.coord)
        self.unit = os.path.join(self.env["XDG_CONFIG_HOME"], "systemd", "user",
                                 "com.claude-coord.watch.proj.service")

    def config(self, autostart):
        with open(os.path.join(self.proj, "coord", "config.env"), "w") as f:
            f.write("COORD_DIR='%s'\nPROJECT_NAME='proj'\nAUTOSTART='%s'\nFRONT='off'\nFRONT_SH=''\n"
                    % (self.coord, autostart))

    def watch(self, *a):
        return subprocess.run(["bash", os.path.join(self.proj, "coord", "watch.sh"), *a], env=self.env,
                              capture_output=True, text=True, timeout=60)

    def test_start_registers_stop_unregisters(self):
        self.config("on")
        r = self.watch("start")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(os.path.exists(self.unit), "the systemd unit was not written: %s" % self.calls())
        text = pathlib.Path(self.unit).read_text()
        self.assertIn("ExecStart=/bin/bash %s/coord/watch.sh run" % self.proj, text)
        self.assertIn("WorkingDirectory=%s" % self.proj, text)
        self.assertIn("Restart=always", text)
        self.assertIn("RestartSec=30", text)
        self.assertIn("WantedBy=default.target", text)
        self.assertIn("enable --now", self.calls())
        self.assertIn("Automatic restart: active.", self.watch("status").stdout)
        self.assertTrue(os.path.exists(os.path.join(self.proj, "overview.ran")), "the registered service never ran")
        r = self.watch("stop")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(os.path.exists(self.unit))
        self.assertIn("Supervisor stopped. It will not restart on its own.", r.stdout)
        time.sleep(0.3)
        self.assertFalse(os.path.exists(os.path.join(self.coord, "watch.pid")))

    def test_unit_passes_systemd_analyze(self):
        if not shutil.which("systemd-analyze"):
            self.skipTest("systemd-analyze not available")
        self.config("on")
        self.assertEqual(self.watch("start").returncode, 0)
        r = subprocess.run(["systemd-analyze", "verify", self.unit], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.watch("stop")

    def test_autostart_off_starts_plain_without_unit(self):
        self.config("off")
        r = self.watch("start")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.units(), [], "AUTOSTART=off must register nothing")
        self.assertIn("Automatic restart: inactive.", self.watch("status").stdout)
        pid = int(pathlib.Path(os.path.join(self.coord, "watch.pid")).read_text().strip())
        self.watch("stop")
        with self.assertRaises(OSError):
            os.kill(pid, 0)


class FrontSystemd(FakeSystemd):
    """A front on a data folder of its own (HELIE_DATA: a test, a sandbox) never registers, systemd
    included: it starts plain, exactly as under launchd. The unit itself is the supervisor's, above,
    and front.sh carries the same writer (mirror check)."""

    def test_sandbox_front_starts_plain_and_registers_nothing(self):
        data = os.path.join(self.tmp, "donnees")
        os.makedirs(data)
        port = free_port()
        with open(os.path.join(data, "config.env"), "w") as f:
            f.write("FRONT_PORT='%d'\nFRONT_TAILSCALE='off'\nFRONT_AUTOSTART='on'\n" % port)
        env = dict(self.env, HELIE_DATA=data)
        try:
            r = subprocess.run(["bash", os.path.join(ROOT, "front.sh"), "start"], env=env,
                               capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(self.units(), [], "a sandbox front must not register: %s" % self.calls())
            req = urllib.request.Request("http://127.0.0.1:%d/healthz" % port)
            with urllib.request.urlopen(req, timeout=5) as resp:
                self.assertEqual(resp.headers.get("x-coord-front"), "1")
            r = subprocess.run(["bash", os.path.join(ROOT, "front.sh"), "status"], env=env,
                               capture_output=True, text=True, timeout=30)
            self.assertIn("Front running on this machine:", r.stdout)
            self.assertIn("Automatic restart: inactive.", r.stdout)
        finally:
            subprocess.run(["bash", os.path.join(ROOT, "front.sh"), "stop"], env=env,
                           capture_output=True, text=True, timeout=30)


class LinuxLanguage(unittest.TestCase):
    """Without HELIE_LANG or a lang file, Linux reads its language from LANGUAGE/LC_ALL/LANG."""

    def test_os_lang_reads_the_locale(self):
        with mock.patch.object(sys, "platform", "linux"), \
                mock.patch.dict(os.environ, {"LANGUAGE": "fr_FR:en", "LANG": "en_US.UTF-8"}, clear=False), \
                mock.patch.dict(i18n._state, {"mac": None}):
            self.assertEqual(i18n._os_lang(), "fr")
        with mock.patch.object(sys, "platform", "linux"), \
                mock.patch.dict(os.environ, {"LANGUAGE": "", "LC_ALL": "", "LANG": "fr_FR.UTF-8"}, clear=False), \
                mock.patch.dict(i18n._state, {"mac": None}):
            self.assertEqual(i18n._os_lang(), "fr")

    def test_i18n_sh_reads_the_locale(self):
        d = tempfile.mkdtemp(prefix="helie-lang-")
        self.addCleanup(shutil.rmtree, d, True)
        bindir = os.path.join(d, "bin")
        os.makedirs(bindir)
        with open(os.path.join(bindir, "uname"), "w") as f:
            f.write("#!/bin/sh\necho Linux\n")
        os.chmod(os.path.join(bindir, "uname"), 0o755)
        env = {k: v for k, v in os.environ.items() if not k.startswith(("HELIE_", "ORBITE_", "I18N_"))}
        env.update({"HOME": d, "PATH": bindir + os.pathsep + os.environ["PATH"], "LANG": "fr_FR.UTF-8"})
        env.pop("LANGUAGE", None)
        env.pop("LC_ALL", None)
        script = '. "%s"; printf "%%s" "$I18N_LANG"' % os.path.join(ROOT, "i18n.sh")
        r = subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True)
        self.assertEqual(r.stdout, "fr", r.stderr)


class ImessageGuard(unittest.TestCase):
    """iMessage goes through osascript (macOS): off macOS, sending fails with a clear sentence
    instead of a missing-program error, and never tries anything."""

    def test_send_message_without_osascript(self):
        data = tempfile.mkdtemp(prefix="helie-imsg-")
        self.addCleanup(shutil.rmtree, data, True)
        old = os.environ.get("HELIE_DATA")
        os.environ["HELIE_DATA"] = data
        try:
            spec = importlib.util.spec_from_file_location("front_linux", os.path.join(ROOT, "front.py"))
            front = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(front)
        finally:
            if old is None:
                os.environ.pop("HELIE_DATA", None)
            else:
                os.environ["HELIE_DATA"] = old
        with i18n.override("en"), mock.patch.object(front.shutil, "which", return_value=None), \
                mock.patch.object(front.subprocess, "run") as run:
            ok, why = front.send_message("+33000000000", "test")
            self.assertFalse(ok)
            self.assertIn("macOS", why)
            run.assert_not_called()
