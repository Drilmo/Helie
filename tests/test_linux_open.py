"""Linux (bêta) : la commande helie, la langue, l'installeur et les scripts coord/ sur un système qui n'est pas macOS.
Rien d'extérieur n'est lancé : claude, gh, uname, defaults, id… sont des remplaçants placés dans le PATH."""
import contextlib
import io
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import i18n  # noqa: E402
from helie import cli  # noqa: E402

INSTALLER = os.path.join(ROOT, "install-coordinator.sh")
# La langue attendue hors macOS, la même règle en Python et en bash.
LANG_CASES = (({"LANG": "fr_FR.UTF-8"}, "fr"), ({"LANG": "en_US.UTF-8"}, "en"), ({}, "en"),
              ({"LC_ALL": "en_US.UTF-8", "LANG": "fr_FR.UTF-8"}, "en"),
              ({"LC_MESSAGES": "fr_BE.UTF-8", "LANGUAGE": "en"}, "fr"), ({"LANGUAGE": "fr:en", "LANG": "en_US"}, "fr"),
              ({"LANGUAGE": "en:fr", "LANG": "fr_FR"}, "en"), ({"LC_ALL": "", "LANG": "fr_CA"}, "fr"))


def shim(folder, name, body):
    path = os.path.join(folder, name)
    with open(path, "w", encoding="utf-8") as f:
        f.write("#!/bin/sh\n%s\n" % body)
    os.chmod(path, 0o755)


class Command(unittest.TestCase):
    def setUp(self):
        self.lang = i18n.override("en")
        self.lang.__enter__()
        self.addCleanup(self.lang.__exit__, None, None, None)

    def test_macos_and_linux_are_accepted(self):
        for system in ("darwin", "linux"):
            with mock.patch.object(sys, "platform", system):
                self.assertTrue(cli.supported_system(), system)
        err = io.StringIO()
        with mock.patch.object(sys, "platform", "win32"), contextlib.redirect_stderr(err):
            self.assertEqual(cli.main(["refresh"]), 2)
        self.assertIn("On Windows, use WSL.", err.getvalue())

    def test_tools_are_found_in_linuxbrew(self):
        with mock.patch.object(cli.shutil, "which", lambda name, path: path):
            self.assertIn("/home/linuxbrew/.linuxbrew/bin", cli.find_tool("uv").split(os.pathsep))

    def front_open(self, system, env, code=0):
        """« helie front open » : (commandes lancées, texte affiché)."""
        ran, out = [], io.StringIO()

        def run(cmd, **kw):
            ran.append(cmd)
            return subprocess.CompletedProcess(cmd, code)
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(sys, "platform", system), \
                mock.patch.object(cli, "find_tool", lambda name: "/x/" + name), \
                mock.patch.object(cli.os.path, "isfile", lambda path: True), \
                mock.patch.object(cli, "front_port", lambda: "9100"), \
                mock.patch.object(cli.subprocess, "run", run), contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["front", "open"]), 0)
        return ran, out.getvalue()

    def test_front_open(self):
        url = "http://127.0.0.1:9100/"
        self.assertEqual(self.front_open("linux", {"DISPLAY": ":0"}), ([["/x/xdg-open", url]], ""))
        self.assertEqual(self.front_open("linux", {"WAYLAND_DISPLAY": "wayland-0"}), ([["/x/xdg-open", url]], ""))
        self.assertEqual(self.front_open("linux", {}), ([], url + "\n"))
        self.assertEqual(self.front_open("linux", {"DISPLAY": ":0"}, code=3)[1], url + "\n")
        self.assertEqual(self.front_open("darwin", {}), ([["/x/open", url]], ""))
        ran, out = self.front_open("linux", {"SSH_CONNECTION": "10.0.0.2 50000 10.0.0.9 22", "USER": "ana"})
        self.assertEqual(ran, [])
        self.assertIn("ssh -L 9100:127.0.0.1:9100 ana@10.0.0.9", out)

    def test_pip_refused_on_linux(self):
        err = io.StringIO()
        with mock.patch.object(sys, "platform", "linux"), mock.patch.object(cli, "channel", lambda: "pip"), \
                mock.patch.object(cli.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1)), \
                contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["upgrade"]), 1)
        self.assertIn("uv tool install helie", err.getvalue())


class Language(unittest.TestCase):
    def test_python_outside_macos(self):
        for env, want in LANG_CASES:
            with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(sys, "platform", "linux"), \
                    mock.patch.object(i18n, "lang_file", lambda: "/nonexistent/lang"):
                self.assertEqual(i18n._resolve(), want, env)

    def test_macos_keeps_its_own_language(self):
        with mock.patch.dict(os.environ, {"LANG": "fr_FR.UTF-8"}, clear=True), mock.patch.object(sys, "platform", "darwin"), \
                mock.patch.object(i18n, "_mac_lang", lambda: "en"), \
                mock.patch.object(i18n, "lang_file", lambda: "/nonexistent/lang"):
            self.assertEqual(i18n._resolve(), "en")

    def test_shell_follows_the_same_rule(self):
        tmp = tempfile.mkdtemp(prefix="helie-lang-")
        self.addCleanup(shutil.rmtree, tmp)
        shim(tmp, "defaults", "printf '(\\n    \"en-US\"\\n)\\n'")
        script = '. "%s"; printf %%s "$I18N_LANG"' % os.path.join(ROOT, "i18n.sh")

        def said(system, env):
            shim(tmp, "uname", "echo " + system)
            return subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                                  env=dict(env, HOME=tmp, PATH=tmp + ":/usr/bin:/bin")).stdout
        for env, want in LANG_CASES:
            self.assertEqual(said("Linux", env), want, env)
        self.assertEqual(said("Darwin", {"LANG": "fr_FR.UTF-8"}), "en")


class Installed(unittest.TestCase):
    """L'installeur et les scripts qu'il pose, avec un HOME temporaire et un faux claude et un faux gh."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="helie-linux-"))
        self.addCleanup(shutil.rmtree, self.tmp)
        self.home, self.shims, self.project = (os.path.join(self.tmp, n) for n in ("home", "shims", "project"))
        for d in (self.home, self.shims, self.project):
            os.makedirs(d)
        for name in ("claude", "gh", "curl", "launchctl", "defaults"):
            shim(self.shims, name, "exit 1")
        self.system("Linux")
        self.env = {"HOME": self.home, "PATH": self.shims + ":/usr/bin:/bin:/usr/sbin:/sbin", "HELIE_LANG": "en",
                    "FRONT": "off", "AUTOSTART": "off", "FRONT_PORT": "18765"}
        subprocess.run(["git", "init", "-q"], cwd=self.project, env=self.env, check=True)

    def system(self, name):
        shim(self.shims, "uname", "echo " + name)

    def install(self, **env):
        return subprocess.run(["bash", INSTALLER], cwd=self.project, env=dict(self.env, **env), capture_output=True,
                              text=True)

    def test_required_tools_are_checked_before_anything(self):
        for missing in ("git", "python3", "awk"):
            folder = os.path.join(self.tmp, "without-" + missing)
            os.makedirs(folder)
            for d in ("/usr/bin", "/bin"):
                for name in os.listdir(d):
                    if name not in (missing, "uname", "apt-get") and not os.path.lexists(os.path.join(folder, name)):
                        os.symlink(os.path.join(d, name), os.path.join(folder, name))
            shim(folder, "uname", "echo Linux")
            shim(folder, "apt-get", "exit 1")
            r = subprocess.run([shutil.which("bash"), INSTALLER], cwd=self.project, env=dict(self.env, PATH=folder),
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 1, missing)
            package = "gawk" if missing == "awk" else missing
            said = [line for line in r.stderr.splitlines() if "is required" in line]
            self.assertEqual(len(said), 1, r.stderr)
            self.assertIn("'%s'" % missing, said[0])
            self.assertIn("sudo apt install %s" % package, said[0])
            self.assertNotIn("root of a git repository", r.stderr)
            self.assertEqual(os.listdir(self.home), [])
            self.assertEqual(os.listdir(self.project), [".git"])

    def test_linux_end_texts_language_and_private_folder(self):
        env = dict(LANG="fr_FR.UTF-8", AUTOSTART="on")
        del self.env["HELIE_LANG"]
        r = self.install(**env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        data = os.path.join(self.home, ".claude-coord")
        with open(os.path.join(data, "_front", "lang"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "fr\n")
        self.assertIn("Après un redémarrage de cet ordinateur", r.stdout)
        self.assertNotIn("veille", r.stdout)
        self.assertEqual(stat.S_IMODE(os.stat(data).st_mode), 0o700)

    def test_what_launchd_does_is_still_said_on_macos(self):
        self.system("Darwin")
        r = self.install(AUTOSTART="on")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("The supervisor prevents sleep", r.stdout)
        self.assertIn("restart by themselves when you log in", r.stdout)
        self.assertNotIn("After a restart of this computer", r.stdout)

    def test_a_folder_of_your_own_keeps_its_rights(self):
        mine = os.path.join(self.tmp, "mine")
        os.makedirs(mine)
        os.chmod(mine, 0o755)
        r = self.install(COORD_DIR=mine)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(stat.S_IMODE(os.stat(mine).st_mode), 0o755)

    def test_claude_outside_the_path(self):
        os.remove(os.path.join(self.shims, "claude"))
        local = os.path.join(self.home, ".local", "bin")
        os.makedirs(local)
        shim(local, "claude", "exit 1")
        r = self.install()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('export PATH="$HOME/.local/bin:$PATH"', r.stderr)

    def test_no_coordinator_without_claude(self):
        r = self.install()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        shim(os.path.join(self.project, "coord"), "watch.sh", "exit 0")  # no supervisor here
        os.remove(os.path.join(self.shims, "claude"))
        r = subprocess.run(["bash", "coord/start-coordinator.sh"], cwd=self.project, env=self.env,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("the coordinator is not started", r.stderr)
        self.assertNotIn("To talk to it", r.stdout)

    def test_root_may_not_bypass_permissions(self):
        r = self.install()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        shim(self.shims, "id", "echo 0")
        r = subprocess.run(["bash", "coord/set-mode.sh", "bypassPermissions"], cwd=self.project, env=self.env,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn("for root", r.stderr)
        r = self.install(PERMISSION_MODE="bypassPermissions")
        self.assertEqual(r.returncode, 1)
        self.assertIn("refuses the bypassPermissions mode for root", r.stderr)


if __name__ == "__main__":
    unittest.main()
